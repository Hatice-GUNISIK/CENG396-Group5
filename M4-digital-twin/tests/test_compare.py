"""V13, V14, V15 - OFF/ON comparison, provenance and comparability."""

import unittest

from app.compare import compare_trials, comparability_warnings


def summary(control_mode, origin="live", base_peak=10.0, roof_peak=8.0,
            duration_ms=20000.0, recorded_origin=None, base_rms=6.0):
    return {
        "trial_id": f"{control_mode}-{origin}",
        "control_mode": control_mode,
        "origin": origin,
        "recorded_origin": recorded_origin,
        "duration_ms": duration_ms,
        "metrics": [
            {"channel": "BASE", "unit": "mm", "peak_abs": base_peak, "rms": base_rms,
             "rms_available": True},
            {"channel": "FLOOR_3", "unit": "mm", "peak_abs": roof_peak, "rms": 5.0,
             "rms_available": True},
        ],
    }


class ComparisonTests(unittest.TestCase):
    def test_v13_reduction_is_reported_with_its_sign(self):
        off = summary("OFF", roof_peak=10.0)
        on = summary("ON", roof_peak=6.0)
        comparison, context = compare_trials(off, on, channel="FLOOR_3")
        self.assertTrue(comparison.available)
        self.assertAlmostEqual(comparison.reduction_pct, 40.0)
        self.assertEqual(comparison.unit, "mm")
        self.assertEqual(context["off"]["base_peak_abs"], 10.0)

        worse, _ = compare_trials(off, summary("ON", roof_peak=12.0), channel="FLOOR_3")
        self.assertAlmostEqual(worse.reduction_pct, -20.0)
        self.assertTrue(worse.available, "a worsening result is never hidden")

    def test_v13_zero_baseline_is_unavailable_not_nan(self):
        comparison, _ = compare_trials(summary("OFF", roof_peak=0.0),
                                       summary("ON", roof_peak=0.0), channel="FLOOR_3")
        self.assertFalse(comparison.available)
        self.assertIsNone(comparison.reduction_pct)
        self.assertIn("zero", comparison.reason)

    def test_unavailable_metric_blocks_the_percentage(self):
        on = summary("ON")
        on["metrics"][1]["rms_available"] = False
        comparison, _ = compare_trials(summary("OFF"), on, channel="FLOOR_3",
                                       metric_name="rms")
        self.assertFalse(comparison.available)
        self.assertIn("unavailable", comparison.reason)

    def test_v14_unknown_mode_is_not_off(self):
        warnings, _, _ = comparability_warnings(summary("UNKNOWN"), summary("ON"))
        self.assertTrue(any("UNKNOWN is not OFF" in w for w in warnings))

    def test_v14_synthetic_and_measured_cannot_be_physical_evidence(self):
        warnings, _, _ = comparability_warnings(
            summary("OFF", origin="simulated"), summary("ON", origin="live")
        )
        self.assertTrue(any("not live measurement" in w for w in warnings))
        self.assertTrue(any("mixed provenance" in w for w in warnings))

    def test_v15_different_base_input_is_surfaced(self):
        warnings, _, _ = comparability_warnings(
            summary("OFF", base_peak=20.0, base_rms=14.0),
            summary("ON", base_peak=8.0, base_rms=5.0),
        )
        self.assertTrue(any("base-input peak differs" in w for w in warnings))
        self.assertTrue(any("cannot be attributed to active control alone" in w
                            for w in warnings))

    def test_v15_missing_base_input_is_surfaced(self):
        off = summary("OFF")
        off["metrics"] = [off["metrics"][1]]
        warnings, _, _ = comparability_warnings(off, summary("ON"))
        self.assertTrue(any("base-input peak missing" in w for w in warnings))

    def test_duration_mismatch_is_surfaced(self):
        warnings, _, _ = comparability_warnings(
            summary("OFF", duration_ms=30000.0), summary("ON", duration_ms=5000.0)
        )
        self.assertTrue(any("durations differ" in w for w in warnings))

    def test_comparable_live_trials_raise_no_warning(self):
        warnings, _, _ = comparability_warnings(
            summary("OFF", base_peak=10.0, base_rms=6.0, roof_peak=10.0),
            summary("ON", base_peak=10.4, base_rms=6.1, roof_peak=6.0),
        )
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
