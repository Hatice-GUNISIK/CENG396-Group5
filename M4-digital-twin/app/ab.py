"""Stabilizer OFF vs ON under one identical input.

Runs the configured test waveform and faults twice through the real ingestion
path - once with the mock controller reporting OFF, once ON - and returns both
responses on one timeline, so the two can be watched side by side.

Identical input is only possible in simulation. A hand-shaken physical trial
never repeats exactly, which is why the summary also reports transmissibility
(roof RMS divided by measured base-input RMS): a normalised figure that stays
meaningful when the two inputs differ.

Everything here is software test data. The improvement it shows follows from
the mock controller's two settings - its gain and its latency - not from any
property of the hardware. For a single sine the dashboard also shows the
reduction those two settings predict in closed form, so the measured figure can
be checked against it on screen.
"""

from __future__ import annotations

import bisect
import cmath
import math
from typing import Optional

from .compare import reduction_percent
from .scenarios import Scenario, run_scenario

CV_SOURCE = "cv_sim"
M1_SOURCE = "m1_sim"
CHANNELS = ("BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3")
FLOORS = ("FLOOR_1", "FLOOR_2", "FLOOR_3")
MIN_WINDOW_MS = 2500.0


def _finite_or_none(value) -> Optional[float]:
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _series(buffer):
    if buffer is None:
        return [], []
    times = [float(p["t_ms"]) for p in buffer.points]
    values = [_finite_or_none(p["value"]) if p["valid"] else None for p in buffer.points]
    return times, values


def _resample(times, values, at):
    """Nearest earlier sample, for display alignment only. Never invents a
    value across a gap: an invalid sample stays None."""
    out = []
    for t in at:
        index = bisect.bisect_right(times, t) - 1
        out.append(values[index] if 0 <= index < len(values) else None)
    return out


def _metric(run, channel, key):
    entry = run.metrics.get(channel)
    if entry is None:
        return None
    if key == "rms":
        return _finite_or_none(entry["rms"]) if entry["rms_available"] else None
    return _finite_or_none(entry.get(key))


def _round(values, digits=3):
    return [None if v is None else round(v, digits) for v in values]


CAVEAT = ("Simulated. Each instant is computed twice from one generated base signal - "
          "stabilizer OFF and ON - which no physical trial can repeat. The improvement "
          "follows from the mock controller's gain and latency, not from a measurement "
          "of the stabilizer.")


def window_ms_for(waveform) -> float:
    """A sliding window spanning whole cycles keeps the live figure from
    rippling just because the window cuts a cycle in half."""
    cycle = waveform.cycle_seconds
    if cycle:
        cycles = max(1, math.ceil(MIN_WINDOW_MS / (cycle * 1000.0)))
        return cycles * cycle * 1000.0
    return 3000.0


def model_info(config) -> dict:
    """What the mock controller's two settings predict - a formula, not a
    measurement. It exists only for a single sine below the stroke limit."""
    waveform = config.build_waveform()
    gain = config.mock_control_gain
    latency_s = config.mock_control_latency_ms / 1000.0
    predicted = None
    note = ("no closed form: this input mixes frequencies, so each floor can differ")
    if waveform.name == "sine" and gain * abs(waveform.amplitude_mm) > 12.0:
        note = "the stage hits its 12 mm stroke limit, so the linear prediction no longer holds"
    elif waveform.name == "sine":
        residual = abs(1 - gain * cmath.exp(-2j * math.pi * waveform.frequency_hz * latency_s))
        predicted = 100.0 * (1.0 - residual)
        note = (f"100 x (1 - |1 - {gain:g} x e^(-j 2 pi {waveform.frequency_hz:g} Hz "
                f"x {config.mock_control_latency_ms:g} ms)|)")
    return {
        "control_gain": gain,
        "control_latency_ms": config.mock_control_latency_ms,
        "predicted_reduction_pct": predicted,
        "prediction_note": note,
        "window_ms": window_ms_for(waveform),
        "waveform": waveform.label,
        "faults": config.build_faults().summary(),
        "caveat": CAVEAT,
    }


def ab_comparison(config, duration_ms: float = 20000.0) -> dict:
    waveform = config.build_waveform()
    faults = config.build_faults()
    runs = {}
    for label, control_on in (("off", False), ("on", True)):
        scenario = Scenario(
            id=f"AB-{label.upper()}", title=f"control {label.upper()}",
            verification_ids=(), waveform=waveform, faults=faults,
            control_on=control_on, duration_ms=duration_ms,
            unmapped_sources=faults.unmapped_sources,
            control_gain=config.mock_control_gain,
            control_latency_ms=config.mock_control_latency_ms,
        )
        runs[label] = run_scenario(scenario, acceptance=config.acceptance)

    timeline, _ = _series(runs["off"].buffers.get(CV_SOURCE, "BASE"))
    frames = {}
    for label, run in runs.items():
        channels = {}
        for channel in CHANNELS:
            times, values = _series(run.buffers.get(CV_SOURCE, channel))
            channels[channel] = _round(_resample(times, values, timeline))
        stage_times, stage_values = _series(run.buffers.get(M1_SOURCE, "stage_relative_x"))
        relative = _resample(stage_times, stage_values, timeline)
        channels["STAGE"] = _round([
            None if b is None or r is None else b + r
            for b, r in zip(channels["BASE"], relative)
        ])
        frames[label] = channels

    near_zero = config.acceptance.near_zero_baseline_mm

    def pair(channel, key):
        off = _metric(runs["off"], channel, key)
        on = _metric(runs["on"], channel, key)
        value, reason = reduction_percent(off, on, near_zero=near_zero)
        return {"off": off, "on": on, "reduction_pct": value, "reason": reason}

    def transmissibility(run):
        roof = _metric(run, "FLOOR_3", "rms")
        base = _metric(run, "BASE", "rms")
        if roof is None or base is None or base <= near_zero:
            return None
        return roof / base

    t_off = transmissibility(runs["off"])
    t_on = transmissibility(runs["on"])
    t_change, t_reason = reduction_percent(t_off, t_on, near_zero=0.0)
    base_off = _metric(runs["off"], "BASE", "rms")
    base_on = _metric(runs["on"], "BASE", "rms")
    identical = (base_off is not None and base_on is not None
                 and abs(base_off - base_on) <= 1e-9 * max(1.0, abs(base_off)))

    floors = []
    for channel in FLOORS:
        entry = pair(channel, "rms")
        entry["channel"] = channel
        entry["peak_off"] = _metric(runs["off"], channel, "peak_abs")
        entry["peak_on"] = _metric(runs["on"], channel, "peak_abs")
        floors.append(entry)

    info = model_info(config)
    window_ms = info["window_ms"]
    gain = info["control_gain"]
    predicted = info["predicted_reduction_pct"]
    prediction_note = info["prediction_note"]

    return {
        "duration_ms": duration_ms,
        "window_ms": window_ms,
        "floors": floors,
        "model": {"control_gain": gain, "control_latency_ms": config.mock_control_latency_ms,
                  "predicted_reduction_pct": predicted, "prediction_note": prediction_note},
        "waveform": waveform.label,
        "faults": faults.summary(),
        "t_ms": _round(timeline, 1),
        "off": frames["off"],
        "on": frames["on"],
        "summary": {
            "roof_peak": pair("FLOOR_3", "peak_abs"),
            "roof_rms": pair("FLOOR_3", "rms"),
            "base_rms": {"off": base_off, "on": base_on, "identical": identical},
            "transmissibility": {"off": t_off, "on": t_on,
                                 "reduction_pct": t_change, "reason": t_reason},
            "roof_coverage": {"off": _metric(runs["off"], "FLOOR_3", "coverage"),
                              "on": _metric(runs["on"], "FLOOR_3", "coverage")},
        },
        "origin": "synthetic",
        "caveat": CAVEAT,
    }
