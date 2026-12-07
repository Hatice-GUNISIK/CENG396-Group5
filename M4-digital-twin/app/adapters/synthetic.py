"""Deterministic SIMULATED source (development and independent testing only).

Every value here is invented. This is a waveform generator, not a structural
model, not a finite element simulation and not an earthquake predictor. The
floor response is an illustrative lag of the stage motion, chosen so that the
pipeline has something non-trivial to carry; it predicts nothing about the real
three-story model.

Records are shaped like the producers' proposed formats and pass through
exactly the same normalization path a live adapter will use, so nothing in the
dashboard is fed by a special-case mock route.

The base channel carries the chosen waveform exactly, so its peak and RMS have
known closed-form values (see app/waveforms.py). That is what makes Digital Twin and Analytics
independently testable without any hardware.
"""

from __future__ import annotations

import math
import random
import time
from typing import Iterator, Optional

from .. import waveforms
from ..pacing import PlaybackClock
from ..faults import NONE as NO_FAULTS, FaultPlan
from ..model import Event, RecordRejected, Sample
from ..waveforms import Waveform
from .base import RawRecord, SourceAdapter
from .cv import CV_REFERENCE_FRAME, CvRecordAdapter

CV_SOURCE = "cv_sim"
IMU_SOURCE = "imu_sim"
M1_SOURCE = "m1_sim"

STAGE_REFERENCE_FRAME = "base_relative"
IMU_REFERENCE_FRAME = "configured_sensor_x"

# Mock simulation: one IMU on every layer, all on one board, so one clock and
# one timestamp per reading - the record shape proposed to Module 2 in
# EXPECTATIONS.md, section 3. The real installation may use fewer sensors;
# live mode takes whatever Module 2 actually reports.
# (sensor id in the record, channel name in Digital Twin and Analytics)
# Floor 1 is fixed to the stage in the model, so the STAGE sensor measures the
# "stage / floor 1" layer and the fourth sensor goes on floor 2.
IMU_SENSORS = (
    ("BASE", "base_accel_x"),
    ("STAGE", "stage_accel_x"),
    ("FLOOR_2", "floor2_accel_x"),
    ("FLOOR_3", "roof_accel_x"),
)

MARKER_IDS = {"BASE": 10, "FLOOR_1": 21, "FLOOR_2": 22, "FLOOR_3": 23}
FLOOR_CHANNELS = ("FLOOR_1", "FLOOR_2", "FLOOR_3")

# The mock controller cancels this fraction of the base motion, this many
# milliseconds late. Any OFF/ON improvement measured on simulated data comes from
# these two numbers. Both are illustrative and adjustable, not measured values.
DEFAULT_CONTROL_GAIN = 0.85
DEFAULT_CONTROL_LATENCY_MS = 40.0

# Illustrative sway: gain against the stage motion, and how far each floor lags
# behind it. Invented display behaviour, not an identified structural model.
# Floor 1 is rigidly fixed to the stage, so it has no sway of its own: it is
# the stage ("stage / floor 1" layer).
FLOOR_SWAY_GAIN = {"FLOOR_1": 0.0, "FLOOR_2": 0.45, "FLOOR_3": 0.70}
FLOOR_SWAY_LAG_S = {"FLOOR_1": 0.08, "FLOOR_2": 0.14, "FLOOR_3": 0.20}


class SyntheticAdapter(SourceAdapter):
    origin = "synthetic"
    label = "SIMULATED"

    def __init__(self, clocks, trial_id="sim", base_amplitude_mm=10.0,
                 frequency_hz=0.7, control_on=True, control_gain=DEFAULT_CONTROL_GAIN,
                 control_latency_ms=DEFAULT_CONTROL_LATENCY_MS,
                 stage_stroke_mm=12.0, tick_hz=100.0,
                 cv_every=3, m1_every=2, duration_ms=None,
                 loss_window_ms=(6000.0, 6600.0), paced=True,
                 imu_full_scale_m_s2=156.0,
                 waveform: Optional[Waveform] = None,
                 faults: Optional[FaultPlan] = None,
                 playback: Optional[PlaybackClock] = None):
        self.clocks = clocks
        # Pacing runs on a pausable clock; without one the run cannot be paused.
        self.playback = playback
        self.source_id = CV_SOURCE
        self.trial_id = trial_id
        self.control_on = bool(control_on)
        self.control_gain = float(control_gain)
        self.control_latency_ms = float(control_latency_ms)
        self.stage_stroke_mm = float(stage_stroke_mm)
        self.tick_hz = float(tick_hz)
        self.cv_every = int(cv_every)
        self.m1_every = int(m1_every)
        self.duration_ms = duration_ms
        self.paced = paced
        # A real IMU has a finite range; +/-16 g is a common full scale. Beyond
        # it a sample is reported saturated rather than silently clipped.
        self.imu_full_scale_m_s2 = float(imu_full_scale_m_s2)

        if waveform is None:
            waveform = waveforms.get("sine", amplitude_mm=float(base_amplitude_mm),
                                     frequency_hz=float(frequency_hz))
        self.waveform = waveform
        self.base_amplitude_mm = waveform.amplitude_mm
        self.frequency_hz = waveform.frequency_hz

        if faults is None:
            faults = (FaultPlan(marker_loss=(("FLOOR_3", float(loss_window_ms[0]),
                                              float(loss_window_ms[1])),),
                                notes="default FLOOR_3 tracking loss")
                      if loss_window_ms else NO_FAULTS)
        self.faults = faults
        self._noise = random.Random(396)   # repeatable sensor noise
        self.loss_window_ms = loss_window_ms

        self._cv = CvRecordAdapter(clocks, source_override=CV_SOURCE, origin="synthetic")
        self._stop = False
        self._imu_saturated = {sensor: False for sensor, _ in IMU_SENSORS}
        self._stage_saturated = False

    # -- live changes, applied between ticks ---------------------------------
    def set_faults(self, faults: FaultPlan) -> None:
        """Swap the fault plan without restarting. The waveform, the clock and
        the buffers carry on, so a chart shows before, during and after."""
        self.faults = faults

    def set_clocks(self, clocks) -> None:
        self.clocks = clocks
        self._cv.clocks = clocks

    # -- the invented signal chain ---------------------------------------
    def base_mm(self, t_s: float) -> float:
        """Lower base against the fixed table: the chosen waveform, exactly."""
        return self.waveform.value_mm(t_s)

    def stage_relative_mm(self, t_s: float, control_on=None) -> float:
        """Upper stage against the moving base, bounded by the stroke limit."""
        if not (self.control_on if control_on is None else control_on):
            return 0.0
        # A real loop reacts late: sensing, computing and moving all take time.
        # The delay is what makes the cancellation imperfect and frequency
        # dependent - good at slow shaking, worse as the shaking speeds up.
        late = t_s - self.control_latency_ms / 1000.0
        commanded = -self.control_gain * self.base_mm(late)
        return max(-self.stage_stroke_mm, min(self.stage_stroke_mm, commanded))

    def stage_absolute_mm(self, t_s: float, control_on=None) -> float:
        """xs = xb + xr, against the fixed table."""
        return self.base_mm(t_s) + self.stage_relative_mm(t_s, control_on)

    def floor_mm(self, index: int, t_s: float, control_on=None) -> float:
        """Floor i against the fixed table: the stage position plus an
        illustrative lagged sway. With no base motion there is no sway, and
        with control ON the stage moves less, so the floors do too."""
        channel = f"FLOOR_{index}"
        gain = FLOOR_SWAY_GAIN[channel]
        lag = FLOOR_SWAY_LAG_S[channel]
        stage_now = self.stage_absolute_mm(t_s, control_on)
        # Evaluated before t = 0 too: the waveform is defined there, and
        # clamping at zero put a false kink - and a fake acceleration spike -
        # into the first fraction of a second of every run.
        stage_before = self.stage_absolute_mm(t_s - lag, control_on)
        return stage_now + gain * (stage_now - stage_before)

    def _position_mm(self, sensor: str, t_s: float) -> float:
        if sensor == "BASE":
            return self.base_mm(t_s)
        if sensor == "STAGE":
            return self.stage_absolute_mm(t_s)
        return self.floor_mm(int(sensor.split("_")[1]), t_s)

    def accel_m_s2(self, sensor: str, t_s: float) -> float:
        """Second derivative of the generated position of that layer, in m/s2.

        The generator differentiating its own closed-form signal. This is not
        an integration or differentiation of measured data.
        """
        h = 0.002
        x = lambda t: self._position_mm(sensor, t)
        return (x(t_s + h) - 2.0 * x(t_s) + x(t_s - h)) / (h * h) / 1000.0

    def roof_accel_m_s2(self, t_s: float) -> float:
        return self.accel_m_s2("FLOOR_3", t_s)

    def control_state(self) -> str:
        return "ON" if self.control_on else "OFF"

    def describe(self) -> dict:
        return {
            "id": CV_SOURCE,
            "origin": self.origin,
            "label": self.label,
            "waveform": self.waveform.describe(),
            "faults": self.faults.describe(),
            "control_state": self.control_state(),
            "control_gain": self.control_gain if self.control_on else 0.0,
            "control_latency_ms": self.control_latency_ms,
            "stage_stroke_mm": self.stage_stroke_mm,
            "imu_full_scale_m_s2": self.imu_full_scale_m_s2,
        }

    # -- record construction ----------------------------------------------
    def _cv_noise(self) -> float:
        sd = self.faults.cv_noise_mm
        return self._noise.gauss(0.0, sd) if sd else 0.0

    def _imu_error(self, sensor: str) -> float:
        error = self.faults.imu_bias(sensor)
        if self.faults.imu_noise_m_s2:
            error += self._noise.gauss(0.0, self.faults.imu_noise_m_s2)
        return error

    def _cv_record(self, frame_id: int, t_ms: float) -> dict:
        t_s = t_ms / 1000.0
        reference_lost = self.faults.reference_lost(t_ms)
        values = {
            "BASE": self.base_mm(t_s),
            "FLOOR_1": self.floor_mm(1, t_s),
            "FLOOR_2": self.floor_mm(2, t_s),
            "FLOOR_3": self.floor_mm(3, t_s),
        }
        markers = []
        for name, value in values.items():
            invalid = self.faults.marker_lost(name, t_ms)
            markers.append(
                {
                    "name": name,
                    "id": MARKER_IDS[name],
                    "x_mm": None if invalid else round(value + self._cv_noise(), 4),
                    "confidence": 0 if invalid else 0.95,
                    "valid": not invalid,
                    "reason": "missing" if invalid else "ok",
                }
            )
        status = "ok"
        if reference_lost:
            status = "reference_lost"
        elif any(not m["valid"] for m in markers):
            status = "degraded"
        return {
            "type": "measurement",
            "schema_version": 1,
            "source": CV_SOURCE,
            "trial_id": self.trial_id,
            "frame_id": frame_id,
            "t_ms": round(t_ms, 3),
            "timing_basis": "synthetic",
            "status": status,
            "markers": markers,
            "events": [],
        }

    def _ab_pair(self, record: dict, t_ms: float) -> dict:
        """The same instant computed twice - stabilizer OFF and ON - from the
        one base signal of this tick.

        It rides on the camera frame it belongs to, so it exists exactly when
        that frame exists: a dropped, paused or stopped stream stops it too,
        and a marker the camera lost is missing from both runs at once.
        """
        t_s = t_ms / 1000.0
        lost_all = record["status"] == "reference_lost"
        valid = {m["name"]: (m["valid"] and not lost_all) for m in record["markers"]}

        def run(control_on):
            values = {}
            for index in (1, 2, 3):
                key = f"FLOOR_{index}"
                values[key] = (round(self.floor_mm(index, t_s, control_on), 4)
                               if valid.get(key) else None)
            values["STAGE"] = (round(self.stage_absolute_mm(t_s, control_on), 4)
                               if valid.get("BASE") else None)
            return values

        return {
            "t": round(t_ms, 3),
            "BASE": round(self.base_mm(t_s), 4) if valid.get("BASE") else None,
            "off": run(False),
            "on": run(True),
        }

    def _imu_record(self, sequence: int, t_ms: float) -> RawRecord:
        """One acquisition cycle of the four IMUs: one timestamp, four readings."""
        t_s = t_ms / 1000.0
        trial_t_ms, clock_map_id, synchronized = self.clocks.map_time(IMU_SOURCE, t_ms)
        limit = (self.faults.imu_saturation_limit
                 if self.faults.imu_saturation_limit is not None else self.imu_full_scale_m_s2)
        readings, samples, events = [], [], []
        for sensor, channel in IMU_SENSORS:
            value = self.accel_m_s2(sensor, t_s) + self._imu_error(sensor)
            saturated = self.faults.saturated(value) or abs(value) > self.imu_full_scale_m_s2
            readings.append({"id": sensor, "ax_m_s2": None if saturated else round(value, 6),
                             "valid": not saturated,
                             "reason": "saturated" if saturated else "ok"})
            samples.append(Sample(
                source=IMU_SOURCE, trial_id=self.trial_id, sequence=sequence,
                channel=channel, origin="synthetic", source_t_ms=float(t_ms),
                timing_basis="synthetic", quantity="acceleration",
                reference_frame=IMU_REFERENCE_FRAME,
                value=None if saturated else round(value, 6),
                valid=not saturated, reason="saturated" if saturated else "ok",
                confidence=0 if saturated else None,
                trial_t_ms=trial_t_ms, clock_map_id=clock_map_id, synchronized=synchronized,
            ).validate())
            # One event when a sensor starts saturating and one when it stops,
            # not one per sample.
            if saturated != self._imu_saturated[sensor]:
                self._imu_saturated[sensor] = saturated
                events.append(Event(
                    source=IMU_SOURCE, trial_id=self.trial_id, kind="source_state",
                    severity="warning" if saturated else "info",
                    reason=(f"IMU {sensor} saturation began" if saturated
                            else f"IMU {sensor} back in range"),
                    source_t_ms=float(t_ms), trial_t_ms=trial_t_ms,
                    clock_map_id=clock_map_id, synchronized=synchronized,
                    detail={"health": "saturated", "sensor_id": sensor, "limit_m_s2": limit},
                ).validate())
        raw = {
            "type": "measurement",
            "schema_version": 1,
            "source": IMU_SOURCE,
            "trial_id": self.trial_id,
            "sequence": sequence,
            "t_ms": round(t_ms, 3),
            "timing_basis": "synthetic",
            "sensors": readings,
        }
        return RawRecord(source=IMU_SOURCE, raw=raw, samples=samples,
                         events=events, source_t_ms=float(t_ms))

    def _m1_record(self, sequence: int, t_ms: float) -> RawRecord:
        t_s = t_ms / 1000.0
        relative = self.stage_relative_mm(t_s)
        saturated = self.control_on and abs(relative) >= self.stage_stroke_mm - 1e-9
        trial_t_ms, clock_map_id, synchronized = self.clocks.map_time(M1_SOURCE, t_ms)
        raw = {
            "type": "status",
            "schema_version": 1,
            "source": M1_SOURCE,
            "trial_id": self.trial_id,
            "sequence": sequence,
            "t_ms": round(t_ms, 3),
            "timing_basis": "synthetic",
            "control_state": self.control_state(),
            "stage_relative_x_mm": round(relative, 4),
            "limit_flags": ["stroke_saturated"] if saturated else [],
            "fault": None,
        }
        sample = Sample(
            source=M1_SOURCE, trial_id=self.trial_id, sequence=sequence,
            channel="stage_relative_x", origin="synthetic", source_t_ms=float(t_ms),
            timing_basis="synthetic", quantity="displacement",
            reference_frame=STAGE_REFERENCE_FRAME,
            value=float(raw["stage_relative_x_mm"]), valid=True,
            reason="ok", confidence=None, trial_t_ms=trial_t_ms,
            clock_map_id=clock_map_id, synchronized=synchronized,
        ).validate()
        events = []
        if saturated != self._stage_saturated:
            self._stage_saturated = saturated
            events.append(
                Event(
                    source=M1_SOURCE, trial_id=self.trial_id, kind="source_state",
                    severity="warning" if saturated else "info",
                    reason="stage stroke saturation began" if saturated else "stage back within stroke",
                    source_t_ms=float(t_ms), trial_t_ms=trial_t_ms,
                    clock_map_id=clock_map_id, synchronized=synchronized,
                    detail={"limit_flags": raw["limit_flags"]},
                ).validate()
            )
        return RawRecord(source=M1_SOURCE, raw=raw, samples=[sample],
                         events=events, source_t_ms=float(t_ms))

    # -- iteration ---------------------------------------------------------
    def stop(self) -> None:
        self._stop = True

    def _normalized_cv(self, record: dict) -> RawRecord:
        try:
            return self._cv.normalize(record)
        except RecordRejected as exc:
            return RawRecord(source=CV_SOURCE, raw=record,
                             source_t_ms=record.get("t_ms", 0.0), rejected=[str(exc)])

    def records(self) -> Iterator[RawRecord]:
        tick_ms = 1000.0 / self.tick_hz
        playback = self.playback or PlaybackClock()
        tick = 0
        lost_channels = set()
        held_back = None            # for out-of-order injection
        while not self._stop:
            t_ms = tick * tick_ms
            if self.duration_ms is not None and t_ms > self.duration_ms:
                break
            if self.paced:
                # Blocks while paused; on resume the next tick is the one that
                # was due, so the waveform continues without a jump.
                if not playback.wait_until(t_ms / 1000.0, lambda: self._stop):
                    break

            if not self.faults.source_down(IMU_SOURCE, t_ms):
                yield self._imu_record(tick, t_ms)

            if tick % self.m1_every == 0 and not self.faults.source_down(M1_SOURCE, t_ms):
                yield self._m1_record(tick // self.m1_every, t_ms)

            if tick % self.cv_every == 0 and not self.faults.source_down(CV_SOURCE, t_ms):
                frame_id = tick // self.cv_every
                record = self._cv_record(frame_id, t_ms)

                # M3 delays a loss event until its consecutive-invalid threshold,
                # but values are already invalid from the first bad frame.
                now_lost = {m["name"] for m in record["markers"] if not m["valid"]}
                for channel in sorted(now_lost - lost_channels):
                    record["events"].append(
                        {"type": "marker_lost", "id": MARKER_IDS[channel],
                         "frame_id": frame_id, "t_ms": round(t_ms, 3)})
                for channel in sorted(lost_channels - now_lost):
                    record["events"].append(
                        {"type": "marker_recovered", "id": MARKER_IDS[channel],
                         "frame_id": frame_id, "t_ms": round(t_ms, 3)})
                lost_channels = now_lost

                normalized = self._normalized_cv(record)
                normalized.ab = self._ab_pair(record, t_ms)

                if self.faults.reorder_every and frame_id % self.faults.reorder_every == 0:
                    held_back = normalized            # deliver it after the next frame
                else:
                    yield normalized
                    if held_back is not None:
                        yield held_back               # arrives late, out of order
                        held_back = None
                    if (self.faults.duplicate_every
                            and frame_id % self.faults.duplicate_every == 0):
                        yield normalized              # same sequence, delivered twice
            tick += 1

        if held_back is not None:
            yield held_back
