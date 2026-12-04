"""Configuration validation (F01): reject bad settings before a trial starts."""

import json
import tempfile
import unittest
from pathlib import Path

from app.config import AppConfig, ConfigError


class ConfigTests(unittest.TestCase):
    def test_defaults_validate(self):
        config = AppConfig().validate()
        self.assertEqual(config.source_mode, "simulated")
        self.assertEqual(config.host, "127.0.0.1", "the dashboard stays local by default")

    def test_bad_values_are_rejected(self):
        for field, value in (
            ("source_mode", "telepathy"), ("replay_speed", 0.0), ("port", 0),
        ):
            with self.assertRaises(ConfigError, msg=f"{field}={value}"):
                config = AppConfig()
                setattr(config, field, value)
                config.validate()

    def test_replay_mode_requires_an_existing_file(self):
        config = AppConfig(source_mode="replay")
        with self.assertRaises(ConfigError):
            config.validate()
        config.replay_path = "/definitely/not/here.jsonl"
        with self.assertRaises(ConfigError):
            config.validate()

    def test_acceptance_bounds(self):
        config = AppConfig()
        config.acceptance.min_coverage = 1.5
        with self.assertRaises(ConfigError):
            config.validate()
        config = AppConfig()
        config.acceptance.max_analysis_gap_ms = 0
        with self.assertRaises(ConfigError):
            config.validate()

    def test_unknown_keys_in_a_config_file_are_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"source_mode": "simulated", "whatever": 1}, handle)
            path = handle.name
        with self.assertRaises(ConfigError):
            AppConfig.load(path)

    def test_config_file_round_trip(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"port": 9001, "view": {"px_per_mm": 3.0},
                       "acceptance": {"min_coverage": 0.9}}, handle)
            path = handle.name
        config = AppConfig.load(path)
        self.assertEqual(config.port, 9001)
        self.assertEqual(config.view.px_per_mm, 3.0)
        self.assertEqual(config.acceptance.min_coverage, 0.9)

    def test_clock_registry_is_built_from_config(self):
        registry = AppConfig().clock_registry()
        self.assertIsNotNone(registry.for_source("cv_sim"))
        self.assertEqual(registry.map_time("cv_sim", 500.0), (500.0, "sim_identity", True))


if __name__ == "__main__":
    unittest.main()


class ReplayFileListTests(unittest.TestCase):
    def test_test_data_is_offered_with_paths_relative_to_the_module(self):
        from app.config import replay_files
        paths = [f["path"] for f in replay_files()]
        self.assertIn("test-data/m3/Hizli_Hareket.jsonl", paths)
        self.assertIn("test-data/m2/imu_capture.ndjson", paths)
        self.assertLess(paths.index("test-data/m3/Durgun.jsonl"),
                        paths.index("test-data/m2/imu_capture.ndjson"))

    def test_relative_replay_path_is_accepted_from_any_working_folder(self):
        import os
        import tempfile
        from app.config import AppConfig, resolve_replay_path
        here = os.getcwd()
        with tempfile.TemporaryDirectory() as elsewhere:
            os.chdir(elsewhere)
            try:
                config = AppConfig(source_mode="replay",
                                   replay_path="test-data/m3/Durgun.jsonl").validate()
                self.assertTrue(resolve_replay_path(config.replay_path).is_file())
            finally:
                os.chdir(here)
