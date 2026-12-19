"""Run with: python -m unittest -v"""
import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import batch
import core
import synthetic as syn
import track

HERE = Path(__file__).parent


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = core.load_config(HERE / "config.json")
        self.cfg["reference_distance_mm"] = syn.REF_MM
        self.cfg["marker_size_mm"] = syn.SIZE_PX * syn.MM_PER_PX   # synthetic markers are 40 mm
        self.detector = core.make_detector(self.cfg)

    def see(self, shift=None, hide=(), img=None, **kw):
        shift = shift or {}
        pos = {n: (u + shift.get(n, (0, 0))[0], v + shift.get(n, (0, 0))[1])
               for n, (u, v) in syn.HOME.items() if n not in hide}
        return core.detect(syn.render(self.cfg, pos, **kw), self.detector, self.cfg)

    def zero(self, **kw):
        z = core.ZeroCapture(self.cfg)
        det = self.see(**kw)
        while not z.add(det):
            pass
        return z.finish()

    def x(self, det, zero):
        return {m["name"]: m for m in core.displacements(det, zero, self.cfg)[0]}


class Measurement(Base):
    def test_known_moves_both_ways(self):
        z = self.zero()
        for mm in (10, 20, -10, -20):
            r = self.x(self.see({"BASE": (mm / syn.MM_PER_PX, 0)}), z)
            self.assertAlmostEqual(r["BASE"]["x_mm"], mm, delta=0.15)
            self.assertAlmostEqual(r["FLOOR_1"]["x_mm"], 0, delta=0.15)

    def test_sign_can_be_flipped(self):
        z = self.zero()
        self.cfg["x_sign"] = -1
        self.assertLess(self.x(self.see({"BASE": (20, 0)}), z)["BASE"]["x_mm"], -9)

    def test_common_camera_shift_cancels(self):
        z = self.zero()
        r = self.x(self.see({n: (9, 4) for n in syn.HOME}), z)
        for m in r.values():
            self.assertAlmostEqual(m["x_mm"], 0, delta=0.15)

    def test_missing_is_null_not_zero(self):
        z = self.zero()
        r = self.x(self.see(hide=["FLOOR_3"]), z)
        self.assertIsNone(r["FLOOR_3"]["x_mm"])
        self.assertFalse(r["FLOOR_3"]["valid"])
        self.assertEqual(r["FLOOR_3"]["reason"], "missing")
        self.assertTrue(r["BASE"]["valid"])

    def test_reference_loss_invalidates_everything(self):
        res, status = core.displacements(self.see(hide=["REF_LEFT"]), self.zero(), self.cfg)
        self.assertEqual(status, "reference_lost")
        self.assertTrue(all(m["x_mm"] is None for m in res))

    def test_large_turn_is_rejected(self):
        res, status = core.displacements(self.see({"REF_RIGHT": (0, 20)}), self.zero(), self.cfg)
        self.assertEqual(status, "reference_moved")
        self.assertTrue(all(m["x_mm"] is None for m in res))

    def test_small_turn_is_corrected(self):
        z = self.zero()
        a = np.radians(0.5)
        cx, cy = 640, 360
        pos = {}
        for n, (u, v) in syn.HOME.items():
            u += 20 / syn.MM_PER_PX if n == "FLOOR_2" else 0
            du, dv = u - cx, v - cy
            pos[n] = (cx + du * np.cos(a) - dv * np.sin(a), cy + du * np.sin(a) + dv * np.cos(a))
        r = self.x(core.detect(syn.render(self.cfg, pos), self.detector, self.cfg), z)
        self.assertAlmostEqual(r["FLOOR_2"]["x_mm"], 20, delta=0.2)
        for n in ("BASE", "FLOOR_1", "FLOOR_3"):
            self.assertAlmostEqual(r[n]["x_mm"], 0, delta=0.2)

    def test_top_down_layout_follows_references(self):
        """References above and below each other: +X is from ID 0 towards ID 1 (image down)."""
        home = {"REF_LEFT": (640, 70), "REF_RIGHT": (640, 650), "BASE": (340, 360),
                "FLOOR_1": (540, 360), "FLOOR_2": (740, 360), "FLOOR_3": (940, 360)}
        self.cfg["reference_distance_mm"] = 580 * syn.MM_PER_PX
        img = lambda moved: syn.render(self.cfg, {n: (u, v + (moved if n == "BASE" else 0))
                                                  for n, (u, v) in home.items()})
        z = core.ZeroCapture(self.cfg)
        still = core.detect(img(0), self.detector, self.cfg)
        while not z.add(still):
            pass
        zero = z.finish()
        self.assertAlmostEqual(zero["mm_per_px"], syn.MM_PER_PX, delta=0.002)
        for mm in (10, -20):
            r = self.x(core.detect(img(mm / syn.MM_PER_PX), self.detector, self.cfg), zero)
            self.assertAlmostEqual(r["BASE"]["x_mm"], mm, delta=0.15)
            self.assertAlmostEqual(r["FLOOR_3"]["x_mm"], 0, delta=0.15)

    def test_heavy_blur_is_not_valid(self):
        z = self.zero()
        pos = dict(syn.HOME)
        img = cv2.GaussianBlur(syn.render(self.cfg, pos), (0, 0), 9)
        r = self.x(core.detect(img, self.detector, self.cfg), z)
        self.assertTrue(all(m["x_mm"] is None for m in r.values()))

    def test_partly_covered_marker_is_invalid(self):
        """A dark cover over part of FLOOR_2 (like a folder edge) must not give a valid value."""
        z = self.zero()
        u, v = syn.HOME["FLOOR_2"]
        half = syn.SIZE_PX / 2
        for frac in (0.08, 0.15, 0.3):
            img = syn.render(self.cfg, syn.HOME)
            img[:int(v - half + frac * syn.SIZE_PX), int(u - 80):int(u + 80)] = 20
            det = core.detect(img, self.detector, self.cfg)
            core.check_size(det, z, self.cfg)
            r = self.x(det, z)
            self.assertIsNone(r["FLOOR_2"]["x_mm"], f"cover {frac:.0%}: {det[22]['reason']}")
            self.assertTrue(r["BASE"]["valid"])

    def test_size_check_keeps_normal_frames(self):
        z = self.zero()
        for mm in (0, 20, -20):
            det = self.see({"BASE": (mm / syn.MM_PER_PX, 0)})
            core.check_size(det, z, self.cfg)
            self.assertTrue(all(d["usable"] for d in det.values()))

    def test_duplicate_id_is_ambiguous(self):
        img = syn.render(self.cfg, syn.HOME)
        extra = syn.render(self.cfg, {"BASE": (350, 150)})
        det = core.detect(np.minimum(img, extra), self.detector, self.cfg)
        self.assertEqual(det[self.cfg["targets"]["BASE"]]["reason"], "ambiguous")


class ZeroAndScale(Base):
    def test_scale(self):
        self.assertAlmostEqual(self.zero()["mm_per_px"], syn.MM_PER_PX, delta=0.002)
        self.assertAlmostEqual(core.scale_from_points((0, 0), (200, 0), 100), 0.5)
        for bad in (0, -5, float("nan")):
            with self.assertRaises(core.SetupError):
                core.scale_from_references([800], bad)

    def test_moving_zero_is_rejected(self):
        z = core.ZeroCapture(self.cfg)
        k, done = 0, False
        while not done:
            done = z.add(self.see({"BASE": (0.2 * k, 0)}))
            k += 1
        with self.assertRaises(core.SetupError):
            z.finish()

    def test_incomplete_zero_is_rejected(self):
        z, det = core.ZeroCapture(self.cfg), self.see(hide=["FLOOR_2"])
        with self.assertRaises(core.SetupError):
            for _ in range(self.cfg["zero_max_frames"] + 1):
                z.add(det)

    def test_plane_warning(self):
        self.assertEqual(core.setup_warnings(self.zero(), self.cfg), [])
        warns = core.setup_warnings(self.zero(sizes={"FLOOR_3": 88}), self.cfg)
        self.assertTrue(any("Plane check: FLOOR_3" in w for w in warns), warns)

    def test_bad_config(self):
        raw = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
        changes = [{"marker_size_mm": 0}, {"x_sign": 2}, {"dictionary": "DICT_NOPE"},
                   {"targets": {"BASE": 0}}, {"sharpness_low": 999}]
        for c in changes:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "c.json"
                p.write_text(json.dumps({**raw, **c}), encoding="utf-8")
                with self.assertRaises(core.SetupError):
                    core.load_config(p)


class Events(Base):
    def test_one_loss_one_recovery(self):
        t, i = core.LossTracker(self.cfg), self.cfg["targets"]["FLOOR_3"]
        gone, seen = self.see(hide=["FLOOR_3"]), self.see()
        got = [[(e["type"], e["id"]) for e in t.update(d, k, k * 33.0)]
               for k, d in enumerate([gone, gone, seen, gone, gone, gone, gone, seen, seen])]
        lost, back = [("marker_lost", i)], [("marker_recovered", i)]
        self.assertEqual(got, [[], [], [], [], [], lost, [], back, []])


class Acceleration(unittest.TestCase):
    def setUp(self):
        self.cfg = core.load_config(HERE / "config.json")
        self.fps, self.h = 30.0, self.cfg["accel_half_window_s"]

    def run_stream(self, t_s, x):
        s = core.AccelStream(self.cfg, ["A"])
        got = []
        for ti, xi in zip(t_s, x):
            got += s.push(ti * 1000, {"A": xi})
        got += s.finish()
        self.assertEqual([k for k, _ in got], list(range(len(t_s))), "one value per frame, in order")
        return [v["A"] for _, v in got]

    def test_sine_with_noise(self):
        rng = np.random.default_rng(1)
        t = np.arange(0, 6, 1 / self.fps)
        for amp, f, tol in ((10, 1.0, 0.04), (5, 2.0, 0.10)):
            x = amp * np.sin(2 * np.pi * f * t) + rng.normal(0, 0.05, t.size)
            true = -amp * (2 * np.pi * f) ** 2 * np.sin(2 * np.pi * f * t) / 1000
            out = self.run_stream(t, x)
            errs = [abs(o["ax_m_s2"] - tr) for o, tr in zip(out, true) if o["accel_valid"]]
            self.assertGreater(len(errs), t.size - 2 * self.h * self.fps - 2)
            self.assertLess(max(errs), tol, f"{f} Hz, peak {abs(true).max():.2f} m/s2")

    def test_constant_velocity_has_no_acceleration(self):
        t = np.arange(0, 2, 1 / self.fps)
        out = self.run_stream(t, 3 + 40 * t)
        for o in out:
            if o["accel_valid"]:
                self.assertAlmostEqual(o["ax_m_s2"], 0, delta=1e-6)
                self.assertAlmostEqual(o["vx_mm_s"], 40, delta=1e-6)

    def test_gap_and_edges_are_null(self):
        t = np.arange(0, 4, 1 / self.fps)
        x = list(np.sin(t))
        for k in (60, 61, 62):
            x[k] = None
        out = self.run_stream(t, x)
        for k, o in enumerate(out):
            if t[k] < self.h - 1e-6 or t[k] > t[-1] - self.h + 1e-6:
                self.assertEqual(o["accel_reason"], "edge", k)
            elif any(abs(t[k] - t[g]) <= self.h + 1e-6 for g in (60, 61, 62)):
                self.assertEqual(o["accel_reason"], "gap_in_window", k)
            else:
                self.assertTrue(o["accel_valid"], k)
            if not o["accel_valid"]:
                self.assertIsNone(o["ax_m_s2"])

    def test_value_waits_for_its_window(self):
        s = core.AccelStream(self.cfg, ["A"])
        for k in range(30):
            ready = s.push(k * 1000 / self.fps, {"A": 0.0})
            for j, _ in ready:
                self.assertGreater(k / self.fps, j / self.fps + self.h, "released before its window was full")

    def test_uneven_frame_times(self):
        t = np.delete(np.arange(0, 4, 1 / self.fps), [40, 70, 71])   # dropped frames
        x = 8 * np.sin(2 * np.pi * t)
        out = self.run_stream(t, x)
        true = -8 * (2 * np.pi) ** 2 * np.sin(2 * np.pi * t) / 1000
        errs = [abs(o["ax_m_s2"] - tr) for o, tr in zip(out, true) if o["accel_valid"]]
        self.assertLess(max(errs), 0.02)

    def test_response_numbers(self):
        r = core.accel_response(self.cfg, 30, {"A": 0.03})
        self.assertGreater(r["gain_at_hz"]["2"], 0.9)
        self.assertLess(r["noise_m_s2"]["A"], 0.01)

    def test_response_counts_the_frames_the_stream_uses(self):
        for fps in (24, 30, 60):
            for h in (0.1, 0.11, 0.12, 0.15, 0.2):
                cfg = dict(self.cfg, accel_half_window_s=h)
                t = np.arange(120) * 1000 / fps / 1000       # as the stream sees them
                used = int(np.sum(np.abs(t - t[60]) <= h + 1e-6))
                self.assertEqual(core.accel_response(cfg, fps)["frames_in_window"], used, (fps, h))


class EndToEnd(unittest.TestCase):
    def test_video_to_files(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    syn.main()
                    argv = ["synthetic.mp4", "--ref-mm", str(syn.REF_MM), "--zero-at", "0",
                            "--no-window", "--trial-id", "t"]
                    self.assertEqual(track.main(argv), 0)
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(track.main(argv), 1, "must not overwrite a trial")
                recs = [json.loads(s) for s in Path("trials/t/measurements.jsonl").read_text(encoding="utf-8").splitlines()]
                with open("trials/t/measurements.csv", newline="", encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                events = [json.loads(s) for s in Path("trials/t/events.jsonl").read_text(encoding="utf-8").splitlines()]
            finally:
                os.chdir(old)
        self.assertEqual(len(recs), int((syn.STILL_S + syn.MOVE_S) * syn.FPS) - 30)
        self.assertEqual(len(rows), len(recs))
        self.assertEqual(recs[0]["t_ms"], 0)
        worst = 0
        for r, row in zip(recs, rows):
            t = r["video_frame"] / syn.FPS
            self.assertAlmostEqual(r["source_t_ms"], t * 1000, delta=1.0)
            ref_gone = syn.hidden("REF_RIGHT", t)
            for m in r["markers"]:
                if ref_gone or syn.hidden(m["name"], t):
                    self.assertIsNone(m["x_mm"])
                    self.assertEqual(row[m["name"] + "_x_mm"], "")
                else:
                    self.assertTrue(m["valid"], (r["frame_id"], m))
                    worst = max(worst, abs(m["x_mm"] - syn.truth_mm(m["name"], t)))
        self.assertLess(worst, 0.25)
        worst_a, checked, h = 0, 0, core.load_config(HERE / "config.json")["accel_half_window_s"]
        for r, row in zip(recs, rows):
            t = r["video_frame"] / syn.FPS
            k = round(h * syn.FPS)          # frames on each side inside the window
            near = lambda name: any(syn.hidden(name, t + d / syn.FPS) for d in range(-k, k + 1))
            for m in r["markers"]:
                if not m["valid"]:
                    self.assertIsNone(m["ax_m_s2"])
                if near("REF_RIGHT") or near(m["name"]):
                    self.assertIsNone(m["ax_m_s2"], (r["frame_id"], m["name"]))
                    self.assertEqual(row[m["name"] + "_ax_m_s2"], "")
                true = syn.truth_accel_m_s2(m["name"], t - h)
                if m["accel_valid"] and true is not None and syn.truth_accel_m_s2(m["name"], t) is not None:
                    worst_a = max(worst_a, abs(m["ax_m_s2"] - syn.truth_accel_m_s2(m["name"], t)))
                    checked += 1
        self.assertGreater(checked, 300)
        self.assertLess(worst_a, 0.1, "true peak is 0.5 m/s2 for BASE")
        self.assertEqual([(e["type"], e["id"]) for e in events],
                         [("marker_lost", 23), ("marker_recovered", 23),
                          ("marker_lost", 1), ("marker_recovered", 1)])


def quiet(fn, *a):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*a)


def close_enough(test, got, want, path="summary"):
    """Same keys and counts. The saved results were made on macOS; the same video decodes very
    slightly differently on other platforms (positions differ by up to ~0.006 mm), so floats get
    0.01 mm / 0.001 m/s2."""
    if isinstance(want, dict):
        test.assertEqual(sorted(got), sorted(want), path)
        for k in want:
            close_enough(test, got[k], want[k], f"{path}.{k}")
    elif isinstance(want, float):
        test.assertAlmostEqual(got, want, delta=1e-3 if "m_s2" in path else 1e-2, msg=path)
    else:
        test.assertEqual(got, want, path)


class Batch(unittest.TestCase):
    def test_find_videos(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            vids, dl = d / "videos", d / "Downloads"
            vids.mkdir()
            dl.mkdir()
            self.assertEqual(batch.find_videos([], vids, dl), [])
            (dl / "B_Module3.MOV").write_bytes(b"")
            self.assertEqual(batch.find_videos([], vids, dl), [dl / "B_Module3.MOV"], "falls back")
            for n in ("Z_Module3.MOV", "A_Module3.MOV", "other.MOV"):
                (vids / n).write_bytes(b"")
            self.assertEqual(batch.find_videos([], vids, dl),
                             [vids / "A_Module3.MOV", vids / "Z_Module3.MOV"], "sorted, own folder first")
            given = [str(d / "x.mov"), str(vids / "other.MOV")]
            self.assertEqual(batch.find_videos(given, vids, dl), [Path(p) for p in given], "kept as given")

    def test_batch_runs_each_video_and_keeps_going(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                quiet(syn.main)
                Path("broken.mp4").write_bytes(b"not a video")
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    code = batch.main(["synthetic.mp4", "missing.mp4", "broken.mp4",
                                       "--ref-mm", str(syn.REF_MM), "--zero-at", "0",
                                       "--stamp", "s", "--no-video"])
                self.assertEqual(code, 1, "a failed video makes the exit code non-zero")
                trial = Path("trials/synthetic_s")
                for f in ("summary.json", "measurements.csv", "plot.png", "plot_displacement.png"):
                    self.assertTrue((trial / f).is_file(), f)
                self.assertFalse((trial / "annotated.mp4").exists(), "--no-video")
                text = out.getvalue()
                self.assertIn("Skipped (not found)", text)
                self.assertIn("FAILED", text)
                self.assertIn(str(trial / "summary.json"), text, "paths are printed, nothing is opened")
                quiet(track.main, ["synthetic.mp4", "--ref-mm", str(syn.REF_MM), "--zero-at", "0",
                                   "--no-window", "--trial-id", "direct"])
                load = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
                self.assertEqual(load(trial / "summary.json"), load("trials/direct/summary.json"))

                self.assertEqual(quiet(batch.main, ["synthetic.mp4", "--ref-mm", str(syn.REF_MM),
                                                    "--zero-at", "0", "--stamp", "v"]), 0)
                self.assertTrue(Path("trials/synthetic_v/annotated.mp4").is_file(), "video by default")
                self.assertEqual(quiet(batch.main, ["missing.mp4"]), 1, "nothing processed")
            finally:
                os.chdir(old)

    def test_real_video_matches_saved_result(self):
        name = "Durgun_Module3"
        with tempfile.TemporaryDirectory() as d:
            code = quiet(batch.main, [str(HERE / "videos" / f"{name}.MOV"), "--ref-mm", "299",
                                      "--zero-at", "1", "--out", d, "--stamp", "x", "--no-video"])
            self.assertEqual(code, 0)
            got = json.loads((Path(d) / f"{name}_x" / "summary.json").read_text(encoding="utf-8"))
        want = json.loads((HERE / "results" / name / "summary.json").read_text(encoding="utf-8"))
        close_enough(self, got, want)


class Portability(unittest.TestCase):
    """The code must run unchanged on macOS (the presentation laptop) and Windows."""

    def test_no_platform_specific_calls(self):
        banned = ["os.startfile", "os.system", "shell=True", "subprocess.call(\"", "\"open\"", "'open'",
                  "\"start\"", "/bin/", ".venv/bin", ".venv\\\\Scripts", "/tmp/"]
        for f in sorted(HERE.glob("*.py")):
            if f.name == Path(__file__).name:
                continue
            src = f.read_text(encoding="utf-8")
            for b in banned:
                self.assertNotIn(b, src, f"{f.name} uses {b}")

    def test_text_files_opened_with_encoding(self):
        import re
        for f in sorted(HERE.glob("*.py")):
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"(\bopen\(|\.read_text\(|\.write_text\()", line) and "encoding=" not in line:
                    self.fail(f"{f.name}:{i} opens a text file without encoding=")


if __name__ == "__main__":
    unittest.main()
