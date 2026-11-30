"""OFF vs ON comparison (F16).

Manual shaking differs between runs, so a lower roof peak is never by itself
evidence that active control worked. Every comparison carries the measured base
input for both trials and an explicit comparability verdict. A synthetic trial
and a measured trial cannot be compared as physical evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

BASE_CHANNEL = "BASE"


@dataclass
class Comparison:
    channel: str
    unit: str
    metric_name: str
    off_value: Optional[float]
    on_value: Optional[float]
    reduction_pct: Optional[float]
    available: bool
    reason: Optional[str]
    warnings: list

    def to_dict(self) -> dict:
        return {
            "channel": self.channel,
            "unit": self.unit,
            "metric": self.metric_name,
            "off_value": self.off_value,
            "on_value": self.on_value,
            "reduction_pct": self.reduction_pct,
            "available": self.available,
            "reason": self.reason,
            "warnings": self.warnings,
        }


def reduction_percent(off_value, on_value, near_zero=0.0):
    """100 * (OFF - ON) / OFF, or (None, reason) when it is not defined."""
    if off_value is None or on_value is None:
        return None, "a metric is unavailable for one of the trials"
    if off_value == 0:
        return None, "OFF metric is zero; a percentage change is undefined"
    if abs(off_value) <= near_zero:
        return None, f"OFF metric {off_value} is at or below the agreed noise threshold {near_zero}"
    return 100.0 * (off_value - on_value) / off_value, None


def _find(metrics, channel, key):
    for entry in metrics:
        if entry.get("channel") == channel:
            if key == "rms" and not entry.get("rms_available"):
                return None
            return entry.get(key)
    return None


def _base_context(summary):
    metrics = summary.get("metrics", [])
    return {
        "base_peak_abs": _find(metrics, BASE_CHANNEL, "peak_abs"),
        "base_rms": _find(metrics, BASE_CHANNEL, "rms"),
        "duration_ms": summary.get("duration_ms"),
        "control_mode": summary.get("control_mode"),
        "origin": summary.get("origin"),
        "recorded_origin": summary.get("recorded_origin"),
    }


def comparability_warnings(off_summary, on_summary, amplitude_tolerance=0.25,
                           duration_tolerance=0.25):
    """Surface every reason two trials may not be comparable. Never silently pass."""
    warnings = []
    off_ctx = _base_context(off_summary)
    on_ctx = _base_context(on_summary)

    off_mode = (off_ctx["control_mode"] or "UNKNOWN").upper()
    on_mode = (on_ctx["control_mode"] or "UNKNOWN").upper()
    if off_mode != "OFF":
        warnings.append(f"OFF trial reports control mode {off_mode}; UNKNOWN is not OFF")
    if on_mode != "ON":
        warnings.append(f"ON trial reports control mode {on_mode}; UNKNOWN is not ON")

    origins = {off_ctx["origin"], on_ctx["origin"]}
    if origins - {"live"}:
        warnings.append(
            "at least one trial is not live measurement "
            f"({off_ctx['origin']} vs {on_ctx['origin']}); this is not physical evidence"
        )
    if off_ctx["origin"] != on_ctx["origin"]:
        warnings.append("mixed provenance: the two trials have different data origins")

    for name, key in (("peak", "base_peak_abs"), ("RMS", "base_rms")):
        off_value, on_value = off_ctx[key], on_ctx[key]
        if off_value is None or on_value is None:
            warnings.append(f"measured base-input {name} missing for at least one trial")
            continue
        reference = max(abs(off_value), abs(on_value))
        if reference > 0 and abs(off_value - on_value) / reference > amplitude_tolerance:
            warnings.append(
                f"base-input {name} differs by more than "
                f"{amplitude_tolerance:.0%} ({off_value:.3f} vs {on_value:.3f} mm); "
                "improvement cannot be attributed to active control alone"
            )

    off_duration, on_duration = off_ctx["duration_ms"], on_ctx["duration_ms"]
    if off_duration and on_duration:
        reference = max(off_duration, on_duration)
        if reference > 0 and abs(off_duration - on_duration) / reference > duration_tolerance:
            warnings.append(
                f"trial durations differ by more than {duration_tolerance:.0%} "
                f"({off_duration:.0f} vs {on_duration:.0f} ms)"
            )
    else:
        warnings.append("trial duration missing for at least one trial")

    return warnings, off_ctx, on_ctx


def compare_trials(off_summary, on_summary, channel, metric_name="peak_abs",
                   near_zero=0.0, amplitude_tolerance=0.25):
    warnings, off_ctx, on_ctx = comparability_warnings(
        off_summary, on_summary, amplitude_tolerance=amplitude_tolerance
    )
    off_value = _find(off_summary.get("metrics", []), channel, metric_name)
    on_value = _find(on_summary.get("metrics", []), channel, metric_name)
    unit = (
        _find(off_summary.get("metrics", []), channel, "unit")
        or _find(on_summary.get("metrics", []), channel, "unit")
        or "unknown"
    )
    value, reason = reduction_percent(off_value, on_value, near_zero=near_zero)
    comparison = Comparison(
        channel=channel, unit=unit, metric_name=metric_name,
        off_value=off_value, on_value=on_value, reduction_pct=value,
        available=value is not None, reason=reason, warnings=warnings,
    )
    return comparison, {"off": off_ctx, "on": on_ctx}
