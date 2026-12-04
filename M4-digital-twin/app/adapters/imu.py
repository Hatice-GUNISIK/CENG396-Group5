"""Module 2 record -> normalized samples (the format in EXPECTATIONS.md, section 3).

One `measurement` record is one acquisition cycle: one timestamp, every sensor
listed (a failed one as null with a reason). Above 200 Hz a record may carry a
`samples` batch of such cycles. `status` and `event` records become health
events; they are never turned into numbers.
"""

from __future__ import annotations

import math
from typing import List

from ..model import Event, RecordRejected, Sample
from .base import RawRecord

IMU_REFERENCE_FRAME = "configured_sensor_x"
SENSOR_CHANNELS = {
    "BASE": "base_accel_x",
    "STAGE": "stage_accel_x",
    "FLOOR_1": "floor1_accel_x",
    "FLOOR_2": "floor2_accel_x",
    "FLOOR_3": "roof_accel_x",
}
M2_EVENT_KINDS = ("sensor_lost", "sensor_recovered", "saturation_start", "saturation_end",
                  "clock_reset", "config_changed")


def is_imu_record(record: dict) -> bool:
    kind = record.get("type")
    if kind == "measurement":
        return isinstance(record.get("sensors"), list) or isinstance(record.get("samples"), list)
    if kind == "status":
        return "sample_rate_hz" in record or str(record.get("source", "")).startswith("m2")
    if kind == "event":
        return record.get("kind") in M2_EVENT_KINDS and "severity" not in record
    return False


def _finite(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


class ImuRecordAdapter:
    """Stateless apart from the last reported status, so a status record only
    becomes an event when something in it changes."""

    def __init__(self, clocks, origin="live", recorded_origin=None, source_override=None):
        self.clocks = clocks
        self.origin = origin
        self.recorded_origin = recorded_origin
        self.source_override = source_override
        self._last_status = None

    def normalize(self, record: dict) -> RawRecord:
        if not isinstance(record, dict):
            raise RecordRejected("record must be a JSON object")
        if record.get("schema_version") != 1:
            raise RecordRejected(f"unsupported schema_version {record.get('schema_version')!r}")
        source = self.source_override or record.get("source")
        if not isinstance(source, str) or not source:
            raise RecordRejected("record needs a nonempty source")
        kind = record.get("type")
        if kind == "measurement":
            return self._measurement(source, record)
        if kind == "status":
            return self._status(source, record)
        if kind == "event":
            return self._event(source, record)
        raise RecordRejected(f"unsupported M2 record type {kind!r}")

    # -- measurements --------------------------------------------------------
    def _measurement(self, source: str, record: dict) -> RawRecord:
        trial_id = record.get("trial_id") or "none"
        timing_basis = record.get("timing_basis") or "unspecified"
        cycles = record["samples"] if isinstance(record.get("samples"), list) else [record]
        samples: List[Sample] = []
        rejected: List[str] = []
        first_t = None
        for cycle in cycles:
            if not isinstance(cycle, dict):
                rejected.append("cycle must be an object")
                continue
            t_ms, sequence = cycle.get("t_ms"), cycle.get("sequence")
            if not _finite(t_ms):
                rejected.append("t_ms must be a finite number")
                continue
            if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 0:
                rejected.append("sequence must be a nonnegative integer")
                continue
            first_t = t_ms if first_t is None else first_t
            trial_t_ms, clock_map_id, synchronized = self.clocks.map_time(source, t_ms)
            sensors = cycle.get("sensors")
            if not isinstance(sensors, list) or not sensors:
                rejected.append(f"cycle {sequence} has no sensors list")
                continue
            for reading in sensors:
                if not isinstance(reading, dict):
                    rejected.append("sensor entry must be an object")
                    continue
                sensor_id = reading.get("id")
                channel = SENSOR_CHANNELS.get(sensor_id)
                if channel is None:
                    rejected.append(f"unknown sensor id {sensor_id!r}")
                    continue
                value = reading.get("ax_m_s2")
                valid = bool(reading.get("valid")) and _finite(value)
                reason = reading.get("reason") or ("ok" if valid else "unspecified")
                if not valid and reason == "ok":
                    reason = "invalid_value"
                try:
                    samples.append(Sample(
                        source=source, trial_id=trial_id, sequence=sequence, channel=channel,
                        origin=self.origin, recorded_origin=self.recorded_origin,
                        source_t_ms=float(t_ms), timing_basis=timing_basis,
                        quantity="acceleration", reference_frame=IMU_REFERENCE_FRAME,
                        value=float(value) if valid else None, valid=valid, reason=reason,
                        confidence=None if valid else 0,
                        trial_t_ms=trial_t_ms, clock_map_id=clock_map_id,
                        synchronized=synchronized,
                    ).validate())
                except RecordRejected as exc:
                    rejected.append(f"{sensor_id}: {exc}")
        if first_t is None:
            raise RecordRejected("measurement has no usable cycle")
        return RawRecord(source=source, raw=record, samples=samples,
                         source_t_ms=float(first_t), rejected=rejected)

    # -- status and events ----------------------------------------------------
    def _status(self, source: str, record: dict) -> RawRecord:
        t_ms = record.get("t_ms")
        if not _finite(t_ms):
            raise RecordRejected("status needs a finite t_ms")
        watched = {k: record.get(k) for k in ("state", "sample_rate_hz", "full_scale_g",
                                              "gravity_removed", "x_axis", "filters",
                                              "placement", "bias_m_s2")}
        events = []
        if watched != self._last_status:
            self._last_status = watched
            state = record.get("state") or "unknown"
            trial_t_ms, clock_map_id, synchronized = self.clocks.map_time(source, t_ms)
            note = record.get("notes")
            events.append(Event(
                source=source, trial_id=record.get("trial_id") or "none", kind="source_state",
                severity="info" if state == "ok" else "warning",
                reason=f"M2 status: {state}" + (f" ({note})" if note else ""),
                source_t_ms=float(t_ms), trial_t_ms=trial_t_ms, clock_map_id=clock_map_id,
                synchronized=synchronized,
                detail={k: v for k, v in record.items() if k not in ("type", "schema_version")},
            ).validate())
        return RawRecord(source=source, raw=record, events=events, source_t_ms=float(t_ms))

    def _event(self, source: str, record: dict) -> RawRecord:
        t_ms = record.get("t_ms")
        if not _finite(t_ms):
            raise RecordRejected("event needs a finite t_ms")
        m2_kind = record.get("kind")
        if m2_kind not in M2_EVENT_KINDS:
            raise RecordRejected(f"unknown M2 event kind {m2_kind!r}")
        trial_t_ms, clock_map_id, synchronized = self.clocks.map_time(source, t_ms)
        bad = m2_kind in ("sensor_lost", "saturation_start", "clock_reset")
        sensor = record.get("sensor_id")
        event = Event(
            source=source, trial_id=record.get("trial_id") or "none",
            kind="clock_reset" if m2_kind == "clock_reset" else "source_state",
            severity="warning" if bad else "info",
            reason=f"M2 {m2_kind}" + (f" {sensor}" if sensor else "")
                   + (f": {record['reason']}" if record.get("reason") else ""),
            source_t_ms=float(t_ms), trial_t_ms=trial_t_ms, clock_map_id=clock_map_id,
            synchronized=synchronized,
            detail={k: v for k, v in record.items() if k not in ("type", "schema_version")},
        ).validate()
        return RawRecord(source=source, raw=record, events=[event], source_t_ms=float(t_ms))
