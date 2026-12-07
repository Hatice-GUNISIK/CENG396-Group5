"""Independent test scenarios for Digital Twin and Analytics.

Each scenario drives the SIMULATED source through the real ingestion path -
validation, normalization, clock mapping, bounded buffers, deduplication,
health and metrics - with no camera, no IMU and no actuator attached. Digital Twin and Analytics
can therefore be demonstrated and judged on its own, which is what the course
asks of each module.

A scenario states what it expects BEFORE it runs. Where the waveform has a
closed-form peak or RMS, the expectation is that exact number, so a passing
check means Digital Twin and Analytics' arithmetic agrees with mathematics, not with itself.
Where a fault is injected, the expectation is the handling behaviour the design
promises: a gap rather than a zero, an excluded sample rather than a silent one,
a visible counter rather than a quiet drop.

No scenario here is evidence about the physical system. They test software.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from . import waveforms
from .buffers import BufferStore
from .clockmap import ClockMap, ClockRegistry
from .config import AcceptanceConfig
from .faults import NONE as NO_FAULTS, FaultPlan
from .health import StreamHealth
from .metrics import compute_metrics
from .pipeline import ingest_record

ALL_SOURCES = ("cv_sim", "imu_sim", "m1_sim")


# ---------------------------------------------------------------- results
@dataclass
class RunResult:
    scenario_id: str
    buffers: BufferStore
    health: dict
    events: list
    rejections: list
    metrics: dict
    last_t_ms: float
    sample_count: int
    # Camera + IMU fusion output, kept apart from the measurements so the
    # measured metrics above never include a derived channel.
    fusion: Optional[BufferStore] = None
    fusion_status: Optional[dict] = None

    def metric(self, channel: str) -> Optional[dict]:
        return self.metrics.get(channel)

    def events_of(self, kind: str) -> list:
        return [e for e in self.events if e.get("kind") == kind]


@dataclass
class CheckResult:
    name: str
    expected: str
    actual: str
    passed: bool
    detail: str = ""


Check = Callable[[RunResult], CheckResult]


# ---------------------------------------------------------------- helpers
def _fmt(value, digits=4) -> str:
    if value is None:
        return "unavailable"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def expect_peak(channel: str, value: float, tol: float = 1e-6) -> Check:
    def check(result: RunResult) -> CheckResult:
        entry = result.metric(channel)
        actual = None if entry is None else entry["peak_abs"]
        ok = actual is not None and abs(actual - value) <= tol
        return CheckResult(f"{channel} peak |x|", f"{_fmt(value)} mm (±{tol:g})",
                           f"{_fmt(actual)} mm", ok)
    return check


def expect_rms(channel: str, value: float, tol: float = 1e-4, unit: str = "mm") -> Check:
    def check(result: RunResult) -> CheckResult:
        entry = result.metric(channel)
        actual = None if entry is None else (entry["rms"] if entry["rms_available"] else None)
        ok = actual is not None and abs(actual - value) <= tol
        return CheckResult(f"{channel} time-weighted RMS", f"{_fmt(value)} {unit} (±{tol:g})",
                           f"{_fmt(actual)} {unit}", ok)
    return check


def expect_rms_unavailable(channel: str, because: str = "") -> Check:
    def check(result: RunResult) -> CheckResult:
        entry = result.metric(channel)
        available = bool(entry and entry["rms_available"])
        reason = (entry or {}).get("unavailable_reason") or ""
        return CheckResult(f"{channel} RMS withheld", "unavailable" + (f" ({because})" if because else ""),
                           "available" if available else f"unavailable ({reason})",
                           not available, reason)
    return check


def expect_coverage(channel: str, value: float, tol: float = 0.02) -> Check:
    def check(result: RunResult) -> CheckResult:
        entry = result.metric(channel)
        actual = None if entry is None else entry["coverage"]
        ok = actual is not None and abs(actual - value) <= tol
        return CheckResult(f"{channel} coverage", f"{value * 100:.1f}% (±{tol * 100:.0f}pp)",
                           "unavailable" if actual is None else f"{actual * 100:.1f}%", ok)
    return check


def expect_counts(channel: str, valid: Optional[int] = None,
                  invalid: Optional[int] = None) -> Check:
    def check(result: RunResult) -> CheckResult:
        entry = result.metric(channel) or {}
        parts_expected, parts_actual, ok = [], [], True
        if valid is not None:
            parts_expected.append(f"{valid} valid")
            parts_actual.append(f"{entry.get('valid_count')} valid")
            ok = ok and entry.get("valid_count") == valid
        if invalid is not None:
            parts_expected.append(f"{invalid} invalid")
            parts_actual.append(f"{entry.get('invalid_count')} invalid")
            ok = ok and entry.get("invalid_count") == invalid
        return CheckResult(f"{channel} sample counts", ", ".join(parts_expected),
                           ", ".join(parts_actual), ok)
    return check


def expect_no_zero_substitution(channel: str) -> Check:
    """Every invalid sample must be null. A lost marker reported as 0.0 mm
    would be indistinguishable from a target sitting exactly at zero."""
    def check(result: RunResult) -> CheckResult:
        buffer = next((b for (_, c), b in result.buffers.channels.items() if c == channel), None)
        offenders = 0 if buffer is None else sum(
            1 for p in buffer.points if not p["valid"] and p["value"] is not None)
        return CheckResult(f"{channel} invalid samples are null",
                           "0 invalid samples carry a number",
                           f"{offenders} carry a number", offenders == 0)
    return check


def expect_event_count(kind: str, count: int) -> Check:
    def check(result: RunResult) -> CheckResult:
        actual = len(result.events_of(kind))
        return CheckResult(f"{kind} events", str(count), str(actual), actual == count)
    return check


def expect_event_at_least(kind: str, count: int) -> Check:
    def check(result: RunResult) -> CheckResult:
        actual = len(result.events_of(kind))
        return CheckResult(f"{kind} events", f"at least {count}", str(actual), actual >= count)
    return check


def expect_duplicates(count: int) -> Check:
    def check(result: RunResult) -> CheckResult:
        actual = result.buffers.duplicates
        return CheckResult("duplicate records counted once", str(count), str(actual),
                           actual == count)
    return check


def expect_late_samples(at_least: int) -> Check:
    def check(result: RunResult) -> CheckResult:
        actual = result.buffers.late_samples
        return CheckResult("late records refused by the live view", f"at least {at_least}",
                           str(actual), actual >= at_least)
    return check


def expect_health(source: str, state: str) -> Check:
    def check(result: RunResult) -> CheckResult:
        health = result.health.get(source)
        actual = None if health is None else health.refresh(result.last_t_ms)
        return CheckResult(f"{source} stream state", state, str(actual), actual == state)
    return check


def expect_synchronized(source: str, synchronized: bool) -> Check:
    def check(result: RunResult) -> CheckResult:
        health = result.health.get(source)
        actual = None if health is None else health.synchronized
        return CheckResult(f"{source} clock mapping",
                           "mapped" if synchronized else "unmapped",
                           "unknown" if actual is None else ("mapped" if actual else "unmapped"),
                           actual == synchronized)
    return check


def expect_channel_absent_from_analysis(channel: str) -> Check:
    def check(result: RunResult) -> CheckResult:
        entry = result.metric(channel)
        present = entry is not None and entry.get("valid_count", 0) > 0
        return CheckResult(f"{channel} excluded from synchronized analysis",
                           "no synchronized samples",
                           f"{0 if entry is None else entry.get('valid_count', 0)} samples",
                           not present)
    return check


def custom(name: str, expected: str, fn: Callable[[RunResult], tuple]) -> Check:
    def check(result: RunResult) -> CheckResult:
        ok, actual = fn(result)
        return CheckResult(name, expected, str(actual), bool(ok))
    return check


# ---------------------------------------------------------------- scenario
@dataclass
class Scenario:
    id: str
    title: str
    verification_ids: tuple
    waveform: waveforms.Waveform
    faults: FaultPlan = NO_FAULTS
    control_on: bool = True
    duration_ms: float = 20000.0
    unmapped_sources: tuple = ()
    checks: tuple = ()
    analysis_channel: str = "BASE"
    note: str = ""
    control_gain: float = 0.85
    control_latency_ms: float = 40.0

    def clock_registry(self) -> ClockRegistry:
        mapped = tuple(s for s in ALL_SOURCES if s not in self.unmapped_sources)
        registry = ClockRegistry()
        if mapped:
            registry.register(ClockMap(
                map_id="scenario_identity", sources=mapped, scale=1.0, offset_ms=0.0,
                method="generator-controlled common synthetic time", uncertainty_ms=0.0))
        return registry

    def analysis_window_ms(self) -> tuple:
        """Whole cycles where the waveform has them, so a closed-form RMS
        applies exactly rather than approximately."""
        return self.waveform.whole_cycles_window_ms(self.duration_ms)

    def condition_summary(self) -> str:
        """Everything that is deliberately wrong in this run, faults and
        missing clock maps alike."""
        parts = []
        summary = self.faults.summary()
        if summary != "no injected faults":
            parts.append(summary)
        if self.unmapped_sources:
            parts.append("no clock map for " + ", ".join(self.unmapped_sources))
        return "; ".join(parts) or "no injected faults"

    def describe(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "conditions": self.condition_summary(),
            "verification_ids": list(self.verification_ids),
            "waveform": self.waveform.label,
            "waveform_description": self.waveform.description,
            "faults": self.faults.summary(),
            "control_mode": "ON" if self.control_on else "OFF",
            "duration_s": self.duration_ms / 1000.0,
            "note": self.note,
        }


def run_scenario(scenario: Scenario, acceptance: Optional[AcceptanceConfig] = None) -> RunResult:
    """Drive the scenario through the real ingestion path, headless.

    Receipt time is the generated time, not the wall clock, so staleness and
    disconnection are deterministic and a report is reproducible.
    """
    from .adapters import SyntheticAdapter          # imported here to avoid a cycle

    acceptance = acceptance or AcceptanceConfig()
    clocks = scenario.clock_registry()
    adapter = SyntheticAdapter(
        clocks, trial_id=scenario.id, control_on=scenario.control_on,
        control_gain=scenario.control_gain,
        control_latency_ms=scenario.control_latency_ms,
        duration_ms=scenario.duration_ms, paced=False,
        waveform=scenario.waveform, faults=scenario.faults,
    )

    buffers = BufferStore(capacity=200000)
    health: dict = {}
    events: list = []
    rejections: list = []
    sample_count = 0
    last_t_ms = 0.0

    def health_for(source: str) -> StreamHealth:
        entry = health.get(source)
        if entry is None:
            entry = StreamHealth(source=source, stale_after_ms=acceptance.stale_after_ms)
            health[source] = entry
        return entry

    from .fusion import FusionEngine
    fusion = FusionEngine()
    fused = BufferStore(capacity=200000)

    def on_sample(sample):
        for derived in fusion.feed(sample):
            fused.accept(derived)

    for raw_record in adapter.records():
        receipt_ms = raw_record.source_t_ms
        last_t_ms = max(last_t_ms, receipt_ms)
        sample_count += ingest_record(
            raw_record, buffers=buffers, health_for=health_for, events=events,
            rejections=rejections, receipt_ms=receipt_ms, on_sample=on_sample,
        )

    window = scenario.analysis_window_ms()
    metrics = {}
    for (_, channel), buffer in buffers.channels.items():
        result = compute_metrics(
            list(buffer.points), channel=channel, unit=buffer.unit,
            max_analysis_gap_ms=acceptance.max_analysis_gap_ms,
            min_coverage=acceptance.min_coverage, interval_ms=window,
        )
        payload = result.to_dict()
        payload["source"] = buffer.source
        metrics[channel] = payload

    return RunResult(scenario_id=scenario.id, buffers=buffers, health=health,
                     events=events, rejections=rejections, metrics=metrics,
                     last_t_ms=last_t_ms, sample_count=sample_count,
                     fusion=fused, fusion_status=fusion.describe())


# ---------------------------------------------------------------- catalog
# Discretisation note: the CV source runs at ~33 Hz, so the trapezoidal RMS of a
# smooth waveform carries a small, repeatable bias against the continuous
# closed-form value. Tolerances below are set just above that bias (measured
# at 0.003-0.004 mm for the periodic waveforms), not loosened to make a test
# pass. Coverage is 0.999 rather than 1.000 because the last CV frame lands
# 20 ms before the analysis window closes.

_SINE = waveforms.get("sine")
_SQUARE = waveforms.get("square")
_TRIANGLE = waveforms.get("triangle")
_MULTITONE = waveforms.get("multitone")

CATALOG = (
    Scenario(
        id="S01", title="No base motion",
        verification_ids=("V09", "V12"),
        waveform=waveforms.get("zero"),
        note="A valid 0.0 mm is a measurement. It must produce real metrics, "
             "not be mistaken for missing data.",
        checks=(
            expect_peak("BASE", 0.0, tol=1e-9),
            expect_rms("BASE", 0.0, tol=1e-9),
            expect_counts("BASE", invalid=0),
            expect_coverage("BASE", 0.999, tol=0.005),
        ),
    ),
    Scenario(
        id="S02", title="Static offset",
        verification_ids=("V09",),
        waveform=waveforms.get("constant"),
        note="Peak and RMS of a constant signal must both equal that constant.",
        checks=(
            expect_peak("BASE", 5.0, tol=1e-9),
            expect_rms("BASE", 5.0, tol=1e-9),
        ),
    ),
    Scenario(
        id="S03", title="Sine, 10 mm at 1 Hz",
        verification_ids=("V09",),
        waveform=_SINE,
        note="The reference case. Closed form: peak = A, RMS = A/sqrt(2).",
        checks=(
            expect_peak("BASE", 10.0, tol=1e-6),
            expect_rms("BASE", 10.0 / math.sqrt(2.0), tol=0.01),
            expect_coverage("BASE", 0.999, tol=0.005),
            expect_counts("BASE", invalid=0),
        ),
    ),
    Scenario(
        id="S04", title="Square, 8 mm at 0.5 Hz",
        verification_ids=("V09", "V08"),
        waveform=_SQUARE,
        note="Closed form: RMS = A, since |x| is constant. The reversals also "
             "drive the generated roof acceleration past the IMU full scale, so "
             "saturated samples must be excluded rather than clipped.",
        checks=(
            expect_peak("BASE", 8.0, tol=1e-9),
            expect_rms("BASE", 8.0, tol=1e-6),
            custom("roof_accel_x saturated samples excluded", "more than zero",
                   lambda r: ((r.metric("roof_accel_x") or {}).get("invalid_count", 0) > 0,
                              f"{(r.metric('roof_accel_x') or {}).get('invalid_count')} excluded")),
            expect_no_zero_substitution("roof_accel_x"),
        ),
    ),
    Scenario(
        id="S05", title="Triangle, 9 mm at 0.8 Hz",
        verification_ids=("V09",),
        waveform=_TRIANGLE,
        note="Closed form: RMS = A/sqrt(3).",
        checks=(
            expect_peak("BASE", 9.0, tol=1e-6),
            expect_rms("BASE", 9.0 / math.sqrt(3.0), tol=0.01),
        ),
    ),
    Scenario(
        id="S06", title="Two frequencies at once",
        verification_ids=("V09",),
        waveform=_MULTITONE,
        note="Closed form for distinct frequencies over whole periods: "
             "RMS = sqrt(sum(Ai^2)/2).",
        checks=(
            expect_rms("BASE", math.sqrt((6.0 ** 2 + 4.0 ** 2) / 2.0), tol=0.01),
            expect_peak("BASE", 10.0, tol=0.2),
        ),
    ),
    Scenario(
        id="S07", title="Frequency sweep 0.2 - 2.5 Hz",
        verification_ids=("V10", "V19"),
        waveform=waveforms.get("chirp"),
        note="Irregular content across a band. No closed-form RMS, so the check "
             "is that the peak is right, the window stays covered and nothing "
             "is dropped while the frequency rises.",
        checks=(
            expect_peak("BASE", 10.0, tol=0.05),
            expect_coverage("BASE", 0.999, tol=0.005),
            expect_counts("BASE", invalid=0),
            custom("buffer drops", "0 display items dropped",
                   lambda r: (r.buffers.dropped_total() == 0, r.buffers.dropped_total())),
        ),
    ),
    Scenario(
        id="S08", title="Step to 10 mm at 5 s",
        verification_ids=("V09",),
        waveform=waveforms.get("step"),
        note="Closed form over the 20 s window: RMS = sqrt(100 * 15 / 20).",
        checks=(
            expect_peak("BASE", 10.0, tol=1e-9),
            expect_rms("BASE", math.sqrt(100.0 * 15.0 / 20.0), tol=0.01),
        ),
    ),
    Scenario(
        id="S09", title="Short pulse, 12 mm for 0.2 s",
        verification_ids=("V09", "V12"),
        waveform=waveforms.get("impulse"),
        note="A large peak with a small RMS. Closed form RMS = sqrt(144*0.2/20); "
             "the tolerance covers sampling a 0.2 s pulse at ~33 Hz.",
        checks=(
            expect_peak("BASE", 12.0, tol=1e-9),
            expect_rms("BASE", math.sqrt(144.0 * 0.2 / 20.0), tol=0.05),
        ),
    ),
    Scenario(
        id="S10", title="Deterministic pseudo-random motion",
        verification_ids=("V20",),
        waveform=waveforms.get("noise"),
        note="No closed form. The property under test is reproducibility: the "
             "same scenario must produce the same numbers on every run.",
        checks=(
            custom("metrics are available", "peak and RMS computed",
                   lambda r: (r.metric("BASE") and r.metric("BASE")["rms_available"],
                              "computed" if r.metric("BASE") else "missing")),
            expect_counts("BASE", invalid=0),
        ),
    ),
    Scenario(
        id="S11", title="Roof marker lost for 0.6 s",
        verification_ids=("V02", "V08"),
        waveform=_SINE,
        faults=FaultPlan(marker_loss=(("FLOOR_3", 6000.0, 6600.0),),
                         notes="single target lost mid-run"),
        note="20 CV frames at ~33 Hz fall inside the 0.6 s loss. They must become "
             "gaps, not zeros, with one loss event and one recovery event, while "
             "the other targets keep reporting.",
        checks=(
            expect_counts("FLOOR_3", invalid=20),
            expect_no_zero_substitution("FLOOR_3"),
            expect_event_count("marker_lost", 1),
            expect_event_count("marker_recovered", 1),
            expect_counts("BASE", invalid=0),
            expect_coverage("FLOOR_3", 0.9675, tol=0.01),
        ),
    ),
    Scenario(
        id="S12", title="Roof marker lost for 10 s",
        verification_ids=("V11", "V12"),
        waveform=_SINE,
        faults=FaultPlan(marker_loss=(("FLOOR_3", 2000.0, 12000.0),),
                         notes="loss long enough to fail the coverage gate"),
        note="Half the window is unusable. The RMS must be withheld rather than "
             "reported from the surviving half as if it described the trial.",
        checks=(
            expect_rms_unavailable("FLOOR_3", because="coverage below the acceptance threshold"),
            expect_rms("BASE", 10.0 / math.sqrt(2.0), tol=0.01),
            expect_no_zero_substitution("FLOOR_3"),
        ),
    ),
    Scenario(
        id="S13", title="CV reference lost for 2 s",
        verification_ids=("V03",),
        waveform=_SINE,
        faults=FaultPlan(reference_loss=(8000.0, 10000.0),
                         notes="fixed reference out of view"),
        note="A lost reference invalidates every CV displacement, not only the "
             "target that happens to be occluded.",
        checks=(
            custom("every CV channel loses samples", "BASE, FLOOR_1-3 all have invalid samples",
                   lambda r: (all((r.metric(c) or {}).get("invalid_count", 0) > 0
                                  for c in ("BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3")),
                              {c: (r.metric(c) or {}).get("invalid_count")
                               for c in ("BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3")})),
            expect_event_at_least("source_state", 1),
            expect_no_zero_substitution("BASE"),
            custom("stage channel keeps reporting", "M1 unaffected",
                   lambda r: ((r.metric("stage_relative_x") or {}).get("invalid_count") == 0,
                              f"{(r.metric('stage_relative_x') or {}).get('invalid_count')} invalid")),
        ),
    ),
    Scenario(
        id="S14", title="IMU goes silent for the last 5 s",
        verification_ids=("V04", "V08"),
        waveform=_SINE,
        faults=FaultPlan(source_dropout=(("imu_sim", 15000.0, 21000.0),),
                         notes="acceleration feed disconnected"),
        note="One source failing must not take the others with it. The IMU goes "
             "stale while the camera and controller feeds stay live.",
        checks=(
            expect_health("imu_sim", "stale"),
            expect_health("cv_sim", "live"),
            expect_health("m1_sim", "live"),
            expect_rms("BASE", 10.0 / math.sqrt(2.0), tol=0.01),
        ),
    ),
    Scenario(
        id="S15", title="IMU saturates beyond 0.03 m/s2",
        verification_ids=("V08",),
        waveform=_SINE,
        # The generated roof acceleration peaks near 0.05 m/s2, so the limit
        # must sit below that to trip. An earlier 1 m/s2 limit only ever
        # tripped on a start-up artefact in the generator, now removed.
        faults=FaultPlan(imu_saturation_limit=0.03,
                         notes="deliberately low full scale"),
        note="Saturated samples carry no number and are excluded from the "
             "acceleration metrics; the displacement metrics are untouched.",
        checks=(
            custom("saturated samples excluded", "more than zero",
                   lambda r: ((r.metric("roof_accel_x") or {}).get("invalid_count", 0) > 0,
                              f"{(r.metric('roof_accel_x') or {}).get('invalid_count')} excluded")),
            expect_no_zero_substitution("roof_accel_x"),
            expect_rms("BASE", 10.0 / math.sqrt(2.0), tol=0.01),
        ),
    ),
    Scenario(
        id="S16", title="Every 10th camera frame delivered twice",
        verification_ids=("V06",),
        waveform=_SINE,
        faults=FaultPlan(duplicate_every=10, notes="repeated frame id"),
        note="A repeated (source, trial, sequence, channel) must be counted once. "
             "Double counting would inflate every metric.",
        checks=(
            expect_duplicates(268),
            expect_counts("BASE", valid=667, invalid=0),
            expect_rms("BASE", 10.0 / math.sqrt(2.0), tol=0.01),
        ),
    ),
    Scenario(
        id="S17", title="Camera frames arriving out of order",
        verification_ids=("V06",),
        waveform=_SINE,
        faults=FaultPlan(reorder_every=17, notes="late frame after its successor"),
        note="A late record must not rewind the live view. It is refused by the "
             "display buffer and counted, not quietly inserted into the past.",
        checks=(
            expect_late_samples(100),
            custom("series stays ordered in time", "no sample earlier than its predecessor",
                   lambda r: _monotonic(r, "BASE")),
        ),
    ),
    Scenario(
        id="S18", title="IMU with no approved clock mapping",
        verification_ids=("V05",),
        waveform=_SINE,
        unmapped_sources=("imu_sim",),
        note="Without an approved clock map the stream is usable on its own "
             "labelled timeline but must never be presented as synchronized "
             "with the camera.",
        checks=(
            expect_synchronized("imu_sim", False),
            expect_synchronized("cv_sim", True),
            custom("no trial time invented for the unmapped stream",
                   "every roof_accel_x sample has trial_t_ms = null",
                   lambda r: _no_trial_time(r, "imu_sim", "roof_accel_x")),
        ),
    ),
)

CATALOG_BY_ID = {s.id: s for s in CATALOG}


# ----------------------------------------------------------------- fusion
_SENSOR_BIAS = (("BASE", 0.012), ("STAGE", -0.008), ("FLOOR_2", 0.015), ("FLOOR_3", 0.02))
_FUSION_SETTLE_MS = 5000.0


def _fusion_vs_camera(result: RunResult, prefix: str, layer: str, after_ms=_FUSION_SETTLE_MS):
    camera = next((b for (_, c), b in result.buffers.channels.items() if c == layer), None)
    derived = result.fusion.channels.get(("fusion", prefix + layer)) if result.fusion else None
    if camera is None or derived is None:
        return None
    cam = {p["t_ms"]: p["value"] for p in camera.points if p["valid"] and p["t_ms"] >= after_ms}
    diffs = [p["value"] - cam[p["t_ms"]] for p in derived.points
             if p["valid"] and p["t_ms"] in cam]
    return math.sqrt(sum(d * d for d in diffs) / len(diffs)) if diffs else None


def _expect_fused_close(limit_mm: float):
    def fn(r):
        worst = max((_fusion_vs_camera(r, "fused_", L) or float("inf"))
                    for L in ("BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3"))
        return worst <= limit_mm, f"worst layer {_fmt(worst, 3)} mm"
    return fn


def _expect_imu_only_drifts(at_least_mm: float):
    def fn(r):
        best = min((_fusion_vs_camera(r, "imu_int_", L) or 0.0)
                   for L in ("BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3"))
        return best >= at_least_mm, f"smallest layer {_fmt(best, 1)} mm"
    return fn


def _expect_bias_learnt(tol: float):
    layer_of = {"BASE": "BASE", "STAGE": "FLOOR_1", "FLOOR_2": "FLOOR_2", "FLOOR_3": "FLOOR_3"}
    def fn(r):
        layers = (r.fusion_status or {}).get("layers", {})
        errors = [abs((layers.get(layer_of[s], {}).get("bias_estimate_m_s2") or 0.0) - b)
                  for s, b in _SENSOR_BIAS]
        return max(errors) <= tol, f"largest error {_fmt(max(errors), 4)} m/s2"
    return fn


def _expect_gap_bridged(start_ms: float, end_ms: float):
    def fn(r):
        fused = r.fusion.channels.get(("fusion", "fused_FLOOR_3"))
        inside = [p for p in fused.points if start_ms <= p["t_ms"] < end_ms]
        bridged = inside and all(p["valid"] for p in inside)
        return bool(bridged), f"{sum(p['valid'] for p in inside)} of {len(inside)} fused samples valid"
    return fn


FUSION_SCENARIO = Scenario(
    id="S20", title="Camera + IMU fusion with realistic sensor errors",
    verification_ids=("V21",),
    waveform=_SINE,
    faults=FaultPlan(imu_bias_m_s2=_SENSOR_BIAS, imu_noise_m_s2=0.01, cv_noise_mm=0.05,
                     marker_loss=(("FLOOR_3", 12000.0, 12600.0),),
                     notes="biased, noisy IMU; noisy camera; 0.6 s roof marker loss"),
    duration_ms=20000.0,
    note="Acceleration integrated twice on its own drifts with any sensor offset; "
         "the camera alone is slow and blind while a marker is lost. Fused, the "
         "camera corrects the drift and the IMU fills the gaps and learns its offset.",
    checks=(
        custom("fused position matches the camera", "≤ 0.15 mm RMS on every layer",
               _expect_fused_close(0.15)),
        custom("IMU alone, integrated twice, drifts", "≥ 10 mm RMS from the camera",
               _expect_imu_only_drifts(10.0)),
        custom("IMU offset learnt per sensor", "within 0.004 m/s2 of the injected bias",
               _expect_bias_learnt(0.004)),
        custom("roof marker loss bridged by the IMU", "every fused sample in the 0.6 s gap valid",
               _expect_gap_bridged(12000.0, 12600.0)),
    ),
)
CATALOG = CATALOG + (FUSION_SCENARIO,)
CATALOG_BY_ID[FUSION_SCENARIO.id] = FUSION_SCENARIO


def _monotonic(result: RunResult, channel: str) -> tuple:
    buffer = next((b for (_, c), b in result.buffers.channels.items() if c == channel), None)
    if buffer is None:
        return False, "channel missing"
    times = [p["t_ms"] for p in buffer.points]
    breaks = sum(1 for a, b in zip(times, times[1:]) if b < a)
    return breaks == 0, f"{breaks} backward steps"


def _no_trial_time(result: RunResult, source: str, channel: str) -> tuple:
    buffer = result.buffers.get(source, channel)
    if buffer is None:
        return False, "channel missing"
    offenders = sum(1 for p in buffer.points if p["synchronized"])
    return offenders == 0, f"{offenders} samples claim synchronization"


# ------------------------------------------------- OFF / ON comparison pair
OFF_ON_WAVEFORM = _SINE
OFF_ON_DURATION_MS = 20000.0


def off_on_pair():
    """Two runs of the same waveform, control OFF and ON.

    This is the only place the suite produces a reduction percentage, and it is
    a software check: the same invented disturbance drives both runs, so the
    comparison tests the arithmetic and the warnings, not the hardware.
    """
    common = dict(verification_ids=("V13", "V14", "V15"), waveform=OFF_ON_WAVEFORM,
                  duration_ms=OFF_ON_DURATION_MS)
    off = Scenario(id="S19-OFF", title="Control OFF reference run",
                   control_on=False, **common)
    on = Scenario(id="S19-ON", title="Control ON run, identical disturbance",
                  control_on=True, **common)
    return off, on
