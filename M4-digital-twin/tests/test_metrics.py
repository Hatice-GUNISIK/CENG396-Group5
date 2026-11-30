"""V09-V13 - metric arithmetic with known waveforms."""

import math
import unittest

from app.compare import reduction_percent
from app.metrics import compute_metrics

GAP = 1100.0


def points(times_s, values):
    return [
        {"t_ms": t * 1000.0, "value": v, "valid": v is not None}
        for t, v in zip(times_s, values)
    ]


class MetricTests(unittest.TestCase):
    def test_v09_constant_waveform(self):
        result = compute_metrics(points([0, 1, 2], [5, 5, 5]), "BASE", "mm",
                                 max_analysis_gap_ms=GAP, interval_ms=(0.0, 2000.0))
        self.assertEqual(result.peak_abs, 5)
        self.assertAlmostEqual(result.rms, 5.0)
        self.assertAlmostEqual(result.coverage, 1.0)
        self.assertTrue(result.rms_available)

    def test_v09_constant_zero_is_not_missing(self):
        result = compute_metrics(points([0, 1, 2], [0, 0, 0]), "BASE", "mm",
                                 max_analysis_gap_ms=GAP, interval_ms=(0.0, 2000.0))
        self.assertEqual(result.peak_abs, 0)
        self.assertEqual(result.rms, 0.0)
        self.assertTrue(result.rms_available)
        self.assertEqual(result.invalid_count, 0)

    def test_v10_uneven_sample_times(self):
        result = compute_metrics(points([0, 1, 3], [0, 2, 2]), "FLOOR_3", "mm",
                                 max_analysis_gap_ms=5000.0, interval_ms=(0.0, 3000.0))
        self.assertEqual(result.peak_abs, 2)
        self.assertAlmostEqual(result.rms, math.sqrt(10.0 / 3.0))
        self.assertAlmostEqual(result.eligible_duration_ms, 3000.0)

    def test_v11_gap_aware_coverage(self):
        result = compute_metrics(points([0, 1, 2, 3], [2, 2, None, 2]), "FLOOR_3", "mm",
                                 max_analysis_gap_ms=GAP, min_coverage=0.6,
                                 interval_ms=(0.0, 3000.0))
        self.assertEqual(result.pair_count, 1)
        self.assertAlmostEqual(result.eligible_duration_ms, 1000.0)
        self.assertAlmostEqual(result.coverage, 1.0 / 3.0)
        self.assertAlmostEqual(result.rms, 2.0)
        self.assertFalse(result.rms_available)
        self.assertIn("coverage", result.unavailable_reason)

    def test_missing_values_are_never_bridged(self):
        result = compute_metrics(points([0, 1, 2], [4, None, 4]), "FLOOR_1", "mm",
                                 max_analysis_gap_ms=5000.0, interval_ms=(0.0, 2000.0))
        self.assertEqual(result.pair_count, 0)
        self.assertFalse(result.rms_available)
        self.assertEqual(result.peak_abs, 4)

    def test_v12_no_usable_interval(self):
        lonely = compute_metrics(points([0], [3]), "BASE", "mm",
                                 max_analysis_gap_ms=GAP, interval_ms=(0.0, 1000.0))
        self.assertEqual(lonely.peak_abs, 3)
        self.assertIsNone(lonely.rms)
        self.assertFalse(lonely.rms_available)

        all_invalid = compute_metrics(points([0, 1], [None, None]), "BASE", "mm",
                                      max_analysis_gap_ms=GAP, interval_ms=(0.0, 1000.0))
        self.assertIsNone(all_invalid.peak_abs)
        self.assertFalse(all_invalid.rms_available)

        zero_window = compute_metrics(points([0, 0], [2, 2]), "BASE", "mm",
                                      max_analysis_gap_ms=GAP, interval_ms=(0.0, 0.0))
        self.assertFalse(zero_window.rms_available)
        self.assertIsNone(zero_window.coverage)

    def test_segment_boundary_is_not_bridged(self):
        result = compute_metrics(points([0, 1, 2], [3, 3, 3]), "BASE", "mm",
                                 max_analysis_gap_ms=5000.0, interval_ms=(0.0, 2000.0),
                                 boundaries_ms=[1500.0])
        self.assertEqual(result.pair_count, 1)

    def test_v13_off_on_arithmetic(self):
        self.assertAlmostEqual(reduction_percent(10, 6)[0], 40.0)
        self.assertAlmostEqual(reduction_percent(10, 12)[0], -20.0)
        value, reason = reduction_percent(0, 6)
        self.assertIsNone(value)
        self.assertIn("zero", reason)
        value, reason = reduction_percent(0.1, 0.05, near_zero=0.2)
        self.assertIsNone(value)
        self.assertIn("noise threshold", reason)
        self.assertIsNone(reduction_percent(None, 6)[0])

    def test_peak_is_sign_neutral_and_series_stays_signed(self):
        result = compute_metrics(points([0, 1], [3, -4]), "BASE", "mm",
                                 max_analysis_gap_ms=GAP, interval_ms=(0.0, 1000.0))
        self.assertEqual(result.peak_abs, 4)
        self.assertAlmostEqual(result.rms, math.sqrt(12.5))

    def test_out_of_order_input_is_sorted_not_double_counted(self):
        shuffled = points([2, 0, 1], [5, 5, 5])
        result = compute_metrics(shuffled, "BASE", "mm", max_analysis_gap_ms=GAP,
                                 interval_ms=(0.0, 2000.0))
        self.assertEqual(result.pair_count, 2)
        self.assertAlmostEqual(result.rms, 5.0)


if __name__ == "__main__":
    unittest.main()


class LongSequenceTests(unittest.TestCase):
    """A closed-form check across the whole adapter -> buffer -> metric chain."""

    def test_sine_rms_matches_amplitude_over_sqrt_two(self):
        from app.adapters import SyntheticAdapter
        from app.buffers import BufferStore
        from app.clockmap import ClockMap, ClockRegistry

        clocks = ClockRegistry([ClockMap(map_id="m", sources=("cv_sim", "imu_sim", "m1_sim"))])
        adapter = SyntheticAdapter(clocks, base_amplitude_mm=10.0, frequency_hz=1.0,
                                   paced=False, duration_ms=20000.0, loss_window_ms=None)
        store = BufferStore(capacity=20000)
        for record in adapter.records():
            for sample in record.samples:
                store.accept(sample)

        buffer = store.get("cv_sim", "BASE")
        self.assertGreater(len(buffer.points), 500)
        result = compute_metrics(
            list(buffer.points), "BASE", "mm", max_analysis_gap_ms=200.0,
            min_coverage=0.9, interval_ms=(0.0, 20000.0),
        )
        self.assertTrue(result.rms_available)
        self.assertAlmostEqual(result.peak_abs, 10.0, delta=0.05)
        self.assertAlmostEqual(result.rms, 10.0 / math.sqrt(2.0), delta=0.05,
                               msg="a full-cycle sine must give RMS = A/sqrt(2)")
        self.assertGreaterEqual(result.coverage, 0.99)

    def test_control_off_roof_response_exceeds_control_on(self):
        """The generator is built so ON damps the invented sway. This checks the
        measurement chain, not any physical claim."""
        from app.adapters import SyntheticAdapter
        from app.clockmap import ClockMap, ClockRegistry

        def roof_peak(control_on):
            clocks = ClockRegistry([ClockMap(map_id="m",
                                             sources=("cv_sim", "imu_sim", "m1_sim"))])
            adapter = SyntheticAdapter(clocks, control_on=control_on, paced=False,
                                       duration_ms=10000.0, loss_window_ms=None)
            values = [s.value for r in adapter.records() for s in r.samples
                      if s.channel == "FLOOR_3" and s.valid]
            return max(abs(v) for v in values)

        self.assertGreater(roof_peak(False), roof_peak(True))
