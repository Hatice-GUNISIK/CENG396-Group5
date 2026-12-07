"""Records: one OFF run and one ON run of the same shaking, kept together.

    records/
      record_001/
        record.json      name, dates, which runs exist
        off/             the stabilizer-OFF run (measurements.jsonl, summary.json, ...)
        on/              the stabilizer-ON run
        _discarded/      runs that were recorded again (never deleted)

The OFF/ON word on a run is the operator's label. This dashboard does not
switch the motor; when the configured source reports a control mode, a label
that disagrees with it is shown as a warning, never silently accepted.
"""

from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import uuid4

from .metrics import compute_metrics

RUNS = ("off", "on")
FLOORS = ("FLOOR_1", "FLOOR_2", "FLOOR_3")
BASE = "BASE"
AUTO = re.compile(r"^record_(\d+)$")
SAFE = re.compile(r"[^A-Za-z0-9_.-]+")
SERIES_POINTS = 1500
ONSET_FRACTION = 0.15
ONSET_MIN_MM = 0.3
ONSET_LEAD_MS = 100.0


class RecordError(RuntimeError):
    pass


def _slug(text: str) -> str:
    return SAFE.sub("-", (text or "").strip()).strip("-.")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RecordStore:
    def __init__(self, root):
        self.root = Path(root).expanduser()

    # -- paths -------------------------------------------------------------
    def path(self, record_id: str) -> Path:
        if not record_id or _slug(record_id) != record_id:
            raise RecordError(f"invalid record id {record_id!r}")
        path = self.root / record_id
        if not (path / "record.json").is_file():
            raise RecordError(f"no such record: {record_id}")
        return path

    def run_path(self, record_id: str, run: str) -> Path:
        if run not in RUNS:
            raise RecordError("run must be 'off' or 'on'")
        return self.path(record_id) / run

    # -- create / read -----------------------------------------------------
    def _next_auto_id(self) -> str:
        used = [int(m.group(1)) for p in self.root.glob("record_*")
                if (m := AUTO.match(p.name))]
        return f"record_{(max(used) + 1 if used else 1):03d}"

    def create(self, name: Optional[str] = None, origin: str = "live", note: str = "") -> dict:
        self.root.mkdir(parents=True, exist_ok=True)
        record_id = _slug(name) if name and _slug(name) else self._next_auto_id()
        directory = self.root / record_id
        try:
            directory.mkdir(exist_ok=False)
        except FileExistsError as exc:
            raise RecordError(f"a record named {record_id} already exists") from exc
        meta = {
            "type": "record", "schema_version": 1, "id": record_id,
            "name": name.strip() if name and name.strip() else record_id,
            "created_utc": _now(), "origin": origin, "note": note,
            "runs": {run: None for run in RUNS},
            "inputs": {run: None for run in RUNS},
        }
        self._write(directory, meta)
        return meta

    def _write(self, directory: Path, meta: dict) -> None:
        (directory / "record.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def read(self, record_id: str) -> dict:
        directory = self.path(record_id)
        meta = json.loads((directory / "record.json").read_text(encoding="utf-8"))
        meta["id"] = record_id
        for run in RUNS:
            run_dir = directory / run
            summary_file = run_dir / "summary.json"
            if summary_file.is_file():
                summary = json.loads(summary_file.read_text(encoding="utf-8"))
                has_data = bool(summary.get("sample_count")) and (run_dir / "measurements.jsonl").is_file()
                meta["runs"][run] = {
                    "has_data": has_data,
                    "duration_ms": summary.get("duration_ms"),
                    "sample_count": summary.get("sample_count"),
                    "complete": summary.get("complete", True),
                    "origin": summary.get("origin"),
                    "reported_control_mode": summary.get("control_mode"),
                    "recorded_utc": summary.get("started_utc"),
                }
            elif run_dir.is_dir():
                meta["runs"][run] = {"recording": True}
            else:
                meta["runs"][run] = None
        meta["input_text"] = {run: describe_input((meta.get("inputs") or {}).get(run)) for run in RUNS}
        meta["complete"] = all(
            meta["runs"][run] and meta["runs"][run].get("has_data") for run in RUNS)
        return meta

    def list(self) -> list:
        if not self.root.is_dir():
            return []
        records = []
        for directory in sorted(self.root.iterdir()):
            if directory.is_dir() and (directory / "record.json").is_file():
                try:
                    records.append(self.read(directory.name))
                except (OSError, ValueError, RecordError):
                    continue
        records.sort(key=lambda r: r.get("created_utc") or "", reverse=True)
        return records

    def set_input(self, record_id: str, run: str, wave: Optional[dict]) -> None:
        """What shook the structure during this run, as far as it is known."""
        directory = self.path(record_id)
        meta = json.loads((directory / "record.json").read_text(encoding="utf-8"))
        meta.setdefault("inputs", {run_: None for run_ in RUNS})[run] = wave
        self._write(directory, meta)

    def window(self, record_id: str, run: str):
        """The stretch of a run that is compared (and played): (start, end) in
        ms from the start of its file, or None when there is nothing to cut to."""
        try:
            result = self.compare(record_id)
        except (OSError, ValueError, RecordError):
            return None
        window = (result.get("window") or {}).get(run)
        return (window["start_ms"], window["end_ms"]) if window else None

    def prepare_run(self, record_id: str, run: str) -> Path:
        """Free the run's folder for a new recording. An earlier take is moved
        to _discarded/, never deleted."""
        target = self.run_path(record_id, run)
        if target.exists():
            discarded = target.parent / "_discarded"
            discarded.mkdir(exist_ok=True)
            target.rename(discarded / f"{run}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}")
        return target

    def measurements_file(self, record_id: str, run: str) -> Path:
        path = self.run_path(record_id, run) / "measurements.jsonl"
        if not path.is_file():
            raise RecordError(f"{record_id} has no {run.upper()} run yet")
        return path

    # -- measured comparison ----------------------------------------------
    def compare(self, record_id: str, amplitude_tolerance=0.25, *, max_gap_ms=250, min_coverage=0.60) -> dict:
        meta = self.read(record_id)
        runs = {}
        for run in RUNS:
            info = meta["runs"][run]
            if not info or not info.get("has_data"):
                runs[run] = None
                continue
            runs[run] = _load_run(self.run_path(record_id, run) / "measurements.jsonl")

        result = {"record": meta, "available": bool(runs["off"] and runs["on"]),
                  "floors": [], "base": None, "warnings": [], "series": None}
        if not result["available"]:
            missing = [run.upper() for run in RUNS if not runs[run]]
            result["reason"] = f"{' and '.join(missing)} run missing"
            return result

        off, on = runs["off"], runs["on"]

        # Same stretch of shaking in both runs: start each at its own shaking
        # onset, then cut the longer one at the end to the shorter length.
        window = {}
        for run, data in (("off", off), ("on", on)):
            base = data["disp"].get(BASE) or []
            onset = _onset_ms(base)
            start = max(0.0, onset - ONSET_LEAD_MS) if onset is not None else 0.0
            end = base[-1][0] if base else (data["duration_ms"] or 0.0)
            window[run] = {"start_ms": start, "end_ms": end,
                           "recorded_ms": data["duration_ms"], "onset_found": onset is not None}
        length = max(0.0, min(w["end_ms"] - w["start_ms"] for w in window.values()))
        for w in window.values():
            w["end_ms"] = w["start_ms"] + length
        result["window"] = {"off": window["off"], "on": window["on"], "length_ms": length}
        cut = {run: {k: _window(pts, window[run]["start_ms"], window[run]["end_ms"])
                     for k, pts in data["disp"].items()}
               for run, data in (("off", off), ("on", on))}

        def stats(run, channel):
            return _stats(cut[run].get(channel), channel, length, max_gap_ms, min_coverage)

        for key in FLOORS:
            a, b = stats("off", key), stats("on", key)
            for run, values in (("off", a), ("on", b)):
                if values["rms"] is None:
                    result["warnings"].append(
                        f"{key} {run.upper()}: insufficient measurement coverage "
                        f"({values['coverage']:.0%})")
            pct = (100.0 * (b["rms"] - a["rms"]) / a["rms"]
                   if a["rms"] and b["rms"] is not None else None)
            result["floors"].append({"channel": key, "off": a, "on": b, "change_pct": pct})
        base_off, base_on = stats("off", BASE), stats("on", BASE)
        result["base"] = {"off": base_off, "on": base_on}

        warnings = result["warnings"]
        origins = {meta["runs"][run].get("origin") for run in RUNS}
        if origins - {"live"}:
            warnings.append("not live measurement (" + " / ".join(sorted(o or "?" for o in origins))
                            + "): this is not physical evidence")
        if len(origins) > 1:
            warnings.append("the two runs come from different data sources")
        for run in RUNS:
            info = meta["runs"][run]
            reported = (info.get("reported_control_mode") or "UNKNOWN").upper()
            if reported not in ("UNKNOWN", run.upper()):
                warnings.append(f"{run.upper()} run: the stabilizer reported {reported}")
            if not info.get("complete", True):
                warnings.append(f"{run.upper()} run was not saved completely")
        if base_off["rms"] is None or base_on["rms"] is None:
            warnings.append("base input missing or insufficient in at least one run")
        else:
            ref = max(base_off["rms"], base_on["rms"])
            if ref > 0 and abs(base_off["rms"] - base_on["rms"]) / ref > amplitude_tolerance:
                warnings.append(
                    f"base input differs by more than {amplitude_tolerance:.0%} "
                    f"(RMS {base_off['rms']:.2f} vs {base_on['rms']:.2f} mm): "
                    "the shaking was not the same, so the difference is not only the stabilizer")
        if not all(w["onset_found"] for w in window.values()):
            warnings.append("the start of the shaking was not found in at least one run; "
                            "runs are compared from the start of the recording")
        if length < 2000:
            warnings.append(f"only {length / 1000:.1f} s of shaking in common: too short to judge")
        inputs = meta.get("inputs") or {}
        if inputs.get("off") and inputs.get("on") and inputs["off"] != inputs["on"]:
            warnings.append(f"the input wave was not the same: OFF {describe_input(inputs['off'])}, "
                            f"ON {describe_input(inputs['on'])}")

        result["series"] = {
            "off": _thin(cut["off"], (BASE, "FLOOR_3")),
            "on": _thin(cut["on"], (BASE, "FLOOR_3")),
        }
        return result


def describe_input(wave) -> str:
    if not wave:
        return "unknown"
    if wave.get("source") == "module1":
        return "set by Module 1" + (f" ({wave['program']})" if wave.get("program") else ", not reported")
    parts = [str(wave.get("waveform") or "?")]
    if wave.get("amplitude_mm") is not None:
        parts.append(f"{wave['amplitude_mm']:g} mm")
    if wave.get("frequency_hz") is not None:
        parts.append(f"{wave['frequency_hz']:g} Hz")
    return " ".join(parts)


def _load_run(path: Path) -> dict:
    """Displacement per channel, timed exactly as the replay plays it: source
    time minus the source time of the file's first record."""
    disp = {}
    origin = last = None
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            t = record.get("source_t_ms")
            if not isinstance(t, (int, float)):
                continue
            if origin is None:
                origin = t
            last = t if last is None else max(last, t)
            if record.get("type") != "sample" or record.get("quantity") != "displacement":
                continue
            channel = record.get("channel")
            if channel not in FLOORS and channel != BASE:
                continue
            value = record.get("value")
            ok = record.get("valid") and isinstance(value, (int, float)) and math.isfinite(value)
            disp.setdefault(channel, []).append((t - origin, float(value) if ok else None))
    for points in disp.values():
        points.sort(key=lambda p: p[0])
    return {"disp": disp, "duration_ms": (last - origin) if origin is not None else None}


def _onset_ms(points):
    """When the shaking starts: the first base sample that leaves its resting
    value by more than 15 % of the run's largest excursion. None if the base
    hardly moves (then the run is compared from the start of the recording)."""
    values = [(t, v) for t, v in points or [] if v is not None]
    if len(values) < 10:
        return None
    first_t = values[0][0]
    rest = sorted(v for t, v in values if t <= first_t + 500) or [values[0][1]]
    baseline = rest[len(rest) // 2]
    peak = max(abs(v - baseline) for _, v in values)
    if peak < ONSET_MIN_MM:
        return None
    threshold = ONSET_FRACTION * peak
    for t, v in values:
        if abs(v - baseline) > threshold:
            return t
    return None


def _window(points, start, end):
    return [(t - start, v) for t, v in points or [] if start <= t <= end]


def _stats(points, channel, length, max_gap_ms, min_coverage) -> dict:
    points = points or []
    quality = compute_metrics(
        ({"t_ms": t, "value": v, "valid": v is not None} for t, v in points),
        channel, "mm", max_gap_ms, min_coverage, interval_ms=(0, length),
    )
    values = [v for _, v in points if v is not None]
    coverage = quality.coverage or 0.0
    if not quality.rms_available:
        return {"rms": None, "peak": None, "n": len(values), "coverage": coverage}
    mean = sum(values) / len(values)
    centred = [v - mean for v in values]
    rms = math.sqrt(sum(v * v for v in centred) / len(centred))
    return {"rms": rms, "peak": max(abs(v) for v in centred), "n": len(values), "coverage": coverage}


def _thin(disp: dict, keys) -> dict:
    out = {}
    for key in keys:
        points = disp.get(key) or []
        step = max(1, math.ceil(len(points) / SERIES_POINTS))
        values = [v for _, v in points if v is not None]
        mean = sum(values) / len(values) if values else 0.0
        out[key] = [[round(t, 1), None if v is None else round(v - mean, 4)]
                    for t, v in points[::step]]
    return out
