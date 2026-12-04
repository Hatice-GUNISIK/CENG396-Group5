"""V02, V03, V05, V07, V20 - normalization of producer records."""

import json
import unittest
from pathlib import Path

from app.adapters import CvRecordAdapter, JsonlReplayAdapter, SyntheticAdapter
from app.clockmap import ClockMap, ClockRegistry
from app.model import RecordRejected

ROOT = Path(__file__).resolve().parents[1]
CV_FIXTURE = ROOT / "examples" / "cv_mock.jsonl"
NORMALIZED_FIXTURE = ROOT / "examples" / "normalized_mock.jsonl"


def registry(sources=("cv_mock", "cv_sim", "imu_sim", "m1_sim"), scale=1.0, offset=0.0):
    return ClockRegistry([ClockMap(map_id="test_map", sources=tuple(sources),
                                   scale=scale, offset_ms=offset, method="test")])


def cv_record(markers, frame_id=0, t_ms=0.0, status="ok", events=None, source="cv_mock"):
    return {
        "type": "measurement", "schema_version": 1, "source": source,
        "trial_id": "t1", "frame_id": frame_id, "t_ms": t_ms,
        "timing_basis": "synthetic", "status": status,
        "markers": markers, "events": events or [],
    }


def marker(name, marker_id, x_mm, valid=True, confidence=0.95, reason="ok"):
    return {"name": name, "id": marker_id, "x_mm": x_mm, "confidence": confidence,
            "valid": valid, "reason": reason}


ALL_MARKERS = lambda x: [
    marker("BASE", 10, x), marker("FLOOR_1", 21, x),
    marker("FLOOR_2", 22, x), marker("FLOOR_3", 23, x),
]


class CvAdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter = CvRecordAdapter(registry())

    def test_v07_signed_values_survive_normalization(self):
        for value in (-10.0, 0.0, 10.0):
            result = self.adapter.normalize(cv_record(ALL_MARKERS(value)))
            self.assertEqual(len(result.samples), 4)
            for sample in result.samples:
                self.assertEqual(sample.value, value)
                self.assertEqual(sample.unit, "mm")
                self.assertEqual(sample.reference_frame, "fixed_support_trial_zero")
                self.assertTrue(sample.valid)

    def test_v02_fixture_loss_and_recovery(self):
        records = [json.loads(line) for line in CV_FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(records), 6)
        floor3 = {}
        lost, recovered = [], []
        for record in records:
            result = self.adapter.normalize(record)
            for sample in result.samples:
                if sample.channel == "FLOOR_3":
                    floor3[record["frame_id"]] = sample
            for event in result.events:
                if event.kind == "marker_lost":
                    lost.append(record["frame_id"])
                if event.kind == "marker_recovered":
                    recovered.append(record["frame_id"])
        for frame in (2, 3, 4):
            self.assertFalse(floor3[frame].valid, f"frame {frame} should be invalid")
            self.assertIsNone(floor3[frame].value, "a lost marker is never zero-substituted")
        for frame in (0, 1, 5):
            self.assertTrue(floor3[frame].valid)
        self.assertEqual(lost, [4], "exactly one marker_lost, at the threshold frame")
        self.assertEqual(recovered, [5])

    def test_v03_reference_loss_invalidates_every_cv_channel(self):
        result = self.adapter.normalize(cv_record(ALL_MARKERS(4.0), status="reference_lost"))
        self.assertEqual(len(result.samples), 4)
        for sample in result.samples:
            self.assertFalse(sample.valid)
            self.assertIsNone(sample.value)
            self.assertEqual(sample.reason, "reference_lost")
        self.assertTrue(any(e.kind == "source_state" and e.severity == "error"
                            for e in result.events))

    def test_v05_clock_mapping_and_unmapped_streams(self):
        mapped = CvRecordAdapter(registry(scale=1.0, offset=250.0))
        result = mapped.normalize(cv_record(ALL_MARKERS(1.0), t_ms=1000.0))
        self.assertTrue(all(s.synchronized for s in result.samples))
        self.assertTrue(all(s.trial_t_ms == 1250.0 for s in result.samples))

        unmapped = CvRecordAdapter(ClockRegistry())
        result = unmapped.normalize(cv_record(ALL_MARKERS(1.0), t_ms=1000.0))
        for sample in result.samples:
            self.assertFalse(sample.synchronized)
            self.assertIsNone(sample.trial_t_ms)
            self.assertIsNone(sample.clock_map_id)

    def test_malformed_and_unconfigured_records(self):
        with self.assertRaises(RecordRejected):
            self.adapter.normalize({"type": "status"})
        with self.assertRaises(RecordRejected):
            self.adapter.normalize(cv_record(ALL_MARKERS(1.0), t_ms=float("nan")))
        with self.assertRaises(RecordRejected):
            self.adapter.normalize(cv_record([]))
        extra = self.adapter.normalize(cv_record(ALL_MARKERS(1.0) + [marker("FLOOR_9", 29, 1.0)]))
        self.assertTrue(any("unconfigured marker" in r for r in extra.rejected))
        missing = self.adapter.normalize(cv_record([marker("BASE", 10, 1.0)]))
        self.assertEqual(len(missing.rejected), 3)

    def test_duplicate_marker_in_one_frame_is_rejected(self):
        result = self.adapter.normalize(cv_record(ALL_MARKERS(1.0) + [marker("BASE", 10, 9.0)]))
        self.assertTrue(any("duplicate marker" in r for r in result.rejected))
        self.assertEqual(len([s for s in result.samples if s.channel == "BASE"]), 1)


class ReplayAdapterTests(unittest.TestCase):
    def test_replay_preserves_original_provenance(self):
        adapter = JsonlReplayAdapter(registry(("cv_mock",)), NORMALIZED_FIXTURE,
                                     paced=False, recorded_origin="synthetic")
        samples = [s for record in adapter.records() for s in record.samples]
        self.assertEqual(len(samples), 30)
        for sample in samples:
            self.assertEqual(sample.origin, "replay")
            self.assertEqual(sample.recorded_origin, "synthetic",
                             "a replayed synthetic recording must never look measured")

    def test_v20_replay_is_speed_independent(self):
        def times(speed):
            adapter = JsonlReplayAdapter(registry(("cv_mock",)), NORMALIZED_FIXTURE,
                                         paced=False, speed=speed)
            return [(s.source_t_ms, s.value) for r in adapter.records() for s in r.samples]
        self.assertEqual(times(1.0), times(4.0),
                         "wall-time pacing must not change source timestamps or values")

    def test_cv_fixture_replays_through_the_cv_path(self):
        adapter = JsonlReplayAdapter(registry(("cv_mock",)), CV_FIXTURE, paced=False)
        records = list(adapter.records())
        self.assertEqual(len(records), 6)
        self.assertEqual(sum(len(r.samples) for r in records), 24)

    def test_bad_lines_are_reported_not_fatal(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as handle:
            handle.write('{"type":"sample"\n')
            handle.write('{"type":"nonsense"}\n')
            handle.write(NORMALIZED_FIXTURE.read_text(encoding="utf-8").splitlines()[0] + "\n")
            path = handle.name
        adapter = JsonlReplayAdapter(registry(("cv_mock",)), path, paced=False)
        records = list(adapter.records())
        self.assertEqual(len(adapter.rejected_lines), 2)
        self.assertEqual(sum(len(r.samples) for r in records), 1)


class SyntheticAdapterTests(unittest.TestCase):
    def test_generator_is_deterministic_and_labelled_synthetic(self):
        def run():
            adapter = SyntheticAdapter(registry(), paced=False, duration_ms=1000.0)
            return [(s.source, s.channel, s.source_t_ms, s.value)
                    for r in adapter.records() for s in r.samples]
        first, second = run(), run()
        self.assertEqual(first, second)
        adapter = SyntheticAdapter(registry(), paced=False, duration_ms=200.0)
        for record in adapter.records():
            for sample in record.samples:
                self.assertEqual(sample.origin, "synthetic")

    def test_stage_counter_motion_and_derived_absolute(self):
        adapter = SyntheticAdapter(registry(), control_on=True, control_gain=1.0,
                                   control_latency_ms=0.0,
                                   base_amplitude_mm=5.0, paced=False)
        t_s = 0.3
        base = adapter.base_mm(t_s)
        relative = adapter.stage_relative_mm(t_s)
        self.assertAlmostEqual(base + relative, adapter.stage_absolute_mm(t_s))
        self.assertAlmostEqual(adapter.stage_absolute_mm(t_s), 0.0, places=9,
                               msg="xs = xb + xr must be driven toward zero at unit gain")

    def test_a_late_controller_cancels_imperfectly(self):
        adapter = SyntheticAdapter(registry(), control_on=True, control_gain=1.0,
                                   control_latency_ms=50.0, base_amplitude_mm=5.0,
                                   paced=False)
        self.assertGreater(abs(adapter.stage_absolute_mm(0.3)), 0.1,
                           "with latency, even unit gain leaves residual motion")

    def test_control_off_leaves_the_stage_fixed_relative_to_the_base(self):
        adapter = SyntheticAdapter(registry(), control_on=False, paced=False)
        self.assertEqual(adapter.stage_relative_mm(0.4), 0.0)

    def test_simulated_loss_window_produces_invalid_floor_3(self):
        adapter = SyntheticAdapter(registry(), paced=False, duration_ms=7000.0,
                                   loss_window_ms=(6000.0, 6600.0))
        invalid = [s for r in adapter.records() for s in r.samples
                   if s.channel == "FLOOR_3" and not s.valid]
        self.assertTrue(invalid)
        for sample in invalid:
            self.assertIsNone(sample.value)
            self.assertTrue(6000.0 <= sample.source_t_ms < 6600.0)


if __name__ == "__main__":
    unittest.main()


class FourImuTests(unittest.TestCase):
    """The mock IMU has one sensor on every independent layer (base, stage /
    floor 1, floor 2, roof), all on one board: one timestamp per reading, the
    record shape proposed to Module 2."""

    def _records(self, **kw):
        from app.adapters.synthetic import SyntheticAdapter, IMU_SOURCE
        from app.config import AppConfig
        adapter = SyntheticAdapter(AppConfig().clock_registry(), paced=False,
                                   duration_ms=3000, loss_window_ms=None, **kw)
        return [r for r in adapter.records() if r.source == IMU_SOURCE]

    def test_every_layer_shares_one_timestamp(self):
        records = self._records()
        self.assertGreater(len(records), 100)
        for record in records[:50]:
            channels = [s.channel for s in record.samples]
            # Floor 1 is fixed to the stage: STAGE covers the "stage / floor 1"
            # layer and the fourth sensor sits on floor 2.
            self.assertEqual(channels, ["base_accel_x", "stage_accel_x",
                                        "floor2_accel_x", "roof_accel_x"])
            self.assertEqual(len({s.source_t_ms for s in record.samples}), 1)
            self.assertEqual([x["id"] for x in record.raw["sensors"]],
                             ["BASE", "STAGE", "FLOOR_2", "FLOOR_3"])

    def test_floor_1_moves_with_the_stage(self):
        from app.adapters.synthetic import SyntheticAdapter
        from app.config import AppConfig
        adapter = SyntheticAdapter(AppConfig().clock_registry(), paced=False, duration_ms=10)
        for t in (0.3, 1.1, 2.7, 5.0):
            self.assertAlmostEqual(adapter.floor_mm(1, t), adapter.stage_absolute_mm(t), places=9)
            self.assertAlmostEqual(adapter.floor_mm(1, t, False),
                                   adapter.stage_absolute_mm(t, False), places=9)

    def test_base_acceleration_matches_the_closed_form(self):
        import math
        from app import waveforms
        records = self._records(waveform=waveforms.get("sine", amplitude_mm=10.0,
                                                       frequency_hz=0.7))
        peak = max(abs(s.value) for r in records for s in r.samples
                   if s.channel == "base_accel_x" and s.value is not None)
        expected = (2 * math.pi * 0.7) ** 2 * 10.0 / 1000.0
        self.assertAlmostEqual(peak, expected, delta=expected * 0.02)

    def test_stabilizer_on_lowers_stage_acceleration(self):
        def rms(control_on):
            values = [s.value for r in self._records(control_on=control_on)
                      for s in r.samples if s.channel == "stage_accel_x"]
            return (sum(v * v for v in values) / len(values)) ** 0.5
        self.assertLess(rms(True), rms(False) * 0.5)

    def test_saturation_is_per_sensor_and_never_zero(self):
        from app.faults import FaultPlan
        records = self._records(faults=FaultPlan(imu_saturation_limit=0.05))
        for record in records:
            for sample in record.samples:
                if not sample.valid:
                    self.assertIsNone(sample.value)
                    self.assertEqual(sample.reason, "saturated")
