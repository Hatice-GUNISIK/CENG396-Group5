"""V16, V17 - recording, export, reload and failure visibility."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from app.config import AppConfig
from app.model import Event, Sample
from app.pipeline import Pipeline
from app.recorder import (
    RecorderError, TrialRecorder, export_trial, read_measurements, samples_to_csv,
)

try:
    from jsonschema import Draft202012Validator
except ImportError:  # the app itself never requires it
    Draft202012Validator = None

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"

BASE = dict(
    source="cv_sim", trial_id="t1", channel="BASE", origin="synthetic",
    timing_basis="synthetic", quantity="displacement",
    reference_frame="fixed_support_trial_zero", confidence=0.9,
    clock_map_id="sim_identity", synchronized=True,
)


def sample(sequence, t_ms, value, valid=True, reason="ok"):
    return Sample(**BASE, sequence=sequence, source_t_ms=float(t_ms),
                  trial_t_ms=float(t_ms), value=value, valid=valid,
                  reason=reason).validate()


def invalid_sample(sequence, t_ms):
    data = {**BASE, "confidence": 0}
    return Sample(**data, sequence=sequence, source_t_ms=float(t_ms),
                  trial_t_ms=float(t_ms), value=None, valid=False,
                  reason="missing").validate()


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="strata-trials-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_v16_export_and_reload_preserves_everything(self):
        recorder = TrialRecorder(self.root, "demo 01", origin="synthetic",
                                 control_mode="OFF")
        recorder.record_raw("cv_sim", {"type": "measurement", "frame_id": 0}, 10.0)
        recorder.record_sample(sample(0, 0, 3.5))
        recorder.record_sample(invalid_sample(1, 100))
        recorder.record_sample(sample(2, 200, 0.0))
        recorder.record_event(
            Event(source="cv_sim", trial_id=recorder.trial_id, kind="marker_lost",
                  severity="warning", reason="threshold reached",
                  source_t_ms=100.0).validate()
        )
        summary = recorder.close(metrics=[{"channel": "BASE", "unit": "mm",
                                           "peak_abs": 3.5, "rms": 2.0,
                                           "rms_available": True, "coverage": 1.0,
                                           "valid_count": 2, "invalid_count": 1,
                                           "source": "cv_sim"}])
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["duration_ms"], 200.0)
        self.assertEqual(summary["trial_id"], "demo-01")

        records = read_measurements(recorder.directory)
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["value"], 3.5)
        self.assertIsNone(records[1]["value"])
        self.assertFalse(records[1]["valid"])
        self.assertEqual(records[2]["value"], 0.0, "a valid zero survives the round trip")
        self.assertTrue(records[2]["valid"])
        for record in records:
            self.assertEqual(record["unit"], "mm")
            self.assertEqual(record["reference_frame"], "fixed_support_trial_zero")
            self.assertEqual(record["origin"], "synthetic")
            self.assertTrue(record["synchronized"])
            restored = Sample.from_record(record)
            self.assertEqual(restored.channel, "BASE")

        result = export_trial(recorder.directory)
        csv_text = Path(result["csv"]).read_text(encoding="utf-8")
        self.assertIn("trial_id,source,channel", csv_text)
        lines = [line for line in csv_text.splitlines() if line.strip()]
        self.assertEqual(len(lines), 4)
        self.assertIn(",,", lines[2], "a missing value stays empty, never zero")
        report = Path(result["report"]).read_text(encoding="utf-8")
        self.assertIn("not live measurement", report)
        self.assertIn("3.500", report)

    def test_unique_directory_prevents_overwrite(self):
        TrialRecorder(self.root, "same", origin="synthetic")
        with self.assertRaises(RecorderError):
            TrialRecorder(self.root, "same", origin="synthetic")

    def test_v17_unwritable_output_marks_the_trial_incomplete(self):
        recorder = TrialRecorder(self.root, "unwritable", origin="synthetic")
        recorder.record_sample(sample(0, 0, 1.0))
        # Make the measurement log impossible to reopen, the way a full disk or a
        # revoked permission would. Visualization may continue; the trial must not
        # be presented as a clean record.
        for handle in recorder._streams.values():
            handle.close()
        recorder._streams.clear()
        target = recorder.directory / "measurements.jsonl"
        target.unlink()
        target.mkdir()
        recorder.record_sample(sample(1, 100, 2.0))
        self.assertFalse(recorder.complete)
        self.assertTrue(any("measurements.jsonl" in f for f in recorder.failures))
        summary = recorder.close()
        self.assertFalse(summary["complete"])
        self.assertTrue(summary["failures"])

    def test_close_is_idempotent(self):
        recorder = TrialRecorder(self.root, "idem", origin="synthetic")
        recorder.record_sample(sample(0, 0, 1.0))
        first = recorder.close(stop_reason="first")
        second = recorder.close(stop_reason="second")
        self.assertTrue(first["complete"])
        self.assertEqual(second["stop_reason"], "second")

    def test_replay_trial_keeps_recorded_origin(self):
        recorder = TrialRecorder(self.root, "replayed", origin="replay",
                                 recorded_origin="synthetic")
        summary = recorder.close()
        self.assertEqual(summary["origin"], "replay")
        self.assertEqual(summary["recorded_origin"], "synthetic")

    def test_control_mode_defaults_to_unknown_not_off(self):
        recorder = TrialRecorder(self.root, "nomode", origin="synthetic")
        metadata = json.loads((recorder.directory / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["control_mode"], "UNKNOWN")
        recorder.close()

    def test_csv_escaping(self):
        text = samples_to_csv([{
            "trial_id": "t,1", "source": 'cv"sim', "channel": "BASE", "sequence": 0,
            "source_t_ms": 0, "trial_t_ms": None, "synchronized": False,
            "clock_map_id": None, "timing_basis": "synthetic", "quantity": "displacement",
            "unit": "mm", "reference_frame": "fixed", "value": None, "valid": False,
            "confidence": None, "reason": "missing", "origin": "synthetic",
            "recorded_origin": None,
        }])
        self.assertIn('"t,1"', text)
        self.assertIn('"cv""sim"', text)

    @unittest.skipIf(Draft202012Validator is None, "jsonschema not installed")
    def test_recorded_output_matches_the_published_schemas(self):
        sample_schema = json.loads((CONTRACTS / "normalized-sample.schema.json").read_text())
        event_schema = json.loads((CONTRACTS / "event.schema.json").read_text())
        recorder = TrialRecorder(self.root, "schema", origin="synthetic")
        recorder.record_sample(sample(0, 0, 1.25))
        recorder.record_sample(invalid_sample(1, 100))
        recorder.record_event(
            Event(source="m4", trial_id=recorder.trial_id, kind="trial_start",
                  severity="info", reason="started").validate()
        )
        recorder.close()
        validator = Draft202012Validator(sample_schema)
        for record in read_measurements(recorder.directory):
            validator.validate(record)
        event_validator = Draft202012Validator(event_schema)
        for line in (recorder.directory / "events.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                if record.get("kind") != "record_rejected":
                    event_validator.validate(record)


class TrialLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="strata-lifecycle-"))
        self.pipeline = Pipeline(AppConfig(trial_root=str(self.root)))

    def tearDown(self):
        self.pipeline.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_double_start_is_refused(self):
        self.pipeline.start_trial(trial_id="one")
        with self.assertRaises(RecorderError):
            self.pipeline.start_trial(trial_id="two")
        self.pipeline.stop_trial()

    def test_stop_without_start_is_refused(self):
        with self.assertRaises(RecorderError):
            self.pipeline.stop_trial()

    def test_trial_records_the_simulated_control_mode(self):
        self.pipeline.start_trial(trial_id="modetest")
        summary = self.pipeline.stop_trial()
        self.assertEqual(summary["control_mode"], "ON")
        self.assertEqual(summary["origin"], "simulated")


if __name__ == "__main__":
    unittest.main()
