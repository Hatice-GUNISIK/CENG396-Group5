"""Camera + IMU fusion: one displacement per layer from two sensors.

The camera (M3) measures where a layer is, without drift, but only 30 times a
second and not while a marker is blurred or hidden. The IMU (M2) measures
acceleration 100 times a second, but turning acceleration into position takes
two integrations, and the smallest constant error (bias) grows with the square
of time. Each sensor is good exactly where the other is weak, so they are
combined per layer:

    layer             camera marker   IMU sensor (channel)
    base              BASE            BASE    (base_accel_x)
    stage / floor 1   FLOOR_1         STAGE   (stage_accel_x)
    floor 2           FLOOR_2         FLOOR_2 (floor2_accel_x)
    roof              FLOOR_3         FLOOR_3 (roof_accel_x)

Method: a third-order complementary filter written as an observer. Between
camera frames the IMU's acceleration is integrated twice (position and velocity
follow fast motion); every camera frame pulls the estimate back towards the
measured position and updates an estimate of the IMU's bias. With the three
gains L1 = 3wc, L2 = 3wc^2, L3 = wc^3 the estimation error decays with a triple
pole at -wc: below the crossover frequency wc the camera decides, above it the
IMU does, and a constant IMU bias is learnt instead of integrated.

For comparison the module also outputs the IMU alone, integrated twice with a
leak (a high-pass at `leak_hz`) so it stays bounded. It shows why the camera is
needed: with any bias it settles at an offset of bias / (2 pi leak_hz)^2 and its
phase is shifted at low frequency.

Only samples on the shared trial clock (`synchronized`) are fused: mixing two
unaligned clocks would be worse than either sensor alone. Derived values are
recomputed from the recorded raw samples, never stored as measurements.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .model import Sample

# camera channel -> IMU channel of the same layer
LAYER_IMU = {
    "BASE": "base_accel_x",
    "FLOOR_1": "stage_accel_x",
    "FLOOR_2": "floor2_accel_x",
    "FLOOR_3": "roof_accel_x",
}
IMU_LAYER = {imu: layer for layer, imu in LAYER_IMU.items()}
FUSED_PREFIX = "fused_"
IMU_ONLY_PREFIX = "imu_int_"
SOURCE = "fusion"
REFERENCE_FRAME = "fixed_support_trial_zero"


@dataclass
class _Layer:
    # fused observer, in mm, mm/s and mm/s^2
    x: float = 0.0
    v: float = 0.0
    bias: float = 0.0
    fixed: bool = False            # has seen a camera position
    fixed_ms: Optional[float] = None
    last_imu_ms: Optional[float] = None
    last_cam_ms: Optional[float] = None
    # IMU alone, leaky double integral
    ix: float = 0.0
    iv: float = 0.0
    last_a: float = 0.0            # previous acceleration, mm/s^2 (trapezoid rule)
    # comparison: fused minus camera at each camera frame (residuals)
    residual_sq: float = 0.0
    residual_n: int = 0
    imu_samples: int = 0


@dataclass
class FusionEngine:
    crossover_hz: float = 0.5      # below: camera, above: IMU
    leak_hz: float = 0.1           # IMU-only integral high-pass
    bridge_ms: float = 1000.0      # how long the IMU may carry on without the camera
    max_imu_gap_ms: float = 100.0  # a longer IMU silence restarts the integration
    settle_ms: float = 3000.0      # start-up transient left out of the residual
    output_every: int = 2          # derived samples per IMU sample (100 Hz -> 50 Hz)
    layers: Dict[str, _Layer] = field(default_factory=dict)
    _sequence: int = 0

    @property
    def gains(self):
        wc = 2.0 * math.pi * self.crossover_hz
        return 3.0 * wc, 3.0 * wc * wc, wc ** 3

    def reset(self) -> None:
        self.layers.clear()
        self._sequence = 0

    def _layer(self, name: str) -> _Layer:
        if name not in self.layers:
            self.layers[name] = _Layer()
        return self.layers[name]

    # -- inputs -----------------------------------------------------------
    def feed(self, sample: Sample) -> List[Sample]:
        """Take one accepted measurement; return the derived samples it produces."""
        if not sample.synchronized or sample.trial_t_ms is None:
            return []
        if sample.quantity == "displacement" and sample.channel in LAYER_IMU:
            self._camera(sample)
            return []
        if sample.quantity == "acceleration" and sample.channel in IMU_LAYER:
            return self._imu(sample)
        return []

    def _camera(self, sample: Sample) -> None:
        if not sample.valid or sample.value is None:
            return                      # a gap: the IMU carries on alone for a while
        layer = self._layer(sample.channel)
        t = sample.trial_t_ms
        z = float(sample.value)
        if not layer.fixed:
            layer.x, layer.v, layer.bias = z, 0.0, 0.0
            layer.fixed = True
            layer.fixed_ms = t
            layer.last_cam_ms = t
            return
        error = z - layer.x
        if t - layer.fixed_ms >= self.settle_ms:      # after the start-up transient
            layer.residual_sq += error * error
            layer.residual_n += 1
        dt = (t - layer.last_cam_ms) / 1000.0 if layer.last_cam_ms is not None else 0.0
        dt = min(max(dt, 0.005), 0.1)
        l1, l2, l3 = self.gains
        layer.x += l1 * error * dt
        layer.v += l2 * error * dt
        layer.bias -= l3 * error * dt
        layer.last_cam_ms = t

    def _imu(self, sample: Sample) -> List[Sample]:
        name = IMU_LAYER[sample.channel]
        layer = self._layer(name)
        t = sample.trial_t_ms
        if not sample.valid or sample.value is None:
            layer.last_imu_ms = None    # a saturated or missing sample breaks the chain
            return []
        a = float(sample.value) * 1000.0            # m/s^2 -> mm/s^2
        if layer.last_imu_ms is None or not 0.0 < t - layer.last_imu_ms <= self.max_imu_gap_ms:
            layer.last_imu_ms = t
            layer.last_a = a
            return []
        dt = (t - layer.last_imu_ms) / 1000.0
        layer.last_imu_ms = t
        a_mid = 0.5 * (a + layer.last_a)            # trapezoid: no half-step phase lag
        layer.last_a = a
        layer.imu_samples += 1

        # fused: integrate the bias-corrected acceleration
        if layer.fixed:
            acc = a_mid - layer.bias
            v0 = layer.v
            layer.v += acc * dt
            layer.x += 0.5 * (v0 + layer.v) * dt

        # IMU alone: leaky double integral
        leak = math.exp(-2.0 * math.pi * self.leak_hz * dt)
        iv0 = layer.iv
        layer.iv = layer.iv * leak + a_mid * dt
        layer.ix = layer.ix * leak + 0.5 * (iv0 + layer.iv) * dt

        if layer.imu_samples % self.output_every:
            return []
        fresh = (layer.fixed and layer.last_cam_ms is not None
                 and t - layer.last_cam_ms <= self.bridge_ms)
        return [
            self._sample(sample, FUSED_PREFIX + name, layer.x if fresh else None,
                         "ok" if fresh else ("no camera fix" if not layer.fixed
                                             else "camera gap too long")),
            self._sample(sample, IMU_ONLY_PREFIX + name, layer.ix, "ok"),
        ]

    def _sample(self, imu: Sample, channel: str, value, reason: str) -> Sample:
        self._sequence += 1
        valid = value is not None
        return Sample(
            source=SOURCE, trial_id=imu.trial_id, sequence=self._sequence,
            channel=channel, origin=imu.origin, source_t_ms=float(imu.trial_t_ms),
            timing_basis="fusion", quantity="displacement",
            reference_frame=REFERENCE_FRAME,
            value=round(value, 4) if valid else None, valid=valid, reason=reason,
            confidence=None if valid else 0, trial_t_ms=float(imu.trial_t_ms),
            clock_map_id=imu.clock_map_id, synchronized=True,
            recorded_origin=imu.recorded_origin,
        ).validate()

    # -- status -----------------------------------------------------------
    def describe(self) -> dict:
        layers = {}
        for name, layer in self.layers.items():
            layers[name] = {
                "has_camera": layer.fixed,
                "has_imu": layer.imu_samples > 0,
                "bias_estimate_m_s2": round(layer.bias / 1000.0, 5) if layer.fixed else None,
                "camera_residual_rms_mm": (round(math.sqrt(layer.residual_sq / layer.residual_n), 4)
                                           if layer.residual_n else None),
            }
        return {
            "method": "third-order complementary filter (camera position + IMU acceleration)",
            "crossover_hz": self.crossover_hz,
            "imu_only_leak_hz": self.leak_hz,
            "bridge_ms": self.bridge_ms,
            "layers": layers,
        }
