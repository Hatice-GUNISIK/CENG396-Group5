"""OFF/ON records: folders, runs, loading and the measured comparison."""

import json
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

from app.config import AppConfig
from app.pipeline import Pipeline
from app.records import RecordError, RecordStore


def _write_run(directory: Path, base_amp: float, roof_amp: float, origin="live",
               mode="UNKNOWN", seconds=4.0, rest_s=0.0):
    """rest_s seconds of stillness, then `seconds` of shaking."""
    import math
    directory.mkdir(parents=True)
    count = 0
    with (directory / "measurements.jsonl").open("w") as out:
        t = 0.0
        while t <= (rest_s + seconds) * 1000:
            shake_t = t - rest_s * 1000
            b = base_amp * math.sin(2 * math.pi * 0.7 * shake_t / 1000) if shake_t >= 0 else 0.0
            for channel, value in (("BASE", b), ("FLOOR_1", b * roof_amp * 0.8),
                                   ("FLOOR_2", b * roof_amp * 0.9), ("FLOOR_3", b * roof_amp)):
                out.write(json.dumps({
                    "schema_version": 1, "type": "sample", "source": "cv", "trial_id": "t",
                    "sequence": count, "channel": channel, "origin": origin,
                    "source_t_ms": t, "timing_basis": "synthetic", "trial_t_ms": t,
                    "clock_map_id": "test", "synchronized": True, "quantity": "displacement",
                    "unit": "mm", "reference_frame": "fixed_support_x", "value": value,
                    "valid": True, "confidence": None, "reason": "ok"}) + "\n")
                count += 1
            t += 1000 / 30
    (directory / "summary.json").write_text(json.dumps({
        "sample_count": count, "duration_ms": (rest_s + seconds) * 1000, "complete": True,
        "origin": origin, "control_mode": mode, "started_utc": "2026-12-01T00:00:00+00:00"}))


class RecordStoreTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="strata-rec-"))
        self.store = RecordStore(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_auto_names_count_up_and_never_overwrite(self):
        self.assertEqual(self.store.create()["id"], "record_001")
        self.assertEqual(self.store.create()["id"], "record_002")
        self.assertEqual(self.store.create(name="table day 1")["id"], "table-day-1")
        with self.assertRaises(RecordError):
            self.store.create(name="table day 1")

    def test_ids_cannot_escape_the_folder(self):
        for bad in ("../x", "a/b", "", ".."):
            with self.assertRaises(RecordError):
                self.store.path(bad)

    def test_measured_reduction_and_matching_input(self):
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4)
        _write_run(self.root / record / "on", 10, 0.42)
        result = self.store.compare(record)
        self.assertTrue(result["available"])
        roof = next(f for f in result["floors"] if f["channel"] == "FLOOR_3")
        self.assertAlmostEqual(roof["change_pct"], -70.0, delta=0.5)
        self.assertEqual(result["warnings"], [])
        self.assertTrue(self.store.read(record)["complete"])

    def test_single_roof_sample_does_not_report_reduction(self):
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4)
        _write_run(self.root / record / "on", 10, 1.4)
        path = self.root / record / "on" / "measurements.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        roof_rows = [row for row in rows if row["channel"] == "FLOOR_3"]
        for row in roof_rows[1:]:
            row.update(value=None, valid=False)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        result = self.store.compare(record)
        roof = next(floor for floor in result["floors"] if floor["channel"] == "FLOOR_3")
        self.assertIsNone(roof["on"]["rms"])
        self.assertIsNone(roof["change_pct"])
        self.assertTrue(any("FLOOR_3 ON: insufficient" in item for item in result["warnings"]))

    def test_repeated_retakes_in_same_second_are_archived(self):
        record = self.store.create()["id"]
        target = self.root / record / "off"
        with patch("app.records.time.strftime", return_value="fixed"):
            for _ in range(2):
                _write_run(target, 10, 1.4)
                self.store.prepare_run(record, "off")
        self.assertEqual(len(list((target.parent / "_discarded").iterdir())), 2)

    def test_different_shaking_is_flagged(self):
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4)
        _write_run(self.root / record / "on", 5, 1.4)
        warnings = " ".join(self.store.compare(record)["warnings"])
        self.assertIn("base input differs", warnings)

    def test_label_against_reported_mode_and_origin(self):
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4, origin="simulated", mode="ON")
        _write_run(self.root / record / "on", 10, 0.4, origin="simulated", mode="ON")
        warnings = " ".join(self.store.compare(record)["warnings"])
        self.assertIn("OFF run: the stabilizer reported ON", warnings)
        self.assertIn("not physical evidence", warnings)

    def test_late_start_and_longer_run_are_cut_to_the_same_shaking(self):
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4, seconds=4.0)
        _write_run(self.root / record / "on", 10, 0.42, seconds=7.0, rest_s=1.5)
        result = self.store.compare(record)
        window = result["window"]
        self.assertAlmostEqual(window["on"]["start_ms"] - window["off"]["start_ms"], 1500, delta=40)
        self.assertAlmostEqual(window["length_ms"], 4000 - window["off"]["start_ms"], delta=40)
        roof = next(f for f in result["floors"] if f["channel"] == "FLOOR_3")
        self.assertAlmostEqual(roof["change_pct"], -70.0, delta=1.0)
        self.assertAlmostEqual(result["base"]["off"]["rms"], result["base"]["on"]["rms"], delta=0.2)
        self.assertEqual(result["warnings"], [])
        start, end = self.store.window(record, "on")
        self.assertAlmostEqual(end - start, window["length_ms"], delta=1)

    def test_a_different_input_wave_is_flagged(self):
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4)
        _write_run(self.root / record / "on", 10, 0.4)
        self.store.set_input(record, "off", {"source": "mock", "waveform": "sine",
                                             "amplitude_mm": 10, "frequency_hz": 0.7})
        self.store.set_input(record, "on", {"source": "mock", "waveform": "sine",
                                            "amplitude_mm": 10, "frequency_hz": 1.2})
        warnings = " ".join(self.store.compare(record)["warnings"])
        self.assertIn("input wave was not the same", warnings)
        self.assertIn("1.2 Hz", warnings)

    def test_replay_plays_only_the_window(self):
        from app.adapters.replay import JsonlReplayAdapter
        from app.clockmap import ClockRegistry
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4, seconds=3.0)
        path = self.root / record / "off" / "measurements.jsonl"
        adapter = JsonlReplayAdapter(ClockRegistry(), path, paced=False,
                                     start_ms=1000, end_ms=2000)
        times = [s.source_t_ms for raw in adapter.records() for s in raw.samples]
        self.assertTrue(times)
        self.assertGreaterEqual(min(times), 1000)
        self.assertLessEqual(max(times), 2000)

    def test_missing_run_is_not_compared(self):
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4)
        result = self.store.compare(record)
        self.assertFalse(result["available"])
        self.assertIn("ON", result["reason"])

    def test_recording_again_keeps_the_old_take(self):
        record = self.store.create()["id"]
        _write_run(self.root / record / "off", 10, 1.4)
        self.store.prepare_run(record, "off")
        self.assertFalse((self.root / record / "off").exists())
        self.assertEqual(len(list((self.root / record / "_discarded").iterdir())), 1)


class PipelineRecordTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="strata-recp-")
        self.pipeline = Pipeline(AppConfig(records_root=self.root, trial_root=self.root + "/t"))
        self.pipeline.start()

    def tearDown(self):
        self.pipeline.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_records_are_made_from_live_data_only(self):
        with self.assertRaises(RecordError):
            self.pipeline.create_record()

    def test_record_runs_load_and_unload(self):
        pipeline = self.pipeline
        pipeline.active_record = pipeline.records.create(origin="simulated")["id"]
        pipeline.set_paused(False)
        for run in ("off", "on"):
            pipeline.start_run(run, allow_mock=True)
            time.sleep(1.0)
            pipeline.stop_run()
        record = pipeline.active_record
        meta = pipeline.records.read(record)
        self.assertTrue(meta["complete"])
        self.assertEqual(meta["inputs"]["off"], meta["inputs"]["on"])
        self.assertIn("sine", meta["input_text"]["off"])
        state = pipeline.load_record(record, "off")
        self.assertEqual(pipeline.config.source_mode, "replay")
        self.assertTrue(pipeline.playback.paused, "a loaded record waits for Space")
        self.assertEqual(state["loaded"]["previous_mode"], "simulated")
        pipeline.set_paused(False)
        pipeline.load_record(record, "on")
        self.assertFalse(pipeline.playback.paused, "switching OFF/ON keeps playing")
        self.assertEqual(pipeline.loaded_record["run"], "on")
        pipeline.unload_record()
        self.assertEqual(pipeline.config.source_mode, "simulated")
        self.assertIsNone(pipeline.loaded_record)

    def test_choosing_a_source_by_hand_ends_the_record(self):
        pipeline = self.pipeline
        pipeline.active_record = pipeline.records.create(origin="simulated")["id"]
        pipeline.set_paused(False)
        pipeline.start_run("off", allow_mock=True)
        time.sleep(0.6)
        pipeline.stop_run()
        pipeline.load_record(pipeline.active_record, "off")
        pipeline.restart(source_mode="simulated")
        self.assertIsNone(pipeline.loaded_record)


if __name__ == "__main__":
    unittest.main()
