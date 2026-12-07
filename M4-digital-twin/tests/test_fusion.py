"""Camera + IMU fusion against signals whose true position is known."""

import math
import random
import unittest

from app.fusion import FusionEngine
from app.model import Sample


def _sample(source, channel, quantity, t_ms, value, synchronized=True, seq=[0]):
    seq[0] += 1
    valid = value is not None
    return Sample(
        source=source, trial_id="t", sequence=seq[0], channel=channel, origin="synthetic",
        source_t_ms=t_ms, timing_basis="synthetic", quantity=quantity,
        reference_frame="x", value=value, valid=valid, reason="ok" if valid else "missing",
        confidence=None if valid else 0, trial_t_ms=t_ms if synchronized else None,
        clock_map_id="m" if synchronized else None, synchronized=synchronized,
    )


def run(seconds=20.0, amp=10.0, freq=0.7, bias=0.0, imu_noise=0.0, cam_noise=0.0,
        camera_gap=None, synchronized=True, layer="FLOOR_3", imu="roof_accel_x"):
    """Feed a sine through the engine: IMU at 100 Hz, camera at 33 Hz.
    Returns lists of (t_s, truth_mm, fused_mm or None, imu_only_mm)."""
    rng = random.Random(7)
    engine = FusionEngine()
    w = 2 * math.pi * freq
    rows, last = [], {}
    for tick in range(int(seconds * 100)):
        t_ms = tick * 10.0
        t = t_ms / 1000.0
        acc = -amp * w * w * math.sin(w * t) / 1000.0 + bias + rng.gauss(0, imu_noise)
        out = engine.feed(_sample("imu", imu, "acceleration", t_ms, acc, synchronized))
        for s in out:
            last[s.channel.split("_")[0]] = s.value
        if out:
            rows.append((t, amp * math.sin(w * t), last.get("fused"), last.get("imu")))
        if tick % 3 == 0:
            gap = camera_gap and camera_gap[0] <= t < camera_gap[1]
            z = None if gap else amp * math.sin(w * t) + rng.gauss(0, cam_noise)
            engine.feed(_sample("cv", layer, "displacement", t_ms, z, synchronized))
    return engine, rows


def rms(values):
    values = list(values)
    return math.sqrt(sum(v * v for v in values) / len(values))


class FusionTests(unittest.TestCase):
    def test_perfect_sensors_follow_the_true_motion(self):
        _, rows = run()
        late = [r for r in rows if r[0] > 5]
        self.assertLess(rms(f - x for _, x, f, _ in late), 0.05)

    def test_imu_bias_is_learnt_not_integrated(self):
        engine, rows = run(bias=0.02, imu_noise=0.02, cam_noise=0.05)
        late = [r for r in rows if r[0] > 8]
        fused_error = rms(f - x for _, x, f, _ in late)
        imu_error = rms(i - x for _, x, _, i in late)
        self.assertLess(fused_error, 0.15)                   # within camera noise
        self.assertGreater(imu_error, 10 * fused_error)      # the IMU alone is far off
        bias = engine.describe()["layers"]["FLOOR_3"]["bias_estimate_m_s2"]
        self.assertAlmostEqual(bias, 0.02, delta=0.004)

    def test_imu_bridges_a_short_camera_gap(self):
        _, rows = run(bias=0.02, imu_noise=0.02, cam_noise=0.05, camera_gap=(10.0, 10.6))
        during = [r for r in rows if 10.0 <= r[0] < 10.6]
        self.assertTrue(all(f is not None for _, _, f, _ in during))
        self.assertLess(max(abs(f - x) for _, x, f, _ in during), 1.0)

    def test_a_long_camera_gap_is_reported_not_guessed(self):
        _, rows = run(camera_gap=(10.0, 13.0))
        late_in_gap = [r for r in rows if 11.2 <= r[0] < 13.0]
        self.assertTrue(late_in_gap)
        self.assertTrue(all(f is None for _, _, f, _ in late_in_gap))
        after = [r for r in rows if r[0] > 15]
        self.assertLess(rms(f - x for _, x, f, _ in after), 0.1)

    def test_unsynchronized_clocks_are_not_fused(self):
        _, rows = run(synchronized=False)
        self.assertEqual(rows, [])

    def test_fast_shaking_is_followed_between_camera_frames(self):
        # 5 Hz: the camera sees only six frames per cycle; the fused estimate
        # still follows the motion closely at every IMU step.
        _, rows = run(freq=5.0, amp=6.0, bias=0.02, imu_noise=0.02, cam_noise=0.05)
        late = [r for r in rows if r[0] > 5]
        self.assertLess(rms(f - x for _, x, f, _ in late), 0.3)


if __name__ == "__main__":
    unittest.main()
