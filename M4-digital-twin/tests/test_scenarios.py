"""The independent test suite itself: every scenario must pass, and the
machinery that judges them must be capable of failing."""

import unittest

from app import waveforms
from app.config import AcceptanceConfig
from app.faults import FaultPlan
from app.scenarios import (
    CATALOG, CATALOG_BY_ID, expect_peak, expect_rms, off_on_pair, run_scenario, Scenario,
)


class CatalogTests(unittest.TestCase):
    def test_every_scenario_passes_all_of_its_checks(self):
        for scenario in CATALOG:
            with self.subTest(scenario=scenario.id):
                run = run_scenario(scenario)
                self.assertTrue(scenario.checks, f"{scenario.id} asserts nothing")
                for check in scenario.checks:
                    result = check(run)
                    self.assertTrue(
                        result.passed,
                        f"{scenario.id} :: {result.name}: "
                        f"expected {result.expected}, measured {result.actual}",
                    )

    def test_scenario_ids_and_plan_links_are_unique_and_present(self):
        ids = [s.id for s in CATALOG]
        self.assertEqual(len(ids), len(set(ids)))
        for scenario in CATALOG:
            self.assertTrue(scenario.verification_ids, f"{scenario.id} links to no plan item")
            self.assertTrue(scenario.note, f"{scenario.id} explains nothing")

    def test_scenarios_are_deterministic(self):
        scenario = CATALOG_BY_ID["S10"]            # the pseudo-random one
        first = run_scenario(scenario).metrics["BASE"]
        second = run_scenario(scenario).metrics["BASE"]
        self.assertEqual(first["peak_abs"], second["peak_abs"])
        self.assertEqual(first["rms"], second["rms"])
        self.assertEqual(first["valid_count"], second["valid_count"])

    def test_a_wrong_expectation_actually_fails(self):
        """A suite that cannot fail proves nothing."""
        scenario = Scenario(
            id="SELFTEST", title="deliberately wrong expectation",
            verification_ids=("V09",), waveform=waveforms.get("sine"),
            checks=(expect_peak("BASE", 999.0), expect_rms("BASE", 0.0)),
        )
        run = run_scenario(scenario)
        self.assertFalse(any(check(run).passed for check in scenario.checks))

    def test_off_on_pair_shares_one_disturbance(self):
        off_scenario, on_scenario = off_on_pair()
        off = run_scenario(off_scenario)
        on = run_scenario(on_scenario)
        self.assertAlmostEqual(off.metrics["BASE"]["peak_abs"],
                               on.metrics["BASE"]["peak_abs"], places=9,
                               msg="both runs must see the same base input")
        self.assertLess(on.metrics["FLOOR_3"]["peak_abs"],
                        off.metrics["FLOOR_3"]["peak_abs"])
        self.assertEqual(off.metrics["stage_relative_x"]["peak_abs"], 0.0,
                         "with control OFF the stage is fixed relative to the base")


class FaultTests(unittest.TestCase):
    def test_repeating_window_wraps(self):
        plan = FaultPlan(marker_loss=(("FLOOR_3", 2000.0, 3000.0),), repeat_every_ms=10000.0)
        self.assertTrue(plan.marker_lost("FLOOR_3", 2500.0))
        self.assertTrue(plan.marker_lost("FLOOR_3", 12500.0))
        self.assertFalse(plan.marker_lost("FLOOR_3", 5000.0))
        self.assertFalse(plan.marker_lost("BASE", 2500.0))

    def test_one_shot_window_does_not_repeat(self):
        plan = FaultPlan(marker_loss=(("FLOOR_3", 2000.0, 3000.0),))
        self.assertTrue(plan.marker_lost("FLOOR_3", 2500.0))
        self.assertFalse(plan.marker_lost("FLOOR_3", 12500.0))

    def test_summary_mentions_every_injected_fault(self):
        plan = FaultPlan(
            marker_loss=(("FLOOR_1", 0.0, 1.0),), reference_loss=(2.0, 3.0),
            imu_saturation_limit=2.0, source_dropout=(("imu_sim", 4.0, 5.0),),
            duplicate_every=5, reorder_every=7, unmapped_sources=("m1_sim",),
        )
        summary = plan.summary()
        for fragment in ("FLOOR_1", "reference", "IMU saturates", "imu_sim silent",
                         "duplicated", "out of order", "unmapped clock"):
            self.assertIn(fragment, summary)


class ConfigSwitchTests(unittest.TestCase):
    def test_live_switches_build_a_matching_plan(self):
        from app.config import AppConfig
        config = AppConfig(simulated_waveform="square", fault_marker_loss=True,
                           fault_imu_dropout=True, fault_unmapped_imu_clock=True).validate()
        plan = config.build_faults()
        self.assertTrue(plan.marker_loss)
        self.assertTrue(plan.source_dropout)
        self.assertEqual(plan.unmapped_sources, ("imu_sim",))
        self.assertIsNone(plan.repeat_every_ms, "a live fault holds; it does not blink")
        self.assertTrue(plan.marker_lost("FLOOR_3", 0.0))
        self.assertTrue(plan.marker_lost("FLOOR_3", 3_600_000.0))
        self.assertEqual(config.build_waveform().name, "square")
        self.assertNotIn("imu_sim", config.clock_sources())
        self.assertIsNone(config.clock_registry().for_source("imu_sim"))

    def test_no_switches_means_no_faults(self):
        from app.config import AppConfig
        self.assertEqual(AppConfig().build_faults().summary(), "no injected faults")

    def test_unknown_waveform_is_refused_by_config(self):
        from app.config import AppConfig, ConfigError
        with self.assertRaises(ConfigError):
            AppConfig(simulated_waveform="tsunami").validate()


if __name__ == "__main__":
    unittest.main()
