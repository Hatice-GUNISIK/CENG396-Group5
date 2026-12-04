"""Replay a recorded JSONL file through the normal ingestion path.

Replay never generates new physics. Original provenance is preserved: a replayed
synthetic recording stays labelled synthetic (`origin=replay`,
`recorded_origin=synthetic`), so it can never be presented as measured data.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Iterator, List

from ..model import Event, RecordRejected, Sample
from ..pacing import PlaybackClock
from .base import RawRecord, SourceAdapter
from .cv import CvRecordAdapter
from .imu import ImuRecordAdapter, is_imu_record

MAX_LINE_BYTES = 1 << 20


class JsonlReplayAdapter(SourceAdapter):
    origin = "replay"
    label = "REPLAY"

    def __init__(self, clocks, path, speed=1.0, paced=True,
                 recorded_origin="synthetic", source_override=None, playback=None,
                 start_ms=None, end_ms=None):
        self.clocks = clocks
        self.path = Path(path).expanduser()
        self.source_id = f"replay:{self.path.name}"
        self.label = f"REPLAY ({self.path.name})"
        if not math.isfinite(speed) or speed <= 0:
            raise ValueError("replay speed must be positive and finite")
        self.speed = float(speed)
        self.paced = paced
        self.recorded_origin = recorded_origin
        self.source_override = source_override
        self._cv = CvRecordAdapter(clocks, source_override=source_override,
                                   origin="replay", recorded_origin=recorded_origin)
        self._imu = ImuRecordAdapter(clocks, origin="replay", recorded_origin=recorded_origin,
                                     source_override=source_override)
        self.playback = playback
        # Optional stretch to play, in ms from the file's first record. A
        # record's OFF and ON runs are both cut to the same stretch of shaking.
        self.start_ms = float(start_ms) if start_ms is not None else None
        self.end_ms = float(end_ms) if end_ms is not None else None
        self._stop = False
        self.rejected_lines: List[str] = []

    def stop(self) -> None:
        self._stop = True

    def _normalize_line(self, line: str, line_number: int) -> RawRecord:
        if len(line.encode("utf-8")) > MAX_LINE_BYTES:
            raise RecordRejected(f"line {line_number}: record exceeds size cap")
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise RecordRejected(f"line {line_number}: {exc}") from exc
        if not isinstance(record, dict):
            raise RecordRejected(f"line {line_number}: record must be a JSON object")
        kind = record.get("type")
        if is_imu_record(record):
            return self._imu.normalize(record)
        if kind == "measurement" and isinstance(record.get("markers"), list):
            return self._cv.normalize(record)
        if kind == "sample":
            sample = Sample.from_record(record).as_replay()
            return RawRecord(source=sample.source, raw=record, samples=[sample],
                             source_t_ms=sample.source_t_ms)
        if kind == "event":
            event = Event(
                source=record.get("source") or "replay",
                trial_id=record.get("trial_id") or "replay",
                kind=record.get("kind"), severity=record.get("severity") or "info",
                reason=record.get("reason") or "replayed event",
                source_t_ms=record.get("source_t_ms"),
                trial_t_ms=record.get("trial_t_ms"),
                clock_map_id=record.get("clock_map_id"),
                synchronized=bool(record.get("synchronized")),
                detail=record.get("detail") or {},
            ).validate()
            return RawRecord(source=event.source, raw=record, events=[event],
                             source_t_ms=event.source_t_ms or 0.0)
        if kind == "fixture_metadata":
            return RawRecord(source="replay", raw=record, source_t_ms=0.0,
                             rejected=[f"line {line_number}: metadata record skipped"])
        raise RecordRejected(f"line {line_number}: unsupported record type {kind!r}")

    def records(self) -> Iterator[RawRecord]:
        playback = self.playback or PlaybackClock()
        origin_ms = None
        with self.path.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if self._stop:
                    return
                if not line.strip():
                    continue
                try:
                    raw_record = self._normalize_line(line, line_number)
                except RecordRejected as exc:
                    self.rejected_lines.append(str(exc))
                    yield RawRecord(source="replay", raw={}, source_t_ms=0.0,
                                    rejected=[str(exc)])
                    continue
                if origin_ms is None:
                    origin_ms = raw_record.source_t_ms
                elapsed = raw_record.source_t_ms - origin_ms
                if self.start_ms is not None and elapsed < self.start_ms:
                    continue
                if self.end_ms is not None and elapsed > self.end_ms:
                    return
                if self.paced:
                    due = (elapsed - (self.start_ms or 0.0)) / (1000.0 * self.speed)
                    if not playback.wait_until(due, lambda: self._stop):
                        return
                yield raw_record
