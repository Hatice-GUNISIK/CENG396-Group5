"""Module 3 record -> normalized samples (F06).

The M3 field names are preserved, not renamed. M3 positions are relative to the
fixed support and trial zero, never to the moving base.
"""

from __future__ import annotations

from typing import Iterable, List

from ..model import Event, RecordRejected, Sample
from .base import RawRecord

CV_REFERENCE_FRAME = "fixed_support_trial_zero"
EXPECTED_MARKERS = ("BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3")
CV_EVENT_KINDS = {"marker_lost": "marker_lost", "marker_recovered": "marker_recovered"}


class CvRecordAdapter:
    """Stateless normalizer for one M3 `type: measurement` record."""

    def __init__(self, clocks, source_override=None, origin="synthetic",
                 recorded_origin=None, reference_frame=CV_REFERENCE_FRAME,
                 expected_markers: Iterable[str] = EXPECTED_MARKERS):
        self.clocks = clocks
        self.source_override = source_override
        self.origin = origin
        self.recorded_origin = recorded_origin
        self.reference_frame = reference_frame
        self.expected_markers = tuple(expected_markers)

    def normalize(self, record: dict) -> RawRecord:
        if not isinstance(record, dict):
            raise RecordRejected("record must be a JSON object")
        if record.get("type") != "measurement":
            raise RecordRejected(f"expected type 'measurement', got {record.get('type')!r}")
        if record.get("schema_version") != 1:
            raise RecordRejected(f"unsupported schema_version {record.get('schema_version')!r}")
        source = self.source_override or record.get("source")
        if not isinstance(source, str) or not source:
            raise RecordRejected("record needs a nonempty source")
        trial_id = record.get("trial_id")
        if not isinstance(trial_id, str) or not trial_id:
            raise RecordRejected("record needs a nonempty trial_id")
        frame_id = record.get("frame_id")
        if not isinstance(frame_id, int) or isinstance(frame_id, bool) or frame_id < 0:
            raise RecordRejected("frame_id must be a nonnegative integer")
        t_ms = record.get("t_ms")
        if type(t_ms) not in (int, float) or t_ms != t_ms or t_ms in (float("inf"), float("-inf")):
            raise RecordRejected("t_ms must be a finite number")
        timing_basis = record.get("timing_basis") or "unspecified"
        status = record.get("status") or "unknown"
        markers = record.get("markers")
        if not isinstance(markers, list) or not markers:
            raise RecordRejected("record needs a nonempty markers list")

        trial_t_ms, clock_map_id, synchronized = self.clocks.map_time(source, t_ms)
        reference_lost = status == "reference_lost"

        samples: List[Sample] = []
        rejected: List[str] = []
        seen = set()
        for marker in markers:
            if not isinstance(marker, dict):
                rejected.append("marker entry must be an object")
                continue
            name = marker.get("name")
            if not isinstance(name, str) or not name:
                rejected.append("marker needs a name")
                continue
            if name in seen:
                rejected.append(f"duplicate marker {name} in one frame")
                continue
            seen.add(name)
            if self.expected_markers and name not in self.expected_markers:
                rejected.append(f"unconfigured marker {name}")
                continue
            value = marker.get("x_mm")
            valid = bool(marker.get("valid")) and not reference_lost
            reason = marker.get("reason") or ("reference_lost" if reference_lost else "unspecified")
            confidence = marker.get("confidence")
            if reference_lost:
                # A lost reference invalidates every CV displacement, not just
                # the marker that happens to be occluded.
                value, confidence, reason = None, 0, "reference_lost"
            if not valid:
                value, confidence = None, 0 if confidence is not None else None
            try:
                samples.append(
                    Sample(
                        source=source,
                        trial_id=trial_id,
                        sequence=frame_id,
                        channel=name,
                        origin=self.origin,
                        recorded_origin=self.recorded_origin,
                        source_t_ms=float(t_ms),
                        timing_basis=timing_basis,
                        quantity="displacement",
                        reference_frame=self.reference_frame,
                        value=None if value is None else float(value),
                        valid=valid,
                        reason=reason,
                        confidence=confidence,
                        trial_t_ms=trial_t_ms,
                        clock_map_id=clock_map_id,
                        synchronized=synchronized,
                    ).validate()
                )
            except RecordRejected as exc:
                rejected.append(f"{name}: {exc}")

        missing = [m for m in self.expected_markers if m not in seen]
        for name in missing:
            rejected.append(f"configured marker {name} absent from frame {frame_id}")

        events: List[Event] = []
        if reference_lost:
            events.append(
                Event(
                    source=source, trial_id=trial_id, kind="source_state", severity="error",
                    reason="CV reference lost; all CV displacements unavailable",
                    source_t_ms=float(t_ms), trial_t_ms=trial_t_ms,
                    clock_map_id=clock_map_id, synchronized=synchronized,
                    detail={"status": status},
                ).validate()
            )
        for raw_event in record.get("events") or []:
            if not isinstance(raw_event, dict):
                rejected.append("event entry must be an object")
                continue
            kind = CV_EVENT_KINDS.get(raw_event.get("type"))
            if kind is None:
                rejected.append(f"unknown CV event type {raw_event.get('type')!r}")
                continue
            events.append(
                Event(
                    source=source, trial_id=trial_id, kind=kind,
                    severity="warning" if kind == "marker_lost" else "info",
                    reason=f"M3 reported {kind}",
                    source_t_ms=float(raw_event.get("t_ms", t_ms)),
                    trial_t_ms=trial_t_ms, clock_map_id=clock_map_id,
                    synchronized=synchronized,
                    detail={k: v for k, v in raw_event.items() if k != "type"},
                ).validate()
            )

        return RawRecord(
            source=source, raw=record, samples=samples, events=events,
            source_t_ms=float(t_ms), rejected=rejected,
        )
