"""Internal normalized sample and event types (F05/F06).

Serialization conforms exactly to contracts/normalized-sample.schema.json.
Nothing here invents a wire format for Modules 1-3.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

SCHEMA_VERSION = 1

ORIGINS = ("live", "synthetic", "replay")
RECORDED_ORIGINS = ("live", "synthetic")
QUANTITY_UNITS = {"displacement": "mm", "acceleration": "m/s2"}

EVENT_KINDS = (
    "trial_start",
    "trial_stop",
    "playback_paused",
    "playback_resumed",
    "marker_lost",
    "marker_recovered",
    "source_state",
    "control_state",
    "clock_reset",
    "recording_error",
    "buffer_overflow",
    "record_rejected",
    "fault_injected",
    "fault_cleared",
)
SEVERITIES = ("info", "warning", "error")


class RecordRejected(ValueError):
    """A source record could not be accepted; the reason is preserved."""


def _finite(value: Any) -> bool:
    # bool is a subclass of int in Python; a flag is never a measurement.
    return type(value) in (int, float) and math.isfinite(value)


@dataclass(frozen=True)
class Sample:
    """One normalized numeric measurement.

    `value is None` means missing/invalid. A valid 0.0 is a real measurement
    and is never conflated with missing data.
    """

    source: str
    trial_id: str
    sequence: int
    channel: str
    origin: str
    source_t_ms: float
    timing_basis: str
    quantity: str
    reference_frame: str
    value: Optional[float]
    valid: bool
    reason: str
    confidence: Optional[float] = None
    trial_t_ms: Optional[float] = None
    clock_map_id: Optional[str] = None
    synchronized: bool = False
    recorded_origin: Optional[str] = None

    @property
    def unit(self) -> str:
        return QUANTITY_UNITS[self.quantity]

    @property
    def dedup_key(self) -> tuple:
        return (self.source, self.trial_id, self.sequence, self.channel)

    def validate(self) -> "Sample":
        if self.origin not in ORIGINS:
            raise RecordRejected(f"unknown origin {self.origin!r}")
        if self.origin == "replay":
            if self.recorded_origin not in RECORDED_ORIGINS:
                raise RecordRejected("replay requires recorded_origin live|synthetic")
        elif self.recorded_origin is not None:
            raise RecordRejected("recorded_origin only applies to replay origin")
        if self.quantity not in QUANTITY_UNITS:
            raise RecordRejected(f"unknown quantity {self.quantity!r}")
        if not _finite(self.source_t_ms) or self.source_t_ms < 0:
            raise RecordRejected("source_t_ms must be finite and nonnegative")
        if not isinstance(self.sequence, int) or isinstance(self.sequence, bool) or self.sequence < 0:
            raise RecordRejected("sequence must be a nonnegative integer")
        for name in ("source", "trial_id", "channel", "timing_basis", "reference_frame", "reason"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name):
                raise RecordRejected(f"{name} must be a nonempty string")
        if self.valid:
            if not _finite(self.value):
                raise RecordRejected("a valid sample needs a finite numeric value")
        else:
            if self.value is not None:
                raise RecordRejected("an invalid sample must carry value null")
            if self.confidence not in (0, 0.0, None):
                raise RecordRejected("an invalid sample must carry confidence 0 or null")
        if self.confidence is not None:
            if not _finite(self.confidence) or not 0.0 <= self.confidence <= 1.0:
                raise RecordRejected("confidence must be null or within 0..1")
        if self.synchronized:
            if not _finite(self.trial_t_ms) or self.trial_t_ms < 0:
                raise RecordRejected("a synchronized sample needs a finite trial_t_ms")
            if not isinstance(self.clock_map_id, str) or not self.clock_map_id:
                raise RecordRejected("a synchronized sample needs a clock_map_id")
        else:
            # An unmapped stream carries no trial time. A plausible-looking
            # timestamp is not synchronization.
            if self.trial_t_ms is not None or self.clock_map_id is not None:
                raise RecordRejected("an unsynchronized sample must carry null trial time and map")
        return self

    def to_record(self) -> dict:
        record = {
            "schema_version": SCHEMA_VERSION,
            "type": "sample",
            "source": self.source,
            "trial_id": self.trial_id,
            "sequence": self.sequence,
            "channel": self.channel,
            "origin": self.origin,
            "source_t_ms": self.source_t_ms,
            "timing_basis": self.timing_basis,
            "trial_t_ms": self.trial_t_ms,
            "clock_map_id": self.clock_map_id,
            "synchronized": self.synchronized,
            "quantity": self.quantity,
            "unit": self.unit,
            "reference_frame": self.reference_frame,
            "value": self.value,
            "valid": self.valid,
            "confidence": self.confidence,
            "reason": self.reason,
        }
        if self.recorded_origin is not None:
            record["recorded_origin"] = self.recorded_origin
        return record

    @classmethod
    def from_record(cls, record: dict) -> "Sample":
        if not isinstance(record, dict):
            raise RecordRejected("record must be a JSON object")
        if record.get("type") != "sample":
            raise RecordRejected(f"expected type 'sample', got {record.get('type')!r}")
        if record.get("schema_version") != SCHEMA_VERSION:
            raise RecordRejected(f"unsupported schema_version {record.get('schema_version')!r}")
        quantity = record.get("quantity")
        unit = record.get("unit")
        if quantity in QUANTITY_UNITS and unit != QUANTITY_UNITS[quantity]:
            raise RecordRejected(f"unit {unit!r} does not match quantity {quantity!r}")
        try:
            sample = cls(
                source=record.get("source"),
                trial_id=record.get("trial_id"),
                sequence=record.get("sequence"),
                channel=record.get("channel"),
                origin=record.get("origin"),
                source_t_ms=record.get("source_t_ms"),
                timing_basis=record.get("timing_basis"),
                quantity=quantity,
                reference_frame=record.get("reference_frame"),
                value=record.get("value"),
                valid=record.get("valid"),
                reason=record.get("reason"),
                confidence=record.get("confidence"),
                trial_t_ms=record.get("trial_t_ms"),
                clock_map_id=record.get("clock_map_id"),
                synchronized=bool(record.get("synchronized")),
                recorded_origin=record.get("recorded_origin"),
            )
        except TypeError as exc:
            raise RecordRejected(str(exc)) from exc
        if not isinstance(record.get("valid"), bool):
            raise RecordRejected("valid must be a boolean")
        return sample.validate()

    def as_replay(self) -> "Sample":
        """Relabel for replay while preserving the original provenance."""
        if self.origin == "replay":
            return self
        return Sample(**{**self.__dict__, "origin": "replay", "recorded_origin": self.origin})


@dataclass(frozen=True)
class Event:
    """A non-numeric occurrence: health, tracking, control mode, diagnostics.

    Events are never encoded as fabricated numeric samples.
    """

    source: str
    trial_id: str
    kind: str
    severity: str
    reason: str
    source_t_ms: Optional[float] = None
    trial_t_ms: Optional[float] = None
    clock_map_id: Optional[str] = None
    synchronized: bool = False
    detail: dict = field(default_factory=dict)

    def validate(self) -> "Event":
        if self.kind not in EVENT_KINDS:
            raise RecordRejected(f"unknown event kind {self.kind!r}")
        if self.severity not in SEVERITIES:
            raise RecordRejected(f"unknown severity {self.severity!r}")
        for name in ("source", "trial_id", "reason"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name):
                raise RecordRejected(f"{name} must be a nonempty string")
        if self.source_t_ms is not None and (not _finite(self.source_t_ms) or self.source_t_ms < 0):
            raise RecordRejected("source_t_ms must be null or finite and nonnegative")
        if not isinstance(self.detail, dict):
            raise RecordRejected("detail must be an object")
        return self

    def to_record(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "type": "event",
            "source": self.source,
            "trial_id": self.trial_id,
            "kind": self.kind,
            "severity": self.severity,
            "source_t_ms": self.source_t_ms,
            "trial_t_ms": self.trial_t_ms,
            "clock_map_id": self.clock_map_id,
            "synchronized": self.synchronized,
            "reason": self.reason,
            "detail": self.detail,
        }
