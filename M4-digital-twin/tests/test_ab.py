"""OFF vs ON under one identical input."""

import json
import unittest

from app.ab import ab_comparison
from app.config import AppConfig


class AbTests(unittest.TestCase):
    def test_both_runs_share_one_input_and_on_moves_the_roof_less(self):
        result = ab_comparison(AppConfig(simulated_waveform="sine").validate())
        summary = result["summary"]
        self.assertTrue(summary["base_rms"]["identical"])
        self.assertEqual(result["off"]["BASE"], result["on"]["BASE"])
        self.assertLess(summary["roof_rms"]["on"], summary["roof_rms"]["off"])
        self.assertGreater(summary["roof_rms"]["reduction_pct"], 0)
        json.dumps(result, allow_nan=False)        # must be valid JSON for the UI

    def test_reduction_matches_the_closed_form_for_a_late_controller(self):
        """A controller that cancels a fraction g of a sine, tau seconds late,
        leaves |1 - g*exp(-j*w*tau)| of it. Every floor of a linear structure
        then scales by the same factor. The dashboard's number must agree."""
        import cmath, math
        for gain, latency_ms, freq in ((0.85, 40.0, 0.7), (0.85, 0.0, 0.7),
                                       (0.6, 80.0, 1.5)):
            config = AppConfig(simulated_waveform="sine", simulated_frequency_hz=freq,
                               mock_control_gain=gain,
                               mock_control_latency_ms=latency_ms).validate()
            result = ab_comparison(config)
            residual = abs(1 - gain * cmath.exp(-2j * math.pi * freq * latency_ms / 1000.0))
            expected = 100.0 * (1.0 - residual)
            with self.subTest(gain=gain, latency_ms=latency_ms, freq=freq):
                self.assertAlmostEqual(result["summary"]["roof_rms"]["reduction_pct"],
                                       expected, delta=0.3)
                self.assertAlmostEqual(result["model"]["predicted_reduction_pct"],
                                       expected, places=6)
                for floor in result["floors"]:
                    self.assertAlmostEqual(floor["reduction_pct"], expected, delta=0.3,
                                           msg="a single sine gives every floor the same reduction")

    def test_broadband_input_gives_floors_different_reductions(self):
        result = ab_comparison(AppConfig(simulated_waveform="chirp").validate())
        values = [f["reduction_pct"] for f in result["floors"] if f["reduction_pct"] is not None]
        self.assertEqual(len(values), 3)
        self.assertGreater(max(values) - min(values), 0.5,
                           "a sweep should not reduce every floor identically")

    def test_live_series_cover_every_floor(self):
        result = ab_comparison(AppConfig(simulated_waveform="sine").validate())
        self.assertGreater(result["window_ms"], 0)
        for run in ("off", "on"):
            for floor in ("FLOOR_1", "FLOOR_2", "FLOOR_3"):
                self.assertEqual(len(result[run][floor]), len(result["t_ms"]))

    def test_off_stage_is_fixed_to_the_base(self):
        result = ab_comparison(AppConfig(simulated_waveform="sine").validate())
        for base, stage in zip(result["off"]["BASE"], result["off"]["STAGE"]):
            if base is not None and stage is not None:
                self.assertAlmostEqual(base, stage, places=6)

    def test_no_motion_gives_undefined_not_zero_percent(self):
        result = ab_comparison(AppConfig(simulated_waveform="sine",
                                         simulated_base_amplitude_mm=0.0).validate())
        rms = result["summary"]["roof_rms"]
        self.assertIsNone(rms["reduction_pct"])
        self.assertIn("zero", rms["reason"])

    def test_lost_marker_stays_a_gap_in_both_runs(self):
        config = AppConfig(simulated_waveform="sine", fault_marker_loss=True).validate()
        result = ab_comparison(config)
        self.assertIn(None, result["off"]["FLOOR_3"])
        self.assertIn(None, result["on"]["FLOOR_3"])
        self.assertNotIn(None, result["off"]["BASE"])


if __name__ == "__main__":
    unittest.main()
