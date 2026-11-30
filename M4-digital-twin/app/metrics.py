"""Per-trial metrics (F15).

peak = max(|x_i|) over finite, valid samples in the window.

Time-weighted RMS, trapezoidal on the squared signal, with no mean removal:

    RMS = sqrt( sum(0.5 * (x_i^2 + x_(i+1)^2) * dt) / sum(dt) )

Only adjacent pairs in the *full* in-window series contribute, and only when
both endpoints are valid, dt > 0, dt <= max_analysis_gap_ms and no segment
boundary lies between them. Missing values are never bridged. Interpolated
display values never enter a metric.

Coverage is eligible duration divided by requested window duration. Below the
configured acceptance threshold the RMS is reported unavailable rather than
quietly weak.

dt is handled in milliseconds throughout; the unit cancels in integral/duration,
so the RMS carries the sample unit (mm or m/s2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from typing import Iterable, List, Optional, Sequence, Tuple


@dataclass
class MetricResult:
    channel: str
    unit: str
    peak_abs: Optional[float]
    rms: Optional[float]
    coverage: Optional[float]
    eligible_duration_ms: float
    requested_duration_ms: Optional[float]
    valid_count: int
    invalid_count: int
    pair_count: int
    max_gap_observed_ms: Optional[float]
    interval_ms: Optional[Tuple[float, float]]
    rms_available: bool
    unavailable_reason: Optional[str]
    policy: dict

    def to_dict(self) -> dict:
        data = asdict(self)
        if self.interval_ms is not None:
            data["interval_ms"] = list(self.interval_ms)
        return data


def _finite(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def compute_metrics(
    points: Iterable[dict],
    channel: str,
    unit: str,
    max_analysis_gap_ms: float,
    min_coverage: float = 0.0,
    interval_ms: Optional[Tuple[float, float]] = None,
    boundaries_ms: Sequence[float] = (),
) -> MetricResult:
    policy = {
        "max_analysis_gap_ms": max_analysis_gap_ms,
        "min_coverage": min_coverage,
        "rms": "time-weighted trapezoidal on squared samples, no mean removal",
        "ordering": "accepted samples sorted by display time for offline recomputation",
        "boundaries_ms": list(boundaries_ms),
    }

    series: List[dict] = []
    for point in points:
        t_ms = point.get("t_ms")
        if not _finite(t_ms):
            continue
        if interval_ms is not None and not (interval_ms[0] <= t_ms <= interval_ms[1]):
            continue
        valid = bool(point.get("valid")) and _finite(point.get("value"))
        series.append({"t_ms": float(t_ms), "value": point.get("value"), "valid": valid})
    series.sort(key=lambda p: p["t_ms"])

    valid_points = [p for p in series if p["valid"]]
    invalid_count = len(series) - len(valid_points)
    requested_duration = None
    if interval_ms is not None:
        requested_duration = float(interval_ms[1] - interval_ms[0])

    peak = max((abs(float(p["value"])) for p in valid_points), default=None)

    integral = 0.0
    duration = 0.0
    pair_count = 0
    max_gap_observed = None
    sorted_boundaries = sorted(float(b) for b in boundaries_ms)
    for first, second in zip(series, series[1:]):
        dt = second["t_ms"] - first["t_ms"]
        if not first["valid"] or not second["valid"]:
            continue
        if dt <= 0:
            continue
        max_gap_observed = dt if max_gap_observed is None else max(max_gap_observed, dt)
        if dt > max_analysis_gap_ms:
            continue
        if any(first["t_ms"] < b < second["t_ms"] for b in sorted_boundaries):
            continue
        a = float(first["value"])
        b = float(second["value"])
        integral += 0.5 * (a * a + b * b) * dt
        duration += dt
        pair_count += 1

    coverage = None
    if requested_duration and requested_duration > 0:
        coverage = duration / requested_duration

    rms = None
    available = False
    reason = None
    if len(valid_points) < 2:
        reason = "fewer than two valid samples in the window"
    elif pair_count == 0 or duration <= 0:
        reason = "no eligible adjacent pair within the configured maximum gap"
    elif coverage is not None and coverage < min_coverage:
        reason = f"coverage {coverage:.3f} below acceptance threshold {min_coverage:.3f}"
        rms = math.sqrt(integral / duration)
    else:
        rms = math.sqrt(integral / duration)
        available = True

    # `rms` may hold a computed value that failed the coverage gate; consumers
    # must check `rms_available` before presenting it as a trial result.
    return MetricResult(
        channel=channel, unit=unit, peak_abs=peak, rms=rms,
        coverage=coverage, eligible_duration_ms=duration,
        requested_duration_ms=requested_duration,
        valid_count=len(valid_points), invalid_count=invalid_count,
        pair_count=pair_count, max_gap_observed_ms=max_gap_observed,
        interval_ms=interval_ms, rms_available=available,
        unavailable_reason=reason, policy=policy,
    )


def metrics_for_buffers(buffers, acceptance, interval_ms=None, boundaries_ms=()) -> List[dict]:
    """Metrics for every buffered channel, newest window first."""
    results = []
    for buffer in buffers:
        points = list(buffer.points)
        window = interval_ms
        if window is None and points:
            times = [p["t_ms"] for p in points if p["t_ms"] is not None]
            if times:
                window = (min(times), max(times))
        result = compute_metrics(
            points, channel=buffer.channel, unit=buffer.unit,
            max_analysis_gap_ms=acceptance.max_analysis_gap_ms,
            min_coverage=acceptance.min_coverage,
            interval_ms=window, boundaries_ms=boundaries_ms,
        )
        payload = result.to_dict()
        payload["source"] = buffer.source
        payload["quantity"] = buffer.quantity
        payload["reference_frame"] = buffer.reference_frame
        results.append(payload)
    return results
