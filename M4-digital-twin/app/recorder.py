"""Trial recording (F13/F14/F18) and export (F17).

A unique directory per trial; an existing directory is never overwritten. A
write failure marks the trial incomplete and stays visible to the operator -
visualization may continue, but the trial is not presented as a clean record.
Live and synthetic sources are never mixed inside one trial.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

SLUG = re.compile(r"[^A-Za-z0-9_.-]+")

CSV_COLUMNS = [
    "trial_id", "source", "channel", "sequence", "source_t_ms", "trial_t_ms",
    "synchronized", "clock_map_id", "timing_basis", "quantity", "unit",
    "reference_frame", "value", "valid", "confidence", "reason", "origin",
    "recorded_origin",
]


class RecorderError(RuntimeError):
    pass


def slugify(text: str) -> str:
    cleaned = SLUG.sub("-", (text or "").strip()).strip("-")
    return cleaned or "trial"


class TrialRecorder:
    def __init__(self, root, trial_id, origin, control_mode="UNKNOWN",
                 metadata=None, recorded_origin=None, directory=None):
        self.root = Path(root).expanduser()
        self.trial_id = slugify(trial_id)
        self.origin = origin
        self.recorded_origin = recorded_origin
        self.control_mode = (control_mode or "UNKNOWN").upper()
        # A record run names its own folder (records/<id>/off); a plain trial
        # gets trial_<id> under the trial root.
        self.directory = (Path(directory).expanduser() if directory is not None
                          else self.root / f"trial_{self.trial_id}")
        self.started_wall = datetime.now(timezone.utc)
        self.started_monotonic = time.monotonic()
        self.complete = True
        self.failures: List[str] = []
        self.sample_count = 0
        self.event_count = 0
        self.raw_count = 0
        self.first_t_ms: Optional[float] = None
        self.last_t_ms: Optional[float] = None
        self.boundaries_ms: List[float] = []
        self._closed = False
        self._metadata = dict(metadata or {})
        self._streams = {}

        try:
            self.directory.mkdir(parents=True, exist_ok=False)
            (self.directory / "raw").mkdir(exist_ok=False)
        except FileExistsError as exc:
            raise RecorderError(f"trial directory already exists: {self.directory}") from exc
        except OSError as exc:
            raise RecorderError(f"cannot create trial directory {self.directory}: {exc}") from exc

        self._write_metadata()

    # -- internals ---------------------------------------------------------
    def _fail(self, message: str) -> None:
        self.complete = False
        if message not in self.failures:
            self.failures.append(message)

    def _stream(self, name: str):
        handle = self._streams.get(name)
        if handle is None:
            path = self.directory / name
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                handle = path.open("a", encoding="utf-8")
            except OSError as exc:
                self._fail(f"cannot open {name}: {exc}")
                return None
            self._streams[name] = handle
        return handle

    def _append(self, name: str, record: dict) -> None:
        handle = self._stream(name)
        if handle is None:
            return
        try:
            handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            handle.flush()
        except (OSError, ValueError) as exc:
            self._fail(f"cannot append to {name}: {exc}")

    def _write_metadata(self) -> None:
        metadata = {
            "type": "trial_metadata",
            "schema_version": 1,
            "trial_id": self.trial_id,
            "origin": self.origin,
            "recorded_origin": self.recorded_origin,
            "control_mode": self.control_mode,
            "started_utc": self.started_wall.isoformat(),
            "module": "Digital Twin and Analytics",
            "note": (
                "Control mode is taken from the configured source, not from a UI "
                "button. UNKNOWN is not OFF."
            ),
        }
        metadata.update(self._metadata)
        try:
            (self.directory / "metadata.json").write_text(
                json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        except OSError as exc:
            self._fail(f"cannot write metadata.json: {exc}")

    # -- recording ---------------------------------------------------------
    def record_raw(self, source: str, raw: dict, receipt_ms: float) -> None:
        if self._closed or not raw:
            return
        self.raw_count += 1
        self._append(
            f"raw/{slugify(source)}.jsonl",
            {"received_monotonic_ms": receipt_ms, "record": raw},
        )

    def record_sample(self, sample) -> None:
        if self._closed:
            return
        self.sample_count += 1
        display_t = sample.trial_t_ms if sample.synchronized else sample.source_t_ms
        if display_t is not None:
            self.first_t_ms = display_t if self.first_t_ms is None else min(self.first_t_ms, display_t)
            self.last_t_ms = display_t if self.last_t_ms is None else max(self.last_t_ms, display_t)
        self._append("measurements.jsonl", sample.to_record())

    def record_event(self, event) -> None:
        if self._closed:
            return
        self.event_count += 1
        if event.kind in ("control_state", "clock_reset"):
            marker = event.trial_t_ms if event.synchronized else event.source_t_ms
            if marker is not None:
                self.boundaries_ms.append(float(marker))
        self._append("events.jsonl", event.to_record())

    def record_rejection(self, source: str, reason: str, receipt_ms: float) -> None:
        if self._closed:
            return
        self._append(
            "events.jsonl",
            {
                "schema_version": 1, "type": "event", "source": source,
                "trial_id": self.trial_id, "kind": "record_rejected",
                "severity": "warning", "source_t_ms": None,
                "trial_t_ms": None, "clock_map_id": None, "synchronized": False,
                "reason": reason, "detail": {"received_monotonic_ms": receipt_ms},
            },
        )

    @property
    def duration_ms(self) -> Optional[float]:
        if self.first_t_ms is None or self.last_t_ms is None:
            return None
        return self.last_t_ms - self.first_t_ms

    # -- completion --------------------------------------------------------
    def summary(self, metrics=None, health=None) -> dict:
        return {
            "type": "trial_summary",
            "schema_version": 1,
            "trial_id": self.trial_id,
            "origin": self.origin,
            "recorded_origin": self.recorded_origin,
            "control_mode": self.control_mode,
            "started_utc": self.started_wall.isoformat(),
            "duration_ms": self.duration_ms,
            "first_t_ms": self.first_t_ms,
            "last_t_ms": self.last_t_ms,
            "sample_count": self.sample_count,
            "event_count": self.event_count,
            "raw_record_count": self.raw_count,
            "complete": self.complete,
            "failures": list(self.failures),
            "segment_boundaries_ms": list(self.boundaries_ms),
            "metrics": metrics or [],
            "stream_health": health or [],
            "caveat": (
                "Metrics describe the recorded data only. A synthetic or replayed "
                "trial is not physical evidence."
            ),
        }

    def close(self, metrics=None, health=None, stop_reason="operator stop") -> dict:
        """Idempotent cleanup; the original failure is preserved."""
        summary = self.summary(metrics=metrics, health=health)
        summary["stop_reason"] = stop_reason
        if not self._closed:
            try:
                (self.directory / "summary.json").write_text(
                    json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
                )
            except OSError as exc:
                self._fail(f"cannot write summary.json: {exc}")
                summary["complete"] = False
                summary["failures"] = list(self.failures)
            for handle in self._streams.values():
                try:
                    handle.close()
                except OSError:
                    pass
            self._streams.clear()
            self._closed = True
        return summary


# -- exports ---------------------------------------------------------------
def samples_to_csv(records, stream=None) -> str:
    """Long-form CSV. Missing values stay empty, never zero."""
    output = stream or io.StringIO()
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for record in records:
        row = dict(record)
        row.pop("schema_version", None)
        row.pop("type", None)
        for key in ("valid", "synchronized"):
            if key in row and isinstance(row[key], bool):
                row[key] = "true" if row[key] else "false"
        for key in ("value", "confidence", "trial_t_ms", "clock_map_id", "recorded_origin"):
            if row.get(key) is None:
                row[key] = ""
        writer.writerow(row)
    return output.getvalue() if stream is None else ""


def read_measurements(trial_directory) -> List[dict]:
    path = Path(trial_directory).expanduser() / "measurements.jsonl"
    records = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                records.append(json.loads(line))
    return records


def export_trial(trial_directory, metrics=None) -> dict:
    """Write measurements.csv and report.html next to the recorded trial."""
    directory = Path(trial_directory).expanduser()
    summary_path = directory / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    records = read_measurements(directory)

    csv_path = directory / "measurements.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        samples_to_csv(records, stream=handle)

    report_path = directory / "report.html"
    report_path.write_text(
        render_report(summary, metrics if metrics is not None else summary.get("metrics", [])),
        encoding="utf-8",
    )
    return {
        "trial_directory": str(directory),
        "csv": str(csv_path),
        "report": str(report_path),
        "record_count": len(records),
    }


def _escape(text) -> str:
    return (
        str(text)
        .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _number(value, digits=3) -> str:
    if value is None:
        return "unavailable"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return _escape(value)


def render_report(summary: dict, metrics) -> str:
    origin = summary.get("origin", "unknown")
    recorded = summary.get("recorded_origin")
    origin_label = f"{origin}" + (f" (recorded: {recorded})" if recorded else "")
    rows = []
    for entry in metrics or []:
        rms = _number(entry.get("rms")) if entry.get("rms_available") else "unavailable"
        note = "" if entry.get("rms_available") else _escape(entry.get("unavailable_reason") or "")
        coverage = entry.get("coverage")
        rows.append(
            "<tr>"
            f"<td>{_escape(entry.get('channel'))}</td>"
            f"<td>{_escape(entry.get('source'))}</td>"
            f"<td>{_escape(entry.get('unit'))}</td>"
            f"<td>{_number(entry.get('peak_abs'))}</td>"
            f"<td>{rms}</td>"
            f"<td>{'n/a' if coverage is None else f'{coverage * 100:.1f}%'}</td>"
            f"<td>{entry.get('valid_count')}&nbsp;/&nbsp;{entry.get('invalid_count')}</td>"
            f"<td>{note}</td>"
            "</tr>"
        )
    failures = summary.get("failures") or []
    warning_block = ""
    if not summary.get("complete", True) or failures:
        warning_block = (
            "<div class='warn'><strong>Incomplete trial.</strong><ul>"
            + "".join(f"<li>{_escape(f)}</li>" for f in failures)
            + "</ul></div>"
        )
    provenance_block = ""
    if origin != "live":
        provenance_block = (
            "<div class='warn'>This trial is <strong>not live measurement</strong> "
            f"(origin: {_escape(origin_label)}). It is software test data and is not "
            "evidence of physical performance.</div>"
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>STRATA Digital Twin and Analytics trial {_escape(summary.get('trial_id', 'unknown'))}</title>
<style>
body{{font:14px/1.5 system-ui,sans-serif;margin:2rem;color:#111;max-width:60rem}}
h1{{font-size:1.4rem;margin-bottom:.2rem}} .sub{{color:#555;margin-bottom:1.5rem}}
table{{border-collapse:collapse;width:100%;margin:1rem 0}}
th,td{{border:1px solid #ccd;padding:.4rem .6rem;text-align:left;font-variant-numeric:tabular-nums}}
th{{background:#eef1f7}}
dl{{display:grid;grid-template-columns:14rem 1fr;gap:.25rem 1rem}}
dt{{color:#555}} .warn{{background:#fff4e5;border-left:4px solid #d08700;padding:.75rem 1rem;margin:1rem 0}}
.foot{{color:#666;font-size:.85rem;margin-top:2rem;border-top:1px solid #ddd;padding-top:.75rem}}
</style></head><body>
<h1>STRATA &middot; Digital Twin and Analytics trial report</h1>
<div class="sub">Trial <strong>{_escape(summary.get('trial_id', 'unknown'))}</strong>
&middot; data origin <strong>{_escape(origin_label)}</strong>
&middot; reported control mode <strong>{_escape(summary.get('control_mode', 'UNKNOWN'))}</strong></div>
{provenance_block}{warning_block}
<dl>
<dt>Started (UTC)</dt><dd>{_escape(summary.get('started_utc', 'unknown'))}</dd>
<dt>Duration</dt><dd>{_number(summary.get('duration_ms'), 0)} ms</dd>
<dt>Normalized samples</dt><dd>{_escape(summary.get('sample_count', 0))}</dd>
<dt>Events</dt><dd>{_escape(summary.get('event_count', 0))}</dd>
<dt>Raw records</dt><dd>{_escape(summary.get('raw_record_count', 0))}</dd>
<dt>Stop reason</dt><dd>{_escape(summary.get('stop_reason', 'unknown'))}</dd>
</dl>
<h2>Per-channel metrics</h2>
<table><thead><tr><th>Channel</th><th>Source</th><th>Unit</th><th>Peak |x|</th>
<th>Time-weighted RMS</th><th>Coverage</th><th>Valid / invalid</th><th>Note</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="8">No metrics recorded.</td></tr>'}</tbody></table>
<p class="foot">RMS is time-weighted trapezoidal on the squared signal without mean
removal; missing values are never bridged and interpolated display values never enter
a metric. A lower roof peak alone does not establish that active stabilization worked:
compare the measured base input and the analysis window too.
{_escape(summary.get('caveat', ''))}</p>
</body></html>
"""
