"""Fault injection for independent module testing.

Faults are deliberately separate from waveforms, so any waveform can be run
with any combination of faults. Each fault reproduces a failure the producers
are expected to deliver in the field, named after the behaviour Digital Twin and Analytics must
show when it happens.

Nothing here simulates a hardware defect in a useful engineering sense. It
exercises Digital Twin and Analytics' handling: a lost marker must become a gap, a saturated
IMU sample must be excluded from metrics, a silent source must go stale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence, Tuple

Window = Tuple[float, float]
UNTIL_CLEARED = float("inf")


def _span(start: float, end: float) -> str:
    if end == UNTIL_CLEARED:
        return "until cleared" if start <= 0 else f"from {start / 1000:g}s"
    return f"{start / 1000:g}-{end / 1000:g}s"


def _ms(value):
    return None if value == UNTIL_CLEARED else value


@dataclass(frozen=True)
class FaultPlan:
    """What goes wrong, and when, in milliseconds of generated time."""

    # One or more targets lose tracking for a window: (channel, start_ms, end_ms).
    marker_loss: Tuple[Tuple[str, float, float], ...] = ()
    # The CV fixed reference is lost: every CV displacement becomes unavailable.
    reference_loss: Optional[Window] = None
    # Accelerations beyond this magnitude (m/s2) are reported saturated/invalid.
    imu_saturation_limit: Optional[float] = None
    # A source stops producing for a window: (source_id, start_ms, end_ms).
    source_dropout: Tuple[Tuple[str, float, float], ...] = ()
    # Every Nth CV frame is delivered twice (same sequence).
    duplicate_every: Optional[int] = None
    # Every Nth pair of CV frames is delivered in the wrong order.
    reorder_every: Optional[int] = None
    # Sources deliberately left out of the clock registry.
    unmapped_sources: Tuple[str, ...] = ()
    # When set, every window above repeats with this period. Useful for a live
    # demonstration, where a one-shot fault 6 seconds in is easy to miss.
    repeat_every_ms: Optional[float] = None
    # Realistic sensor errors. A real MEMS accelerometer reads with a small
    # constant offset (bias) and noise; a camera position jitters by a fraction
    # of a pixel. Off by default, so clean runs stay exact for verification.
    imu_bias_m_s2: Tuple[Tuple[str, float], ...] = ()   # (sensor id, offset)
    imu_noise_m_s2: float = 0.0                          # standard deviation
    cv_noise_mm: float = 0.0                             # standard deviation
    notes: str = ""

    def imu_bias(self, sensor: str) -> float:
        return dict(self.imu_bias_m_s2).get(sensor, 0.0)

    @property
    def sensor_errors(self) -> bool:
        return bool(self.imu_bias_m_s2 or self.imu_noise_m_s2 or self.cv_noise_mm)

    def _phase(self, t_ms: float) -> float:
        if self.repeat_every_ms and self.repeat_every_ms > 0:
            return t_ms % self.repeat_every_ms
        return t_ms

    def marker_lost(self, channel: str, t_ms: float) -> bool:
        phase = self._phase(t_ms)
        return any(c == channel and start <= phase < end for c, start, end in self.marker_loss)

    def reference_lost(self, t_ms: float) -> bool:
        if self.reference_loss is None:
            return False
        phase = self._phase(t_ms)
        return self.reference_loss[0] <= phase < self.reference_loss[1]

    def source_down(self, source: str, t_ms: float) -> bool:
        phase = self._phase(t_ms)
        return any(s == source and start <= phase < end for s, start, end in self.source_dropout)

    def saturated(self, value_m_s2: float) -> bool:
        return (self.imu_saturation_limit is not None
                and abs(value_m_s2) > self.imu_saturation_limit)

    def affected_channels(self) -> tuple:
        return tuple(sorted({c for c, _, _ in self.marker_loss}))

    def describe(self) -> dict:
        return {
            "marker_loss": [
                {"channel": c, "from_ms": s, "to_ms": _ms(e)} for c, s, e in self.marker_loss
            ],
            "reference_loss": (
                None if self.reference_loss is None
                else {"from_ms": self.reference_loss[0], "to_ms": _ms(self.reference_loss[1])}
            ),
            "imu_saturation_limit_m_s2": self.imu_saturation_limit,
            "source_dropout": [
                {"source": s, "from_ms": a, "to_ms": _ms(b)} for s, a, b in self.source_dropout
            ],
            "duplicate_every": self.duplicate_every,
            "reorder_every": self.reorder_every,
            "unmapped_sources": list(self.unmapped_sources),
            "repeat_every_ms": self.repeat_every_ms,
            "imu_bias_m_s2": dict(self.imu_bias_m_s2),
            "imu_noise_m_s2": self.imu_noise_m_s2,
            "cv_noise_mm": self.cv_noise_mm,
            "notes": self.notes,
        }

    def summary(self) -> str:
        parts = []
        for channel, start, end in self.marker_loss:
            parts.append(f"{channel} lost {_span(start, end)}")
        if self.reference_loss:
            parts.append(f"CV reference lost {_span(*self.reference_loss)}")
        if self.imu_saturation_limit is not None:
            parts.append(f"IMU saturates beyond {self.imu_saturation_limit:g} m/s2")
        for source, start, end in self.source_dropout:
            parts.append(f"{source} silent {_span(start, end)}")
        if self.duplicate_every:
            parts.append(f"every {self.duplicate_every}th CV frame duplicated")
        if self.reorder_every:
            parts.append(f"every {self.reorder_every}th CV pair out of order")
        if self.unmapped_sources:
            parts.append("unmapped clock: " + ", ".join(self.unmapped_sources))
        if self.sensor_errors:
            parts.append(f"sensor errors (IMU bias + {self.imu_noise_m_s2:g} m/s2 noise, "
                         f"camera {self.cv_noise_mm:g} mm noise)")
        text = "; ".join(parts) or "no injected faults"
        if parts and self.repeat_every_ms:
            text += f" (repeating every {self.repeat_every_ms / 1000:g}s)"
        return text


NONE = FaultPlan(notes="Clean run.")
