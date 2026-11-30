"""V01 - schema, null, finite values and units."""

import unittest

from app.model import Event, RecordRejected, Sample

BASE = dict(
    source="cv_sim", trial_id="t1", sequence=0, channel="BASE", origin="synthetic",
    source_t_ms=0.0, timing_basis="synthetic", quantity="displacement",
    reference_frame="fixed_support_trial_zero", value=1.5, valid=True, reason="ok",
    confidence=0.9, trial_t_ms=0.0, clock_map_id="sim_identity", synchronized=True,
)


def sample(**overrides):
    return Sample(**{**BASE, **overrides})


class ValidationTests(unittest.TestCase):
    def test_valid_sample_round_trips(self):
        record = sample().validate().to_record()
        self.assertEqual(record["unit"], "mm")
        self.assertEqual(Sample.from_record(record).value, 1.5)

    def test_zero_is_a_measurement_not_missing(self):
        restored = Sample.from_record(sample(value=0.0).validate().to_record())
        self.assertEqual(restored.value, 0.0)
        self.assertTrue(restored.valid)
        self.assertIsNotNone(restored.value)

    def test_non_finite_value_is_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(RecordRejected):
                sample(value=bad).validate()

    def test_valid_sample_cannot_be_null(self):
        with self.assertRaises(RecordRejected):
            sample(value=None).validate()

    def test_invalid_sample_must_be_null_with_zero_confidence(self):
        sample(value=None, valid=False, confidence=0, reason="missing").validate()
        with self.assertRaises(RecordRejected):
            sample(value=3.0, valid=False, confidence=0, reason="missing").validate()
        with self.assertRaises(RecordRejected):
            sample(value=None, valid=False, confidence=0.8, reason="missing").validate()

    def test_unit_must_match_quantity(self):
        record = sample().validate().to_record()
        record["unit"] = "m/s2"
        with self.assertRaises(RecordRejected):
            Sample.from_record(record)

    def test_unsynchronized_sample_carries_no_trial_time(self):
        sample(synchronized=False, trial_t_ms=None, clock_map_id=None).validate()
        with self.assertRaises(RecordRejected):
            sample(synchronized=False, trial_t_ms=12.0, clock_map_id=None).validate()
        with self.assertRaises(RecordRejected):
            sample(synchronized=True, trial_t_ms=None).validate()

    def test_replay_must_declare_recorded_origin(self):
        with self.assertRaises(RecordRejected):
            sample(origin="replay").validate()
        replayed = sample().validate().as_replay()
        self.assertEqual(replayed.origin, "replay")
        self.assertEqual(replayed.recorded_origin, "synthetic")
        replayed.validate()

    def test_boolean_is_not_a_measurement(self):
        with self.assertRaises(RecordRejected):
            sample(value=True).validate()

    def test_malformed_records_are_rejected(self):
        for bad in ([], {"type": "measurement"}, {"type": "sample", "schema_version": 2}):
            with self.assertRaises(RecordRejected):
                Sample.from_record(bad)

    def test_event_validation(self):
        Event(source="m4", trial_id="t1", kind="trial_start", severity="info",
              reason="started").validate()
        with self.assertRaises(RecordRejected):
            Event(source="m4", trial_id="t1", kind="nope", severity="info",
                  reason="x").validate()


if __name__ == "__main__":
    unittest.main()
