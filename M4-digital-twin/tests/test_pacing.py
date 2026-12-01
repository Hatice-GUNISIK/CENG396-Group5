"""Pause / resume of the mock simulation and replay, and safe source changes."""

import shutil
import tempfile
import time
import unittest

from app.config import AppConfig, ConfigError
from app.pacing import PlaybackClock
from app.pipeline import Pipeline


class FakeTime:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class PlaybackClockTests(unittest.TestCase):
    def test_time_stands_still_while_paused(self):
        fake = FakeTime()
        clock = PlaybackClock(monotonic=fake)
        fake.now += 2.0
        self.assertAlmostEqual(clock.elapsed_s(), 2.0)
        self.assertTrue(clock.pause())
        fake.now += 30.0
        self.assertAlmostEqual(clock.elapsed_s(), 2.0, msg="a pause must not advance time")
        self.assertTrue(clock.resume())
        fake.now += 1.0
        self.assertAlmostEqual(clock.elapsed_s(), 3.0, msg="resume continues, no jump")

    def test_pause_and_resume_are_idempotent(self):
        clock = PlaybackClock()
        self.assertFalse(clock.resume())
        self.assertTrue(clock.pause())
        self.assertFalse(clock.pause())
        self.assertTrue(clock.paused)
        self.assertTrue(clock.resume())
        self.assertFalse(clock.paused)

    def test_wait_until_honours_stop_while_paused(self):
        clock = PlaybackClock()
        clock.pause()
        started = time.monotonic()
        stop_at = started + 0.3
        self.assertFalse(clock.wait_until(0.05, lambda: time.monotonic() > stop_at))
        self.assertLess(time.monotonic() - started, 1.0)


class PipelinePauseTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="strata-pause-")
        self.pipeline = Pipeline(AppConfig(trial_root=self.root, simulated_waveform="sine"))
        self.pipeline.start()
        time.sleep(1.0)

    def tearDown(self):
        self.pipeline.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def _base_times(self):
        return [p["t_ms"] for p in self.pipeline.buffers.get("cv_sim", "BASE").points]

    def test_pause_freezes_the_source_and_resume_continues_without_a_jump(self):
        state = self.pipeline.set_paused(True)
        self.assertTrue(state["paused"])
        time.sleep(0.2)                      # let an in-flight tick land
        frozen = self._base_times()
        time.sleep(1.2)
        self.assertEqual(self._base_times(), frozen, "nothing is produced while paused")

        health = {h["source"]: h["state"] for h in self.pipeline.health_snapshot()}
        self.assertEqual(health["cv_sim"], "live",
                         "a deliberate pause is not a stale stream")

        self.pipeline.set_paused(False)
        time.sleep(0.6)
        times = self._base_times()
        self.assertGreater(len(times), len(frozen))
        resumed = times[len(frozen)]
        self.assertLess(resumed - frozen[-1], 100.0,
                        "the waveform continues from where it stopped")
        kinds = [e["kind"] for e in self.pipeline.events]
        self.assertIn("playback_paused", kinds)
        self.assertIn("playback_resumed", kinds)

    def test_live_mode_cannot_be_paused(self):
        self.pipeline.config.source_mode = "live"
        with self.assertRaises(ValueError):
            self.pipeline.set_paused(True)
        self.pipeline.config.source_mode = "simulated"

    def test_rejected_setting_leaves_the_running_source_alone(self):
        for bad in ({"mock_control_gain": 2.0}, {"mock_control_latency_ms": -5.0},
                    {"simulated_frequency_hz": 0.0}, {"simulated_base_amplitude_mm": 90.0}):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    self.pipeline.restart(**bad)
                self.assertEqual(self.pipeline.config.mock_control_gain, 0.85)
                self.assertTrue(self.pipeline._thread and self.pipeline._thread.is_alive(),
                                "a refused value must not halt the simulation")

    def test_accepted_settings_take_effect(self):
        self.pipeline.restart(simulated_base_amplitude_mm=5.0, simulated_frequency_hz=1.2,
                              mock_control_gain=0.6, mock_control_latency_ms=80.0)
        sim = self.pipeline.status()["simulation"]
        self.assertEqual((sim["amplitude_mm"], sim["frequency_hz"]), (5.0, 1.2))
        self.assertEqual((sim["control_gain"], sim["control_latency_ms"]), (0.6, 80.0))
        adapter = self.pipeline._adapter
        self.assertEqual((adapter.control_gain, adapter.control_latency_ms), (0.6, 80.0))

    def test_restart_keeps_a_pause_and_resumes_cleanly(self):
        self.pipeline.set_paused(True)
        self.pipeline.restart(simulated_base_amplitude_mm=4.0)
        self.assertTrue(self.pipeline.playback_state()["paused"],
                        "changing a setting does not start a paused run")
        self.pipeline.set_paused(False)
        time.sleep(0.5)
        self.assertTrue(self._base_times())


if __name__ == "__main__":
    unittest.main()


class StartPausedTests(unittest.TestCase):
    """The dashboard waits for the operator before the first run moves."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="strata-start-")
        self.pipeline = Pipeline(AppConfig(trial_root=self.root, start_paused=True))

    def tearDown(self):
        self.pipeline.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def _count(self):
        buffer = self.pipeline.buffers.get("cv_sim", "BASE")
        return len(buffer.points) if buffer else 0

    def test_nothing_moves_until_the_operator_starts(self):
        self.pipeline.start()
        time.sleep(0.8)
        self.assertEqual(self._count(), 0)
        self.assertTrue(self.pipeline.playback_state()["paused"])
        self.pipeline.set_paused(False)
        time.sleep(0.8)
        self.assertGreater(self._count(), 0)

    def test_reset_goes_back_to_zero_and_waits(self):
        self.pipeline.start()
        self.pipeline.set_paused(False)
        time.sleep(0.6)
        self.assertGreater(self._count(), 0)
        run = self.pipeline.run_id
        self.pipeline.reset()
        self.assertEqual(self.pipeline.run_id, run + 1)
        time.sleep(0.6)
        self.assertEqual(self._count(), 0, "a reset run waits at t = 0")
        self.assertTrue(self.pipeline.playback_state()["paused"])
        self.pipeline.set_paused(False)
        time.sleep(0.6)
        self.assertGreater(self._count(), 0)

    def test_live_cannot_be_reset(self):
        self.pipeline.config.source_mode = "live"
        with self.assertRaises(ValueError):
            self.pipeline.reset()

    def test_settings_change_keeps_the_waiting_state(self):
        self.pipeline.start()
        self.pipeline.restart(simulated_base_amplitude_mm=5.0)
        time.sleep(0.6)
        self.assertEqual(self._count(), 0, "still waiting after a settings change")
        self.pipeline.set_paused(False)
        self.pipeline.restart(simulated_base_amplitude_mm=6.0)
        time.sleep(0.6)
        self.assertGreater(self._count(), 0, "a running simulation keeps running")

    def test_live_mode_never_waits(self):
        self.pipeline.config.source_mode = "live"
        self.assertFalse(self.pipeline.pausable)
        self.pipeline.config.source_mode = "simulated"
