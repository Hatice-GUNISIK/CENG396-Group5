"""The OFF/ON comparison is part of the live stream, never a separate clock.

It must stop when the source stops or pauses, follow the same faults at the
same instant, and match the live run sample for sample.
"""

import shutil
import tempfile
import time
import unittest

from app.adapters.synthetic import SyntheticAdapter
from app.clockmap import ClockRegistry
from app.config import AppConfig
from app.faults import FaultPlan, UNTIL_CLEARED
from app.pipeline import Pipeline


def _adapter(**kw):
    config = AppConfig()
    return SyntheticAdapter(config.clock_registry(), paced=False, duration_ms=2000,
                            loss_window_ms=None, **kw)


class PairTests(unittest.TestCase):
    def test_on_run_equals_the_live_run_and_base_is_shared(self):
        adapter = _adapter(control_on=True)
        checked = 0
        for record in adapter.records():
            if record.ab is None:
                continue
            live = {s.channel: s.value for s in record.samples}
            pair = record.ab
            for key in ("FLOOR_1", "FLOOR_2", "FLOOR_3"):
                self.assertAlmostEqual(pair["on"][key], live[key], places=3)
            self.assertAlmostEqual(pair["BASE"], live["BASE"], places=3)
            checked += 1
        self.assertGreater(checked, 50)

    def test_off_run_equals_a_control_off_live_run(self):
        off_live = [r for r in _adapter(control_on=False).records() if r.ab]
        on_live = [r for r in _adapter(control_on=True).records() if r.ab]
        for a, b in zip(off_live, on_live):
            roof_off = {s.channel: s.value for s in a.samples}["FLOOR_3"]
            self.assertAlmostEqual(b.ab["off"]["FLOOR_3"], roof_off, places=3)

    def test_a_lost_marker_is_missing_from_both_runs(self):
        faults = FaultPlan(marker_loss=(("FLOOR_3", 0.0, UNTIL_CLEARED),))
        pairs = [r.ab for r in _adapter(faults=faults).records() if r.ab]
        self.assertTrue(all(p["off"]["FLOOR_3"] is None and p["on"]["FLOOR_3"] is None
                            for p in pairs))
        self.assertTrue(all(p["on"]["FLOOR_1"] is not None for p in pairs))

    def test_reference_loss_blanks_everything(self):
        faults = FaultPlan(reference_loss=(0.0, UNTIL_CLEARED))
        pairs = [r.ab for r in _adapter(faults=faults).records() if r.ab]
        self.assertTrue(all(p["BASE"] is None and p["on"]["FLOOR_3"] is None for p in pairs))


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="strata-ab-live-")
        self.pipeline = Pipeline(AppConfig(trial_root=self.root))
        self.pipeline.start()
        time.sleep(0.8)

    def tearDown(self):
        self.pipeline.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_pairs_stop_when_paused_and_when_stopped(self):
        cursor, pairs = self.pipeline.ab_since(0)
        self.assertGreater(len(pairs), 10)
        times = [p["t"] for p in pairs]
        self.assertEqual(times, sorted(set(times)), "strictly forward, no repeats")

        self.pipeline.set_paused(True)
        time.sleep(0.2)
        cursor, _ = self.pipeline.ab_since(cursor)
        time.sleep(0.8)
        _, during = self.pipeline.ab_since(cursor)
        self.assertEqual(during, [], "nothing moves while the source is paused")

        self.pipeline.set_paused(False)
        time.sleep(0.5)
        cursor, after = self.pipeline.ab_since(cursor)
        self.assertTrue(after)
        self.assertLess(after[0]["t"] - times[-1], 1500)

        self.pipeline.stop()
        cursor, _ = self.pipeline.ab_since(cursor)
        time.sleep(0.5)
        self.assertEqual(self.pipeline.ab_since(cursor)[1], [],
                         "a stopped source produces no OFF/ON either")

    def test_model_only_in_simulation(self):
        self.assertIsNotNone(self.pipeline.status()["ab_model"])
        self.pipeline.config.source_mode = "live"
        self.assertIsNone(self.pipeline.ab_model())
        self.pipeline.config.source_mode = "simulated"


if __name__ == "__main__":
    unittest.main()
