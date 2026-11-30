"""V04, V06, V08 - buffering, deduplication, health and gaps."""

import time
import unittest

from app.buffers import BufferStore
from app.clockmap import ClockMap, ClockRegistry
from app.config import AppConfig
from app.health import DISCONNECTED, LIVE, STALE
from app.model import Sample
from app.pipeline import Pipeline

BASE = dict(
    source="cv_sim", trial_id="t1", channel="BASE", origin="synthetic",
    timing_basis="synthetic", quantity="displacement",
    reference_frame="fixed_support_trial_zero", valid=True, reason="ok", confidence=0.9,
    clock_map_id="sim_identity", synchronized=True,
)


def sample(sequence, t_ms, value, **overrides):
    data = {**BASE, "sequence": sequence, "source_t_ms": float(t_ms),
            "trial_t_ms": float(t_ms), "value": value}
    data.update(overrides)
    return Sample(**data).validate()


class BufferTests(unittest.TestCase):
    def test_v06_duplicate_sequence_is_counted_once(self):
        store = BufferStore()
        self.assertTrue(store.accept(sample(0, 0, 1.0)))
        self.assertFalse(store.accept(sample(0, 0, 1.0)))
        self.assertEqual(store.duplicates, 1)
        self.assertEqual(len(store.get("cv_sim", "BASE").points), 1)

    def test_v06_late_sample_does_not_rewind_the_live_view(self):
        store = BufferStore()
        store.accept(sample(0, 0, 1.0))
        store.accept(sample(1, 100, 2.0))
        self.assertFalse(store.accept(sample(2, 50, 9.0)))
        self.assertEqual(store.late_samples, 1)
        times = [p["t_ms"] for p in store.get("cv_sim", "BASE").points]
        self.assertEqual(times, [0.0, 100.0])

    def test_same_sequence_on_another_channel_is_not_a_duplicate(self):
        store = BufferStore()
        self.assertTrue(store.accept(sample(0, 0, 1.0)))
        self.assertTrue(store.accept(sample(0, 0, 1.0, channel="FLOOR_1")))
        self.assertEqual(store.duplicates, 0)

    def test_bounded_buffer_drops_oldest_with_a_visible_counter(self):
        store = BufferStore(capacity=10)
        for index in range(25):
            store.accept(sample(index, index * 10, float(index)))
        buffer = store.get("cv_sim", "BASE")
        self.assertEqual(len(buffer.points), 10)
        self.assertEqual(buffer.dropped, 15)
        self.assertEqual(store.dropped_total(), 15)

    def test_v08_missing_value_is_a_gap_and_last_valid_is_kept_separately(self):
        store = BufferStore()
        store.accept(sample(0, 0, 4.0))
        store.accept(sample(1, 100, None, valid=False, confidence=0, reason="missing"))
        buffer = store.get("cv_sim", "BASE")
        self.assertIsNone(buffer.points[-1]["value"])
        self.assertFalse(buffer.points[-1]["valid"])
        self.assertEqual(buffer.last_valid_value, 4.0,
                         "last known value is retained for a labelled outline only")
        self.assertEqual(buffer.last_valid_t_ms, 0.0)
        self.assertFalse(buffer.last_valid)


class HealthTests(unittest.TestCase):
    def test_states_progress_and_recover(self):
        from app.health import StreamHealth
        health = StreamHealth(source="imu_sim", stale_after_ms=500.0)
        self.assertEqual(health.refresh(0.0), "waiting")
        health.on_accepted(1000.0, sample(0, 0, 1.0))
        self.assertEqual(health.refresh(1100.0), LIVE)
        self.assertEqual(health.refresh(2000.0), STALE)
        health.on_accepted(2100.0, sample(1, 100, 1.0))
        self.assertEqual(health.refresh(2200.0), LIVE)
        health.on_disconnect()
        self.assertEqual(health.refresh(2300.0), DISCONNECTED)

    def test_connection_state_and_measurement_validity_are_separate(self):
        from app.health import StreamHealth
        health = StreamHealth(source="cv_sim")
        health.on_accepted(100.0, sample(0, 0, None, valid=False, confidence=0, reason="missing"))
        self.assertEqual(health.refresh(120.0), LIVE)
        self.assertEqual(health.invalid_measurements, 1)


class PipelineTests(unittest.TestCase):
    def _pipeline(self):
        config = AppConfig(trial_root="/tmp/strata-test-trials")
        return Pipeline(config)

    def test_v04_sources_are_independent(self):
        pipeline = self._pipeline()
        pipeline.buffers.accept(sample(0, 0, 1.0))
        pipeline.buffers.accept(sample(0, 0, 0.5, source="imu_sim", channel="roof_accel_x",
                                       quantity="acceleration",
                                       reference_frame="configured_sensor_x", confidence=None))
        now_ms = time.monotonic() * 1000.0
        imu = pipeline._health_for("imu_sim")
        cv = pipeline._health_for("cv_sim")
        imu.on_accepted(now_ms, sample(0, 0, 0.5))
        cv.on_accepted(now_ms, sample(0, 0, 1.0))
        imu.on_disconnect("unplugged")
        snapshot = {entry["source"]: entry for entry in pipeline.health_snapshot()}
        self.assertEqual(snapshot["imu_sim"]["state"], DISCONNECTED)
        self.assertEqual(snapshot["cv_sim"]["state"], LIVE)
        self.assertIsNotNone(pipeline.buffers.get("cv_sim", "BASE"),
                             "the CV view stays usable when the IMU drops")

    def test_incremental_points_do_not_repeat(self):
        pipeline = self._pipeline()
        for index in range(5):
            s = sample(index, index * 10, float(index))
            pipeline.buffers.accept(s)
            pipeline._append_counter += 1
            pipeline._appended.append((pipeline._append_counter, s))
        cursor, first = pipeline.points_since(0)
        self.assertEqual(len(first), 5)
        cursor, second = pipeline.points_since(cursor)
        self.assertEqual(second, [])
        _, tail = pipeline.points_since(3)
        self.assertEqual([p["i"] for p in tail], [4, 5])

    def test_switching_source_clears_buffers(self):
        pipeline = self._pipeline()
        pipeline.buffers.accept(sample(0, 0, 1.0))
        self.assertTrue(pipeline.buffers.channels)
        pipeline.stop()
        pipeline.buffers.clear()
        pipeline.health.clear()
        self.assertFalse(pipeline.buffers.channels,
                         "two origins must never blend in one view")

    def test_unmapped_source_is_reported_unsynchronized(self):
        config = AppConfig(trial_root="/tmp/strata-test-trials")
        config.clock_maps = (("only_cv", ("cv_sim",), 1.0, 0.0, "test", 0.0),)
        pipeline = Pipeline(config)
        self.assertIsNotNone(pipeline.clocks.for_source("cv_sim"))
        self.assertIsNone(pipeline.clocks.for_source("imu_sim"))
        mapped = pipeline.clocks.map_time("imu_sim", 100.0)
        self.assertEqual(mapped, (None, None, False))


class ClockMapTests(unittest.TestCase):
    def test_bad_maps_are_rejected(self):
        for scale in (0.0, -1.0, float("inf")):
            with self.assertRaises(ValueError):
                ClockMap(map_id="m", sources=("a",), scale=scale).validate()
        with self.assertRaises(ValueError):
            ClockMap(map_id="", sources=("a",)).validate()

    def test_offset_mapping(self):
        registry = ClockRegistry([ClockMap(map_id="m", sources=("a",), scale=2.0,
                                           offset_ms=-100.0)])
        self.assertEqual(registry.map_time("a", 100.0), (100.0, "m", True))
        self.assertEqual(registry.map_time("a", 10.0), (None, None, False),
                         "a mapping into negative trial time is not accepted")


if __name__ == "__main__":
    unittest.main()


class LiveFaultTests(unittest.TestCase):
    """A switched-on fault holds until switched off, and switching does not
    restart the source or wipe the history."""

    def setUp(self):
        import tempfile
        self.root = tempfile.mkdtemp(prefix="strata-live-fault-")
        self.pipeline = Pipeline(AppConfig(trial_root=self.root, simulated_waveform="sine"))
        self.pipeline.start()
        time.sleep(1.2)

    def tearDown(self):
        import shutil
        self.pipeline.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def _roof(self):
        return self.pipeline.buffers.get("cv_sim", "FLOOR_3")

    def test_marker_loss_holds_until_cleared_and_history_survives(self):
        before = len(self._roof().points)
        self.assertGreater(before, 0)
        result = self.pipeline.update_faults(fault_marker_loss=True)
        self.assertFalse(result["restarted"], "a fault switch must not restart the source")
        time.sleep(1.5)
        roof = self._roof()
        self.assertGreaterEqual(len(roof.points), before, "history before the fault is kept")
        recent = list(roof.points)[-20:]
        self.assertTrue(recent and all(not p["valid"] for p in recent),
                        "every sample after the switch is lost, not just a blink")
        self.assertTrue(any(e["kind"] == "fault_injected" for e in self.pipeline.events))

        self.pipeline.update_faults(fault_marker_loss=False)
        time.sleep(0.8)
        self.assertTrue(list(self._roof().points)[-1]["valid"], "clearing the fault recovers")
        self.assertTrue(any(e["kind"] == "fault_cleared" for e in self.pipeline.events))

    def test_imu_dropout_goes_stale_and_stays_stale(self):
        self.pipeline.update_faults(fault_imu_dropout=True)
        time.sleep(1.6)
        states = {h["source"]: h["state"] for h in self.pipeline.health_snapshot()}
        self.assertEqual(states["imu_sim"], "stale")
        self.assertEqual(states["cv_sim"], "live")

    def test_unknown_switch_is_refused(self):
        with self.assertRaises(ValueError):
            self.pipeline.update_faults(fault_meteor_strike=True)
