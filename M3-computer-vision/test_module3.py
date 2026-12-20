"""Run with: python -m unittest -v"""
import contextlib
import csv
import datetime
import io
import json
import math
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import batch
import calibrate
import check_video
import compare
import comparison
import core
import lens
import make_board
import make_examples
import mock_records
import publish
import quality
import run_live_demo
import session
import sources
import synthetic as syn
import synthetic_lens as syl
import track

HERE = Path(__file__).parent
STILL_NOISE_MM = 0.01      # still position noise in the test videos (results/Durgun_Module3)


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

    def run_stream(self, t_s, x, cfg=None, fps=None, frames=None):
        s = core.AccelStream(cfg or self.cfg, ["A"], fps or self.fps)
        got = []
        for k, (ti, xi) in enumerate(zip(t_s, x)):
            got += s.push(ti * 1000, {"A": xi}, None if frames is None else frames[k])
        got += s.finish()
        self.assertEqual([k for k, _ in got], list(range(len(t_s))), "one value per frame, in order")
        return [v["A"] for _, v in got]

    def test_sine_with_noise(self):
        # Position noise as measured while still in the test videos (Durgun_Module3: at most
        # 0.011 mm per target). A short window passes noise through more than a long one.
        rng = np.random.default_rng(1)
        t = np.arange(0, 6, 1 / self.fps)
        for amp, f, tol in ((10, 1.0, 0.04), (5, 2.0, 0.10)):
            x = amp * np.sin(2 * np.pi * f * t) + rng.normal(0, STILL_NOISE_MM, t.size)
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
        """A frame's value comes out with the first frame more than accel_half_window_s after it
        (0.11 s: the 4th frame at 30 fps, the 7th at 60 fps), not before and not later."""
        for fps, k in ((30, 4), (60, 7)):
            s = core.AccelStream(self.cfg, ["A"], fps)
            released = {}
            for n in range(40):
                for j, _ in s.push(n * 1000 / fps, {"A": 0.0}):
                    released[j] = n
            self.assertEqual(released, {j: j + k for j in range(40 - k)}, fps)

    def test_window_is_counted_in_frames(self):
        """Frames stamped up to 0.4 frame periods late or early stay in their window: no value is
        lost, and with the true times the same positions give the same values."""
        rng = np.random.default_rng(6)
        for fps in (30, 60):
            t = np.arange(0, 4, 1 / fps)
            x = 9 * np.sin(2 * np.pi * 2 * t)
            shaky = t + rng.uniform(-0.4, 0.4, t.size) / fps
            out = self.run_stream(shaky, x, fps=fps)
            inner = [o for o, ti in zip(out, t) if self.h < ti < t[-1] - self.h]
            self.assertTrue(all(o["accel_valid"] for o in inner), (fps, {o["accel_reason"] for o in inner}))
            self.assertEqual([o["accel_reason"] for o in out],
                             [o["accel_reason"] for o in self.run_stream(t, x, fps=fps)], fps)

    def test_missing_frames_are_gaps(self):
        """A frame number that never arrives, or a time step of more than 1.5 frame periods in a
        video file (file_frame_number), is a gap: every window holding it gives null, the others stay accurate."""
        t_all = np.arange(0, 4, 1 / self.fps)
        x_all = 8 * np.sin(2 * np.pi * t_all)
        keep = np.ones(t_all.size, bool)
        keep[[40, 70, 71]] = False                          # dropped frames
        k = core._frames_each_side(self.cfg, self.fps)
        for by in ("frame number", "file time"):
            t, x = t_all[keep], x_all[keep]
            if by == "frame number":
                frames = np.flatnonzero(keep)
            else:                     # a video file: numbers from the times, which may wobble a little
                frames, prev = [], None
                for ti in t + np.random.default_rng(6).uniform(-0.004, 0.004, t.size):
                    prev = core.file_frame_number(ti * 1000, self.fps, prev)
                    frames.append(prev)
            out = self.run_stream(t, x, frames=frames)
            true = -8 * (2 * np.pi) ** 2 * np.sin(2 * np.pi * t) / 1000
            n = np.flatnonzero(keep)
            for o, tr, nn in zip(out, true, n):
                near = any(abs(nn - d) <= k for d in (40, 70, 71))
                if near:
                    self.assertEqual(o["accel_reason"], "gap_in_window", (by, nn))
                    self.assertIsNone(o["ax_m_s2"])
                elif self.h < t_all[nn] < t_all[-1] - self.h:
                    self.assertTrue(o["accel_valid"], (by, nn))
                    self.assertLess(abs(o["ax_m_s2"] - tr), 0.02, (by, nn))
        s = core.AccelStream(self.cfg, ["A"], self.fps)
        s.push(0, {"A": 0.0}, 5)
        with self.assertRaises(ValueError):
            s.push(33, {"A": 0.0}, 5)

    def test_response_numbers(self):
        """The window in config.json: 7 frames at 30 fps, 13 at 60 fps, and the share of the true
        amplitude kept at each frequency (the crank runs up to about 5 Hz)."""
        want = {30: (7, {"1": 1.0, "2": 0.997, "3": 0.984, "4": 0.954, "5": 0.898}),
                60: (13, {"1": 1.0, "2": 0.996, "3": 0.983, "4": 0.949, "5": 0.888})}
        for fps, (frames, gains) in want.items():
            r = core.accel_response(self.cfg, fps, {"A": STILL_NOISE_MM})
            self.assertEqual(r["frames_in_window"], frames, fps)
            self.assertEqual(sorted(r["gain_at_hz"], key=float), ["0.5", "1", "2", "3", "4", "5"])
            for f, g in gains.items():
                self.assertAlmostEqual(r["gain_at_hz"][f], g, delta=0.005, msg=f"{fps} fps, {f} Hz")
            self.assertLess(r["noise_m_s2"]["A"], 0.01, fps)

    def test_response_counts_the_frames_the_stream_uses(self):
        for fps in (24, 30, 60):
            for h in (0.1, 0.11, 0.12, 0.15, 0.2):
                cfg = dict(self.cfg, accel_half_window_s=h)
                t = np.arange(120) * 1000 / fps / 1000       # as the stream sees them
                used = int(np.sum(np.abs(t - t[60]) <= h + 1e-6))   # = the frames in +-h at a steady rate
                self.assertEqual(core.accel_response(cfg, fps)["frames_in_window"], used, (fps, h))
                self.assertEqual(2 * core.AccelStream(cfg, ["A"], fps).k + 1, used, (fps, h))

    def test_window_keeps_its_frames_with_jittery_timestamps(self):
        """Live timestamps wander by a few ms. The window edge must not sit on a frame, or a frame
        drops out and at 30 fps the fit has too few points and gives no acceleration."""
        rng = np.random.default_rng(2)
        for fps in (30, 60):
            t = np.arange(0, 6, 1 / fps) + rng.uniform(-0.004, 0.004, int(6 * fps))
            out = self.run_stream(t, 9 * np.sin(2 * np.pi * 2 * t), fps=fps)
            inner = [o for o, ti in zip(out, t) if self.h + 0.01 < ti < t[-1] - self.h - 0.01]
            self.assertTrue(all(o["accel_valid"] for o in inner), (fps, {o["accel_reason"] for o in inner}))
        self.assertEqual(core.accel_window_warnings(self.cfg, 30), [])
        self.assertEqual(core.accel_window_warnings(self.cfg, 60), [])

    def test_window_warnings(self):
        # The window is counted in frames, so a window edge on a whole frame is no longer a problem.
        self.assertEqual(core.accel_window_warnings(dict(self.cfg, accel_half_window_s=0.1), 30), [])
        too_short = core.accel_window_warnings(dict(self.cfg, accel_half_window_s=0.05), 30)
        self.assertTrue(any("no acceleration" in w for w in too_short), too_short)

    def test_3hz_crank_sine(self):
        """A +-9 mm crank at 3 Hz (3.2 m/s2 peak) with still-video noise: true acceleration within
        0.2 m/s2. The earlier +-0.2 s window kept only 79 % at 3 Hz and fails this."""
        rng = np.random.default_rng(3)
        w = 2 * np.pi * 3

        def worst(fps, cfg=None):
            t = np.arange(0, 5, 1 / fps)
            out = self.run_stream(t, 9 * np.sin(w * t) + rng.normal(0, STILL_NOISE_MM, t.size), cfg, fps)
            errs = [abs(o["ax_m_s2"] + 9 * w * w * np.sin(w * ti) / 1000)
                    for o, ti in zip(out, t) if o["accel_valid"]]
            self.assertGreater(len(errs), t.size * 0.9)
            return max(errs)

        for fps in (30, 60):
            self.assertLess(worst(fps), 0.2, fps)
        self.assertGreater(worst(30, dict(self.cfg, accel_half_window_s=0.2)), 0.5)


def late_stamps(fps, seconds, kind, seed, skip=None, late_frame=None, rate=1.0):
    """Frame numbers, true times and host stamps (ms) of a camera seen by a busy computer.

    kind "15": every stamp 0..30 ms late (+-15 ms around 15 ms); "heavy": exponentially late with a
    median of about 17 ms and a 95th percentile of about 75 ms, like a shared macOS CI runner.
    skip: a frame number that never arrives. late_frame: that frame comes a further 33 ms late.
    rate: the camera's real rate / fps. Stamps never go back, as on a real computer.
    """
    rng = np.random.default_rng(seed)
    frames = np.arange(int(seconds * fps))
    if skip is not None:
        frames = frames[frames != skip]
    true = frames * 1000 / (fps * rate)
    late = rng.uniform(0, 30, frames.size) if kind == "15" else rng.exponential(25, frames.size)
    if late_frame is not None:
        late[np.flatnonzero(frames == late_frame)] += 33
    host = np.round(np.maximum.accumulate(true + late + np.arange(frames.size) * 1e-6), 3)
    return frames, true, host


class LiveTiming(unittest.TestCase):
    """Steady frame times from late host stamps (FrameTimer), and the acceleration they give."""

    def setUp(self):
        self.cfg = core.load_config(HERE / "config.json")

    def accel(self, frames, t_ms, x, fps):
        s = core.AccelStream(self.cfg, ["A"], fps)
        out = []
        for n, t, xi in zip(frames, t_ms, x):
            out += s.push(t, {"A": xi}, n)
        return [v["A"] for _, v in out + s.finish()]

    def timed(self, fps, frames, host):
        timer = core.FrameTimer(fps)
        return np.array([timer.add(n, h) for n, h in zip(frames, host)]), timer

    def test_late_stamps_give_the_acceleration_of_the_true_times(self):
        """Stamps +-15 ms late and one frame a further 33 ms late: with the steady times the
        acceleration is within 0.02 m/s2 of the one from the true times, for the synthetic motion
        (0.5 m/s2 peak) and a 3 Hz crank (3.2 m/s2 peak); with the raw stamps it is off by m/s2.
        A frame that really is missing stays a gap."""
        for fps in (30, 60):
            for kind in ("15", "heavy"):
                frames, true, host = late_stamps(fps, 20, kind, seed=7, skip=10 * fps, late_frame=5 * fps)
                fitted, timer = self.timed(fps, frames, host)
                k = core._frames_each_side(self.cfg, fps)
                for amp, f in ((20, 0.8), (9, 3.0)):
                    x = amp * np.sin(2 * np.pi * f * true / 1000)
                    want, got = self.accel(frames, true, x, fps), self.accel(frames, fitted, x, fps)
                    raw = self.accel(frames, host, x, fps)
                    msg = (fps, kind, f)
                    self.assertEqual([o["accel_reason"] for o in got], [o["accel_reason"] for o in want], msg)
                    gaps = [n for n, o in zip(frames, got) if o["accel_reason"] == "gap_in_window"]
                    self.assertEqual(gaps, [n for n in range(10 * fps - k, 10 * fps + k + 1) if n != 10 * fps], msg)
                    err = [abs(a["ax_m_s2"] - b["ax_m_s2"]) for a, b in zip(want, got) if a["accel_valid"]]
                    after = [e for e, a, t in zip(err, [a for a in want if a["accel_valid"]],
                                                  [t for t, a in zip(true, want) if a["accel_valid"]]) if t > 3000]
                    self.assertLess(max(after), 0.02, msg)
                    self.assertLess(max(err), 0.05, msg)         # the first seconds, with a short history
                    raw_err = [abs(a["ax_m_s2"] - b["ax_m_s2"]) for a, b in zip(want, raw)
                               if a["accel_valid"] and b["accel_valid"]]
                    self.assertGreater(max(raw_err), 0.2, msg)
                stats = timer.stats()
                self.assertEqual(stats["frames_missing"], 1)
                self.assertAlmostEqual(stats["frame_period_ms"], 1000 / fps, delta=0.05)
                self.assertGreater(stats["stamp_lateness_ms"]["max"], 33)

    def test_times_follow_the_host_clock(self):
        """The steady times stay within the stamps' lateness of the true times (plus a fixed
        offset), always increase, and a missing frame is a step of two periods."""
        frames, true, host = late_stamps(30, 60, "heavy", seed=8, skip=900)
        fitted, _ = self.timed(30, frames, host)
        self.assertTrue(np.all(np.diff(fitted) > 0))
        off = fitted - true
        self.assertLess(off.max() - off.min(), 60, "no drift away from the host clock")
        self.assertTrue(np.all(off > -1) and np.all(fitted <= host + 60))
        i = int(np.flatnonzero(frames == 901)[0])
        self.assertAlmostEqual(fitted[i] - fitted[i - 1], 2000 / 30, delta=0.2)

    def test_camera_rate_differs_from_the_nominal_one(self):
        """A camera that says 30 fps but delivers 25: after a second the period is the real one."""
        frames, true, host = late_stamps(30, 10, "15", seed=9, rate=25 / 30)
        fitted, timer = self.timed(30, frames, host)
        steps = np.diff(fitted)[frames[1:] > 45]
        self.assertTrue(np.all(np.abs(steps - 40) < 0.2), (steps.min(), steps.max()))
        self.assertAlmostEqual(timer.stats()["fps"], 25, delta=0.05)

    def test_summary_warns_when_the_camera_rate_is_off(self):
        for rate, warned in ((25 / 30, True), (1.0, False)):
            frames, _, host = late_stamps(30, 5, "15", seed=12, rate=rate)
            _, timer = self.timed(30, frames, host)
            timing, warnings = track.timing_summary("host_clock_fitted", 30, [0.0, 1.0, 2.0], timer, None)
            self.assertEqual((timing["frames_processed"], timing["processing_fps"]), (3, 1.0))
            self.assertEqual(len(warnings), int(warned), warnings)
            if warned:
                self.assertIn("not the 30 fps", warnings[0])
        timing, warnings = track.timing_summary("video_timestamps", 30, [], None, None)
        self.assertEqual((timing, warnings), ({"basis": "video_timestamps", "frames_processed": 0,
                                               "processing_fps": None}, []))

    def test_same_stamps_same_times(self):
        frames, _, host = late_stamps(30, 5, "heavy", seed=10)
        self.assertEqual(list(self.timed(30, frames, host)[0]), list(self.timed(30, frames, host)[0]))
        self.assertEqual([core.file_frame_number(t, 30) for t in (0, 33.3, 66.7, 100.0)], [0, 1, 2, 3])
        self.assertEqual(core.file_frame_number(40.0, 30, previous=1), 2, "never the same number twice")
        timer = core.FrameTimer(30)
        timer.add(3, 0.0)
        with self.assertRaises(ValueError):
            timer.add(3, 40.0)

    def test_clock_line_ignores_late_points(self):
        x = np.arange(100)
        y = 5 + 33.3 * x + np.where(x % 3 == 0, 0.0, 40.0)       # two thirds of the points 40 late
        slope, cut = core.clock_line(list(zip(x, y)))
        self.assertAlmostEqual(slope, 33.3, delta=1e-6)
        self.assertAlmostEqual(cut, 5, delta=1e-4)
        self.assertIsNone(core.clock_line([(0, 1.0)]))
        self.assertEqual(core.spread([]), None)
        self.assertEqual(core.spread([1.0, 2.0, None, 3.0])["max"], 3.0)


class Frequency(unittest.TestCase):
    def setUp(self):
        self.cfg = core.load_config(HERE / "config.json")
        self.rng = np.random.default_rng(4)

    def sine(self, fps, f, seconds, amp=6.0):
        t = np.arange(0, seconds, 1 / fps)
        return t * 1000, list(amp * np.sin(2 * np.pi * f * t + 0.3) + 2
                              + self.rng.normal(0, STILL_NOISE_MM, t.size))

    def test_dominant_frequency_of_a_sine(self):
        for fps, f, seconds in ((30, 1.0, 12), (30, 2.7, 12), (60, 3.0, 8), (30, 4.6, 8), (30, 2.0, 2.5)):
            t, x = self.sine(fps, f, seconds)
            r = core.dominant_frequency(t, x)
            self.assertEqual(r["reason"], "ok")
            self.assertAlmostEqual(r["hz"], f, delta=0.05, msg=(fps, f, seconds))
            self.assertAlmostEqual(r["amplitude_mm"], 6.0, delta=0.6, msg=(fps, f, seconds))

    def test_uses_the_longest_valid_stretch(self):
        t1, x1 = self.sine(30, 2.0, 8)
        t2, x2 = self.sine(30, 3.0, 3)
        t = np.concatenate([t1, t1[-1] + 1000 / 30 + t2])
        x = x1 + x2
        x[len(x1)] = None                       # the 3 Hz part starts after one invalid frame
        x[5] = None                             # and the 2 Hz part loses a frame near its start
        r = core.dominant_frequency(t, x)
        self.assertAlmostEqual(r["hz"], 2.0, delta=0.05)
        self.assertAlmostEqual(r["segment_s"], (t[len(x1) - 1] - t[6]) / 1000, delta=1e-6)

    def test_no_frequency_without_a_usable_motion(self):
        t = np.arange(0, 10, 1 / 30) * 1000
        still = list(self.rng.normal(0, STILL_NOISE_MM, t.size))
        cases = {"no_motion": (t, still),
                 "too_short": self.sine(30, 2.0, 1.5),
                 "no_valid_data": (t, [None] * t.size)}
        for reason, (tt, xx) in cases.items():
            r = core.dominant_frequency(tt, xx)
            self.assertEqual(r["reason"], reason)
            self.assertIsNone(r["hz"], reason)
            self.assertIsNone(r["amplitude_mm"], reason)

    def test_gain_warning(self):
        old = dict(self.cfg, accel_half_window_s=0.2)
        info, warning = core.motion_check("BASE", *self.sine(30, 5.0, 10), old, 30)
        self.assertAlmostEqual(info["accel_gain"], 0.219, delta=0.01)
        self.assertIn("BASE", warning)
        self.assertIn("too low", warning)
        info, warning = core.motion_check("BASE", *self.sine(30, 2.0, 10), self.cfg, 30)
        self.assertGreater(info["accel_gain"], 0.9)
        self.assertIsNone(warning)
        t = np.arange(0, 10, 1 / 30) * 1000
        info, warning = core.motion_check("BASE", t, [0.0] * t.size, self.cfg, 30)
        self.assertIsNone(info["accel_gain"])
        self.assertIsNone(warning)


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
                summary = json.loads(Path("trials/t/summary.json").read_text(encoding="utf-8"))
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
            k = int(h * syn.FPS + 1e-6)     # frames on each side inside the window
            near = lambda name: any(syn.hidden(name, (r["video_frame"] + d) / syn.FPS) for d in range(-k, k + 1))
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
        self.assertEqual(summary["warnings"], [])
        self.assertNotIn("publish", summary, "only a run with --publish reports the TCP counters")
        timing = summary["timing"]
        self.assertEqual((timing["basis"], timing["frames_processed"]), ("video_timestamps", syn.FPS * (syn.STILL_S + syn.MOVE_S)))
        self.assertGreater(timing["processing_fps"], 0)
        self.assertNotIn("latency_ms", timing, "a video file has no capture time to measure a delay from")
        self.assertNotIn("frame_period_ms", timing, "file times are used as they are")
        for n in syn.AMP:
            d = summary["targets"][n]["dominant_frequency"]
            self.assertEqual(d["reason"], "ok", n)
            self.assertGreater(d["accel_gain"], 0.99, n)
            if n == "FLOOR_3":   # hidden from 3.5 s: its longest stretch is mostly the still start
                self.assertAlmostEqual(d["segment_s"], syn.HIDE[n][0] - 1 - 1 / syn.FPS, delta=0.05)
            else:                # 0.8 Hz, though the stretch also holds the still start and the ramp
                self.assertAlmostEqual(d["hz"], 0.8, delta=0.25, msg=n)
        self.assertEqual([(e["type"], e["id"]) for e in events],
                         [("marker_lost", 23), ("marker_recovered", 23),
                          ("marker_lost", 1), ("marker_recovered", 1)])


def marker(name, i, x=None, conf=0.0, reason="missing", ax=None, vx=None, accel_reason="gap_in_window"):
    """A marker entry; valid when x is given, its acceleration valid when ax is given."""
    return {"name": name, "id": i, "x_mm": x, "valid": x is not None,
            "confidence": conf if x is not None else 0.0, "reason": "ok" if x is not None else reason,
            "vx_mm_s": vx, "ax_m_s2": ax, "accel_valid": ax is not None,
            "accel_reason": "ok" if ax is not None else accel_reason}


class Record(unittest.TestCase):
    def setUp(self):
        self.cfg = core.load_config(HERE / "config.json")
        self.targets = list(self.cfg["targets"].items())

    def markers(self, **over):
        out = [marker(n, i, x=1.5, conf=0.9, ax=0.2, vx=3.0) for n, i in self.targets]
        for n, m in over.items():
            out[[t[0] for t in self.targets].index(n)] = m
        return out

    def build(self, markers=None, **kw):
        args = dict(trial_id="t", frame_id=4, video_frame=34, source_t_ms=1100.0, t0_ms=1000.0,
                    timing_basis="video_timestamps", markers=markers or self.markers(), events=[])
        args.update(kw)
        return core.build_record(self.cfg, **args)

    def test_fields_and_elapsed_time(self):
        rec = self.build(events=[{"type": "marker_lost", "id": 23, "frame_id": 4, "t_ms": 100.0}])
        self.assertEqual(list(rec), ["type", "schema_version", "source", "trial_id", "frame_id", "video_frame",
                                     "t_ms", "source_t_ms", "timing_basis", "status", "markers", "events"])
        self.assertEqual((rec["type"], rec["schema_version"], rec["source"]), ("measurement", 1, "cv"))
        self.assertEqual((rec["t_ms"], rec["source_t_ms"], rec["status"]), (100.0, 1100.0, "ok"))
        self.assertEqual([m["name"] for m in rec["markers"]], [n for n, _ in self.targets])
        self.assertEqual(list(rec["markers"][0]), list(core.MARKER_KEYS))
        json.dumps(rec, allow_nan=False)

    def test_status_precedence(self):
        lost = {n: marker(n, i, reason="reference_lost") for n, i in self.targets}
        self.assertEqual(self.build(self.markers(**lost))["status"], "reference_lost")
        moved = {n: marker(n, i, reason="reference_moved") for n, i in self.targets}
        self.assertEqual(self.build(self.markers(**moved))["status"], "reference_moved")
        self.assertEqual(self.build(self.markers(FLOOR_2=marker("FLOOR_2", 22)))["status"], "degraded")
        self.assertEqual(self.build(status="ok")["status"], "ok")
        # A target already missing keeps its own reason when the references go too.
        lost["BASE"] = marker("BASE", 10)
        self.assertEqual(self.build(self.markers(**lost))["status"], "reference_lost")
        gone = {n: marker(n, i) for n, i in self.targets}
        self.assertEqual(self.build(self.markers(**gone), status="reference_lost")["status"], "reference_lost")
        self.assertEqual(self.build(self.markers(**gone))["status"], "degraded")
        for status, markers in [("ok", self.markers(FLOOR_2=marker("FLOOR_2", 22))),
                                ("degraded", self.markers()),
                                ("reference_lost", self.markers(FLOOR_2=marker("FLOOR_2", 22))),
                                ("degraded", self.markers(**lost)),
                                ("reference_moved", self.markers(**lost)),
                                ("fine", self.markers()),
                                (None, self.markers(**{**moved, "BASE": marker("BASE", 10, reason="reference_lost")}))]:
            with self.subTest(status), self.assertRaises(core.RecordError):
                self.build(markers, status=status)

    def test_rejects_inconsistent_records(self):
        bad = {
            "wrong order": self.markers()[::-1],
            "missing target": self.markers()[:3],
            "wrong id": self.markers(BASE=marker("BASE", 11, x=1.0, conf=0.9)),
            "valid without value": self.markers(BASE={**marker("BASE", 10, x=1.0), "x_mm": None}),
            "invalid with value 0": self.markers(BASE={**marker("BASE", 10), "x_mm": 0.0}),
            "invalid with confidence": self.markers(BASE={**marker("BASE", 10), "confidence": 0.4}),
            "invalid called ok": self.markers(BASE={**marker("BASE", 10), "reason": "ok"}),
            "valid with a reason": self.markers(BASE={**marker("BASE", 10, x=1.0), "reason": "missing"}),
            "not finite": self.markers(BASE=marker("BASE", 10, x=float("nan"))),
            "confidence above 1": self.markers(BASE=marker("BASE", 10, x=1.0, conf=1.5)),
            "valid flag not bool": self.markers(BASE={**marker("BASE", 10, x=1.0), "valid": 1}),
            "accel valid without value": self.markers(BASE={**marker("BASE", 10, x=1.0, ax=0.1, vx=1.0),
                                                             "ax_m_s2": None}),
            "accel invalid with value": self.markers(BASE={**marker("BASE", 10, x=1.0), "ax_m_s2": 0.0}),
            "accel without position": self.markers(BASE={**marker("BASE", 10, ax=0.1, vx=1.0)}),
            "unknown field": self.markers(BASE={**marker("BASE", 10, x=1.0), "extra": 1}),
            "missing field": self.markers(BASE={k: v for k, v in marker("BASE", 10).items() if k != "vx_mm_s"}),
        }
        for what, markers in bad.items():
            with self.subTest(what), self.assertRaises(core.RecordError):
                self.build(markers)
        for what, kw in {"negative frame": {"frame_id": -1}, "time before zero": {"t0_ms": 2000.0},
                         "bool frame": {"frame_id": True}, "empty trial": {"trial_id": ""},
                         "bad event": {"events": [{"type": "marker_gone", "id": 23}]},
                         "event id": {"events": [{"type": "marker_lost", "id": 99, "frame_id": 4,
                                                  "t_ms": 100.0}]},
                         "nan time": {"source_t_ms": float("inf")}}.items():
            with self.subTest(what), self.assertRaises(core.RecordError):
                self.build(**kw)

    def test_capture_time_only_when_given(self):
        self.assertNotIn("capture_unix_ms", self.build(), "no field for a file or a mock")
        rec = self.build(capture_unix_ms=1766160000123.456)
        self.assertEqual(list(rec), ["type", "schema_version", "source", "trial_id", "frame_id", "video_frame",
                                     "t_ms", "source_t_ms", "capture_unix_ms", "timing_basis", "status",
                                     "markers", "events"])
        self.assertEqual(rec["capture_unix_ms"], 1766160000123.456)
        for bad in (float("nan"), float("inf"), "1766160000123", 0, -5.0, True):
            with self.subTest(bad), self.assertRaises(core.RecordError):
                self.build(capture_unix_ms=bad)

    def test_track_writes_every_record_through_build_record(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                quiet(syn.main)
                with mock.patch.object(core, "build_record", wraps=core.build_record) as spy:
                    self.assertEqual(quiet(track.main, ["synthetic.mp4", "--ref-mm", str(syn.REF_MM),
                                                        "--zero-at", "0", "--no-window", "--trial-id", "t"]), 0)
                lines = Path("trials/t/measurements.jsonl").read_text(encoding="utf-8").splitlines()
            finally:
                os.chdir(old)
        self.assertGreater(len(lines), 100)
        self.assertEqual(spy.call_count, len(lines))


class MockRecords(unittest.TestCase):
    FPS, F, H = 30.0, 2.0, 0.11

    def setUp(self):
        self.cfg = core.load_config(HERE / "config.json")
        self.amp = {"BASE": 9.0, "FLOOR_1": 12.0, "FLOOR_2": 15.0, "FLOOR_3": 18.0}

    def make(self, losses=(), duration_s=4.0):
        return list(core.make_mock_records(self.cfg, "mock", duration_s, self.FPS, self.amp, self.F, losses))

    def by_name(self, rec):
        return {m["name"]: m for m in rec["markers"]}

    def test_known_sine_and_acceleration(self):
        recs = self.make()
        self.assertEqual(len(recs), int(4.0 * self.FPS))
        w = 2 * np.pi * self.F
        checked = 0
        for r in recs:
            self.assertEqual((r["source"], r["status"], r["events"]), ("cv_mock", "ok", []))
            t = r["t_ms"] / 1000
            self.assertAlmostEqual(t, r["frame_id"] / self.FPS)
            for n, m in self.by_name(r).items():
                self.assertAlmostEqual(m["x_mm"], self.amp[n] * np.sin(w * t), places=9)
                edge = t < self.H - 1e-9 or t > recs[-1]["t_ms"] / 1000 - self.H + 1e-9
                if edge:
                    self.assertEqual((m["ax_m_s2"], m["accel_reason"]), (None, "edge"))
                else:
                    self.assertAlmostEqual(m["ax_m_s2"], -self.amp[n] * w * w * np.sin(w * t) / 1000, places=9)
                    self.assertAlmostEqual(m["vx_mm_s"], self.amp[n] * w * np.cos(w * t), places=9)
                    checked += 1
        self.assertGreater(checked, 300)

    def test_target_loss_window(self):
        recs = self.make(losses=[("FLOOR_3", 1.0, 1.5)])
        lost = [r for r in recs if 1.0 <= r["t_ms"] / 1000 < 1.5]
        self.assertEqual(len(lost), 15)
        for r in lost:
            m = self.by_name(r)
            self.assertEqual((m["FLOOR_3"]["x_mm"], m["FLOOR_3"]["valid"], m["FLOOR_3"]["reason"]),
                             (None, False, "missing"))
            self.assertEqual((m["FLOOR_3"]["confidence"], r["status"]), (0.0, "degraded"))
            self.assertTrue(m["BASE"]["valid"])
        events = [(r["frame_id"], e["type"], e["id"]) for r in recs for e in r["events"]]
        first = lost[0]["frame_id"]
        self.assertEqual(events, [(first + 2, "marker_lost", 23), (first + 15, "marker_recovered", 23)],
                         "one loss event, at the third lost frame")
        for r in recs:
            t, m = r["t_ms"] / 1000, self.by_name(r)
            if 1.0 - self.H - 1e-9 <= t < 1.5 + self.H - 1 / self.FPS + 1e-9:
                self.assertIsNone(m["FLOOR_3"]["ax_m_s2"], t)
                if m["FLOOR_3"]["accel_reason"] != "edge":
                    self.assertEqual(m["FLOOR_3"]["accel_reason"], "gap_in_window")
        self.assertTrue(all(self.by_name(r)["BASE"]["accel_valid"] for r in lost), "other targets keep theirs")

    def test_reference_loss_invalidates_everything(self):
        recs = self.make(losses=[("REF_RIGHT", 2.0, 2.2)])
        lost = [r for r in recs if 2.0 <= r["t_ms"] / 1000 < 2.2]
        self.assertTrue(lost)
        for r in lost:
            self.assertEqual(r["status"], "reference_lost")
            for m in r["markers"]:
                self.assertEqual((m["x_mm"], m["reason"], m["ax_m_s2"]), (None, "reference_lost", None))
        events = [(e["type"], e["id"]) for r in recs for e in r["events"]]
        self.assertEqual(events, [("marker_lost", 1), ("marker_recovered", 1)])

    def test_bad_settings(self):
        for what, kw in {"unknown marker": {"losses": [("FLOOR_9", 1, 2)]},
                         "empty window": {"losses": [("BASE", 2, 1)]}}.items():
            with self.subTest(what), self.assertRaises(core.SetupError):
                self.make(**kw)
        with self.assertRaises(core.SetupError):
            list(core.make_mock_records(self.cfg, "m", 1, 30, {"BASE": 1}, 2))   # every target needs one
        with self.assertRaises(core.SetupError):
            list(core.make_mock_records(self.cfg, "m", 1, 0, self.amp, 2))

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as d:
            argv = ["--out", d, "--trial-id", "m", "--duration", "3", "--freq", "1.5",
                    "--amp", "BASE=5", "--lose", "FLOOR_3:1:1.4", "--lose", "REF_LEFT:2:2.2"]
            self.assertEqual(quiet(mock_records.main, argv), 0)
            path = Path(d) / "m" / "measurements.jsonl"
            recs = [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(quiet(mock_records.main, argv), 1, "must not overwrite")
            self.assertEqual(quiet(mock_records.main, ["--out", d, "--lose", "FLOOR_3:x"]), 2, "argparse error")
        self.assertEqual(len(recs), 90)
        self.assertEqual({r["trial_id"] for r in recs}, {"m"})
        self.assertAlmostEqual(max(abs(self.by_name(r)["BASE"]["x_mm"]) for r in recs if r["status"] == "ok"),
                               5.0, delta=0.05)
        self.assertIn("reference_lost", {r["status"] for r in recs})


class ModuleFourContract(unittest.TestCase):
    """Records go through Module 4's own reader (M4-digital-twin/app/adapters/cv.py) without rejection."""

    def setUp(self):
        root = HERE.parent / "M4-digital-twin"
        if not (root / "app" / "adapters" / "cv.py").is_file():
            self.skipTest("Module 4 code is not next to this folder")
        sys.path.insert(0, str(root))
        self.addCleanup(sys.path.remove, str(root))
        from app.adapters.cv import CvRecordAdapter
        from app.clockmap import ClockMap, ClockRegistry
        self.adapters = [CvRecordAdapter(ClockRegistry()),
                         CvRecordAdapter(ClockRegistry([ClockMap("m", ("cv", "cv_mock"))]))]

    def check(self, recs):
        self.assertTrue(recs)
        for adapter in self.adapters:
            for r in recs:
                raw = adapter.normalize(json.loads(json.dumps(r)))
                self.assertEqual(raw.rejected, [], (r["frame_id"], raw.rejected))
                got = {s.channel: s for s in raw.samples}
                self.assertEqual(sorted(got), sorted(m["name"] for m in r["markers"]))
                for m in r["markers"]:
                    self.assertEqual((got[m["name"]].valid, got[m["name"]].value), (m["valid"], m["x_mm"]))
                kinds = [e.kind for e in raw.events if e.kind != "source_state"]
                self.assertEqual(kinds, [e["type"] for e in r["events"]])

    def test_mock_records(self):
        cfg = core.load_config(HERE / "config.json")
        amp = {n: 10.0 for n in cfg["targets"]}
        self.check(list(core.make_mock_records(cfg, "mock", 3, 30, amp, 2,
                                               [("FLOOR_1", 0.5, 1), ("REF_LEFT", 2, 2.3)])))

    def test_track_records(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                quiet(syn.main)
                quiet(track.main, ["synthetic.mp4", "--ref-mm", str(syn.REF_MM), "--zero-at", "0",
                                   "--no-window", "--trial-id", "t"])
                recs = [json.loads(s) for s in
                        Path("trials/t/measurements.jsonl").read_text(encoding="utf-8").splitlines()]
            finally:
                os.chdir(old)
        self.assertIn("reference_lost", {r["status"] for r in recs})
        self.check(recs)

    def test_live_tcp_stream(self):
        """Module 4's own live mode (its TCP client and LiveAdapter) reads the published stream."""
        cfg = core.load_config(HERE / "config.json")
        self.through_live_adapter(list(core.make_mock_records(
            cfg, "mock", 3, 30, {n: 10.0 for n in cfg["targets"]}, 2, [("FLOOR_1", 0.5, 1), ("REF_LEFT", 2, 2.3)])))

    def test_capture_time_changes_nothing_in_module_4(self):
        """Live records carry capture_unix_ms. Module 4's reader gives the same samples and events with
        and without it, rejects nothing, and its live mode reads such a stream."""
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                write_clip("clip.mp4", still_images(60))
                self.assertEqual(quiet(track.main, ["--simulate-live", "clip.mp4", "--ref-mm", "440", "--zero-at", "0",
                                                    "--no-window", "--no-raw", "--trial-id", "live"]), 0)
                recs = [json.loads(s) for s in
                        Path("trials/live/measurements.jsonl").read_text(encoding="utf-8").splitlines()]
            finally:
                os.chdir(old)
        self.assertGreater(len(recs), 20)
        self.assertTrue(all(core._is_number(r.get("capture_unix_ms")) for r in recs))
        for adapter in self.adapters:
            for r in recs:
                given = adapter.normalize(json.loads(json.dumps(r)))
                without = adapter.normalize({k: v for k, v in r.items() if k != "capture_unix_ms"})
                self.assertEqual(given.rejected, [])
                self.assertEqual((given.samples, given.events, given.source_t_ms),
                                 (without.samples, without.events, without.source_t_ms))
        self.check(recs)
        self.through_live_adapter(recs)

    def test_examples(self):
        """Every file in examples/ goes through Module 4's reader and its replay without rejection."""
        from app.adapters.replay import JsonlReplayAdapter
        from app.clockmap import ClockRegistry
        files = sorted((HERE / "examples").glob("*.jsonl"))
        self.assertEqual(len(files), len(make_examples.FILES))
        for f in files:
            with self.subTest(f.name):
                recs = [json.loads(s) for s in f.read_text(encoding="utf-8").splitlines()]
                self.check(recs)
                replay = JsonlReplayAdapter(ClockRegistry(), f, paced=False)
                got = list(replay.records())
                self.assertEqual((len(got), replay.rejected_lines), (len(recs), []))
                self.assertEqual([g.rejected for g in got], [[]] * len(recs))

    def through_live_adapter(self, recs):
        from app.adapters.live import LiveAdapter, ProducerSpec
        from app.clockmap import ClockRegistry
        server = publish.RecordServer("127.0.0.1", 0).start()
        self.addCleanup(server.close)
        live = LiveAdapter(ClockRegistry(), [ProducerSpec("m3", "127.0.0.1", server.port)])
        self.addCleanup(live.stop)
        got = []

        def consume():
            for raw in live.records():
                got.append(raw)
                if len(got) == len(recs):
                    return

        reader = threading.Thread(target=consume, daemon=True)
        reader.start()
        self.assertTrue(server.wait_for_clients(1, timeout=10), "Module 4 did not connect")
        for r in recs:
            server.publish(r)
        reader.join(15)
        self.assertEqual(len(got), len(recs))
        for r, raw in zip(recs, got):
            self.assertEqual(raw.rejected, [], (r["frame_id"], raw.rejected))
            self.assertEqual(raw.raw["frame_id"], r["frame_id"])
            self.assertEqual(len(raw.samples), len(r["markers"]))
        state = live.producer_states()[0]
        self.assertEqual((state["key"], state["contract"], state["state"], state["lines"]),
                         ("m3", "ready", "connected", len(recs)))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Reader(threading.Thread):
    """The simplest NDJSON client: connects (retrying while the server starts), reads lines until
    the server closes the stream or `limit` lines have arrived, then hangs up."""

    def __init__(self, port, limit=None):
        super().__init__(daemon=True)
        self.port, self.limit, self.lines, self.error = port, limit, [], None

    def run(self):
        deadline = time.monotonic() + 20
        while True:
            try:
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
                break
            except OSError as e:
                if time.monotonic() > deadline:
                    self.error = e
                    return
                time.sleep(0.02)
        buf = b""
        with sock:
            while self.limit is None or len(self.lines) < self.limit:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
                *done, buf = buf.split(b"\n")
                self.lines += [s.decode("utf-8") for s in done]
        if buf:
            self.error = f"stream ended inside a line: {buf[:80]!r}"


def wait_until(test, condition, what, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            test.fail(f"timed out waiting for {what}")
        time.sleep(0.01)


class Publisher(unittest.TestCase):
    """RecordServer: newline-delimited JSON over TCP, one bounded queue per client."""

    def server(self, **kw):
        s = publish.RecordServer("127.0.0.1", 0, **kw).start()
        self.addCleanup(s.close)
        return s

    def records(self, n, start=0):
        return [{"type": "measurement", "frame_id": i, "x_mm": i * 0.5, "pad": "x" * 1200}
                for i in range(start, start + n)]

    def test_endpoint(self):
        self.assertEqual(publish.parse_endpoint("127.0.0.1:5003"), ("127.0.0.1", 5003))
        self.assertEqual(publish.parse_endpoint("localhost:0"), ("localhost", 0))
        for bad in ["5003", "127.0.0.1", "127.0.0.1:", ":5003", "host:abc", "host:70000", "host:-1"]:
            with self.subTest(bad), self.assertRaises(ValueError):
                publish.parse_endpoint(bad)

    def test_client_gets_every_line_in_order(self):
        s = self.server()
        reader = Reader(s.port)
        reader.start()
        self.assertTrue(s.wait_for_clients(1, timeout=10))
        recs = self.records(500)
        for r in recs:
            s.publish(r)
        stats = s.close()
        reader.join(10)
        self.assertIsNone(reader.error)
        self.assertEqual([json.loads(x) for x in reader.lines], recs)
        self.assertEqual({k: stats[k] for k in ("published", "sent", "dropped", "unsent_at_close",
                                                "connections", "clients")},
                         {"published": 500, "sent": 500, "dropped": 0, "unsent_at_close": 0,
                          "connections": 1, "clients": 1})
        self.assertEqual(stats["endpoint"], f"tcp://127.0.0.1:{s.port}")

    def test_several_clients_each_get_everything(self):
        s = self.server()
        readers = [Reader(s.port) for _ in range(3)]
        for r in readers:
            r.start()
        self.assertTrue(s.wait_for_clients(3, timeout=10))
        recs = self.records(200)
        for r in recs:
            s.publish(r)
        stats = s.close()
        for r in readers:
            r.join(10)
            self.assertEqual([json.loads(x) for x in r.lines], recs)
        self.assertEqual((stats["sent"], stats["connections"]), (600, 3), "sent counts every client")

    def test_no_client_does_not_slow_publishing(self):
        s = self.server()
        line = json.dumps(self.records(1)[0])
        start = time.perf_counter()
        for _ in range(20000):
            s.publish_line(line)
        self.assertLess(time.perf_counter() - start, 2.0, "publishing must not wait for anyone")
        stats = s.stats()
        self.assertEqual((stats["published"], stats["sent"], stats["dropped"], stats["clients"]),
                         (20000, 0, 0, 0))

    def test_client_can_leave_and_come_back(self):
        s = self.server()
        first = Reader(s.port, limit=100)
        first.start()
        self.assertTrue(s.wait_for_clients(1, timeout=10))
        for r in self.records(100):
            s.publish(r)
        first.join(10)
        self.assertEqual(len(first.lines), 100)
        for r in self.records(50, start=100):   # nobody listening: goes nowhere, raises nothing
            s.publish(r)
        wait_until(self, lambda: s.stats()["clients"] == 0, "the server to notice the client left")
        second = Reader(s.port)
        second.start()
        self.assertTrue(s.wait_for_clients(1, timeout=10))
        later = self.records(100, start=150)
        for r in later:
            s.publish(r)
        stats = s.close()
        second.join(10)
        self.assertEqual([json.loads(x) for x in second.lines], later, "the stream goes on for a new client")
        self.assertEqual((stats["published"], stats["connections"]), (250, 2))

    def test_stuck_client_overflows_its_queue_but_publishing_never_waits(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        with mock.patch.object(publish._Client, "_write", lambda self, data: gate.wait()):
            s = self.server(queue_size=10)
            reader = Reader(s.port)
            reader.start()
            self.assertTrue(s.wait_for_clients(1, timeout=10))
            line = json.dumps(self.records(1)[0])
            start = time.perf_counter()
            for _ in range(1000):
                s.publish_line(line)
            self.assertLess(time.perf_counter() - start, 1.0)
            gate.set()            # the client reads again: what is still queued goes out
            stats = s.close()
        self.assertGreaterEqual(stats["dropped"], 1000 - 10 - 1, "oldest lines dropped, one may be in flight")
        self.assertEqual(stats["sent"] + stats["dropped"] + stats["unsent_at_close"], 1000)
        self.assertEqual(stats["queue_size"], 10)

    def test_port_already_in_use(self):
        s = self.server()
        with self.assertRaises(core.SetupError) as e:
            publish.RecordServer("127.0.0.1", s.port).start()
        self.assertIn(str(s.port), str(e.exception))


class PublishCommands(unittest.TestCase):
    """track.py and mock_records.py with --publish: the TCP stream equals the local log."""

    def in_temp_dir(self):
        old = os.getcwd()
        d = tempfile.TemporaryDirectory()
        os.chdir(d.name)
        self.addCleanup(d.cleanup)
        self.addCleanup(os.chdir, old)

    def test_track_publishes_every_record(self):
        self.in_temp_dir()
        quiet(syn.main)
        port = free_port()
        reader = Reader(port)
        reader.start()
        self.assertEqual(quiet(track.main, ["synthetic.mp4", "--ref-mm", str(syn.REF_MM), "--zero-at", "0",
                                            "--no-window", "--trial-id", "t",
                                            "--publish", f"127.0.0.1:{port}", "--wait-for-client"]), 0)
        reader.join(10)
        lines = Path("trials/t/measurements.jsonl").read_text(encoding="utf-8").splitlines()
        summary = json.loads(Path("trials/t/summary.json").read_text(encoding="utf-8"))
        self.assertIsNone(reader.error)
        self.assertGreater(len(lines), 100)
        self.assertEqual(reader.lines, lines, "same records, same order, same text as the local log")
        p = summary["publish"]
        self.assertEqual((p["published"], p["sent"], p["dropped"], p["connections"], p["endpoint"]),
                         (len(lines), len(lines), 0, 1, f"tcp://127.0.0.1:{port}"))

    def test_track_keeps_the_full_local_log_when_a_client_is_stuck(self):
        self.in_temp_dir()
        quiet(syn.main)
        port = free_port()
        gate = threading.Event()
        self.addCleanup(gate.set)
        reader = Reader(port)
        reader.start()
        with mock.patch.object(publish._Client, "_write", lambda self, data: gate.wait()), \
                mock.patch.object(publish, "QUEUE_RECORDS", 5), mock.patch.object(publish, "CLOSE_FLUSH_S", 0.2):
            self.assertEqual(quiet(track.main, ["synthetic.mp4", "--ref-mm", str(syn.REF_MM), "--zero-at", "0",
                                                "--no-window", "--trial-id", "t",
                                                "--publish", f"127.0.0.1:{port}", "--wait-for-client"]), 0)
        lines = Path("trials/t/measurements.jsonl").read_text(encoding="utf-8").splitlines()
        summary = json.loads(Path("trials/t/summary.json").read_text(encoding="utf-8"))
        self.assertEqual(len(lines), summary["frames_measured"])
        self.assertEqual(summary["publish"]["published"], len(lines))
        self.assertGreater(summary["publish"]["dropped"], len(lines) - 10)
        self.assertEqual([json.loads(x)["frame_id"] for x in lines], list(range(len(lines))))

    def test_mock_streams_in_real_time(self):
        self.in_temp_dir()
        port = free_port()
        reader = Reader(port)
        reader.start()
        start = time.monotonic()
        self.assertEqual(quiet(mock_records.main, ["--trial-id", "m", "--duration", "0.5",
                                                   "--publish", f"127.0.0.1:{port}", "--wait-for-client"]), 0)
        elapsed = time.monotonic() - start
        reader.join(10)
        lines = Path("trials/m/measurements.jsonl").read_text(encoding="utf-8").splitlines()
        summary = json.loads(Path("trials/m/summary.json").read_text(encoding="utf-8"))
        self.assertEqual(len(lines), 15)
        self.assertEqual(reader.lines, lines)
        self.assertGreaterEqual(elapsed, 14 / 30 - 0.01, "the last record is due 0.467 s after the first")
        self.assertEqual(summary["stop_reason"], "end")
        self.assertEqual((summary["records"], summary["publish"]["sent"], summary["publish"]["dropped"]),
                         (15, 15, 0))

    def test_mock_bad_endpoint_or_busy_port_leaves_nothing_behind(self):
        self.in_temp_dir()
        self.assertEqual(quiet(mock_records.main, ["--publish", "5003"]), 2, "argparse error")
        self.assertEqual(quiet(mock_records.main, ["--wait-for-client"]), 1, "needs --publish")
        busy = publish.RecordServer("127.0.0.1", 0).start()
        self.addCleanup(busy.close)
        self.assertEqual(quiet(mock_records.main, ["--trial-id", "m", "--publish", f"127.0.0.1:{busy.port}"]), 1)
        self.assertFalse(Path("trials").exists())


def quiet(fn, *a):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*a)


def close_enough(test, got, want, path="summary"):
    """Same keys and counts. The saved results were made on macOS; the same video decodes very
    slightly differently on other platforms (positions differ by up to ~0.006 mm), so floats get
    0.01 mm / 0.001 m/s2."""
    if isinstance(want, dict):
        test.assertEqual(sorted(k for k in got if k in want), sorted(want), path)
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
                def load(p):      # the processing rate depends on how busy the computer was
                    summary = json.loads(Path(p).read_text(encoding="utf-8"))
                    self.assertGreater(summary["timing"].pop("processing_fps"), 0)
                    return summary
                self.assertEqual(load(trial / "summary.json"), load("trials/direct/summary.json"))

                self.assertEqual(quiet(batch.main, ["synthetic.mp4", "--ref-mm", str(syn.REF_MM),
                                                    "--zero-at", "0", "--stamp", "v"]), 0)
                self.assertTrue(Path("trials/synthetic_v/annotated.mp4").is_file(), "video by default")
                self.assertEqual(quiet(batch.main, ["missing.mp4"]), 1, "nothing processed")
            finally:
                os.chdir(old)

    def test_real_video_matches_saved_result(self):
        """Every value in results/ is reproduced with the settings it was made with."""
        name = "Durgun_Module3"
        saved = HERE / "results" / name
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "config.json"
            meta = json.loads((saved / "metadata.json").read_text(encoding="utf-8"))
            cfg.write_text(json.dumps(meta["config"]), encoding="utf-8")
            code = quiet(batch.main, [str(HERE / "videos" / f"{name}.MOV"), "--ref-mm", "299",
                                      "--zero-at", "1", "--out", d, "--stamp", "", "--no-video",
                                      "--config", str(cfg)])
            self.assertEqual(code, 0)
            got = json.loads((Path(d) / name / "summary.json").read_text(encoding="utf-8"))
        want = json.loads((saved / "summary.json").read_text(encoding="utf-8"))
        close_enough(self, got, want)


class SessionManifest(unittest.TestCase):
    """session.py: reading and checking the manifest, and the commands it makes."""

    def write(self, d, data, name="session.json"):
        p = Path(d) / name
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def test_defaults_paths_and_comments(self):
        with tempfile.TemporaryDirectory() as d:
            elsewhere = Path(d).resolve().parent / "phone.csv"     # absolute: kept as it is
            p = self.write(d, {"_comment": "ignored", "session": "day1",
                               "defaults": {"ref_mm": 299, "zero_at": 1, "_why": "measured"},
                               "trials": [{"id": "a", "video": "v/a.MOV", "_how": "x"},
                                          {"id": "b", "live_trial": "live/b", "zero_at": 0, "mm_per_px": 0.5,
                                           "ref_mm": None, "crank_hz": 2, "crank_mm": 9, "rigid": True,
                                           "across_mm": {"BASE": 0, "FLOOR_1": 72.5},
                                           "references": [{"kind": "accel", "file": str(elsewhere), "sign": -1,
                                                           "sensor": "BASE", "max_lag_s": 0.5}]}]})
            s = session.load_manifest(p)
            base = Path(d).resolve()
            a, b = s["trials"]
            self.assertEqual(s["session"], "day1")
            self.assertEqual((a["video"], a["ref_mm"], a["zero_at"], a["check"], a["target"]),
                             (base / "v" / "a.MOV", 299.0, 1.0, True, "BASE"))
            self.assertEqual((b["video"], b["timestamps"]), (base / "live" / "b" / "raw.avi",
                                                            base / "live" / "b" / "raw_timestamps.csv"))
            self.assertEqual((b["ref_mm"], b["mm_per_px"], b["zero_at"]), (None, 0.5, 0.0), "trial overrides defaults")
            self.assertEqual(b["across_mm"], "BASE=0,FLOOR_1=72.5")
            r = b["references"][0]
            self.assertEqual((r["kind"], r["file"], r["sign"], r["max_lag_s"], r["m3_time"]),
                             ("accel", elsewhere, -1.0, 0.5, "t_ms"))
            self.assertEqual(session.load_manifest(self.write(d, {"trials": [{"id": "a", "video": "a.MOV",
                                                                               "ref_mm": 1, "zero_at": 0}]},
                                                              "named.json"))["session"], "named", "file name")

    def test_mistakes_are_named(self):
        ok = {"id": "a", "video": "a.MOV", "ref_mm": 299, "zero_at": 1}
        cases = [({"trials": []}, "non-empty"),
                 ({"trials": [ok], "extra": 1}, "extra"),
                 ({"trials": [{**ok, "crank_hzz": 2}]}, "crank_hzz"),
                 ({"trials": [ok, {**ok, "id": "A"}]}, "twice"),
                 ({"trials": [{**ok, "id": "a b"}]}, "folder name"),
                 ({"trials": [{k: v for k, v in ok.items() if k != "ref_mm"}]}, "ref_mm"),
                 ({"trials": [{**ok, "mm_per_px": 0.5}]}, "one of them"),
                 ({"trials": [{k: v for k, v in ok.items() if k != "zero_at"}]}, "zero_at"),
                 ({"trials": [{**ok, "ref_mm": -3}]}, "positive"),
                 ({"trials": [{**ok, "ref_mm": "299"}]}, "number"),
                 ({"trials": [{**ok, "rigid": "yes"}]}, "true or false"),
                 ({"trials": [{**ok, "live_trial": "x"}]}, "one of them"),
                 ({"trials": [{**ok, "references": [{"kind": "imu", "file": "x"}]}]}, "kind"),
                 ({"trials": [{**ok, "references": [{"kind": "position", "file": "x", "sensor": "BASE"}]}]},
                  "only for an accel"),
                 ({"trials": [{**ok, "references": [{"kind": "accel", "file": "x", "sign": 2}]}]}, "sign"),
                 ({"trials": [{**ok, "references": [{"kind": "accel"}]}]}, "file"),
                 ({"defaults": {"video": "x"}, "trials": [ok]}, "defaults")]
        with tempfile.TemporaryDirectory() as d:
            for data, words in cases:
                with self.subTest(words=words):
                    with self.assertRaises(session.ManifestError) as e:
                        session.load_manifest(self.write(d, data))
                    self.assertIn(words, str(e.exception))
            (Path(d) / "bad.json").write_text("{not json", encoding="utf-8")
            with self.assertRaises(session.ManifestError):
                session.load_manifest(Path(d) / "bad.json")

    def test_steps(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d, {"defaults": {"ref_mm": 299, "zero_at": 1}, "trials": [
                {"id": "plain", "video": "a.MOV", "check": False},
                {"id": "full", "live_trial": "live/x", "calibration": "cal.json", "save_video": True,
                 "crank_hz": 2, "crank_mm": 9, "rigid": True, "target": "FLOOR_1",
                 "references": [{"kind": "accel", "file": "p1.csv", "column": "ax"},
                                {"kind": "accel", "file": "m2.ndjson", "sensor": "BASE", "target": "BASE",
                                 "no_smooth": True}]}]})
            plain, full = session.load_manifest(p)["trials"]
            out = Path(d) / "out"
            steps = session.steps_for(plain, out)
            self.assertEqual([s["name"] for s in steps], ["track", "plot"], "no check, nothing to compare")
            self.assertEqual(steps[0]["argv"], [str(plain["video"]), "--zero-at", "1", "--no-window", "--out",
                                                str(out), "--trial-id", "plain", "--ref-mm", "299"])
            steps = session.steps_for(full, out)
            names = [s["name"] for s in steps]
            self.assertEqual(names, ["check", "track", "plot", "compare sine", "compare accel (p1.csv)",
                                     "compare accel (m2.ndjson)", "compare rigid"])
            track_argv = steps[1]["argv"]
            for flag in ("--timestamps", "--calibration", "--save-video"):
                self.assertIn(flag, track_argv)
            self.assertEqual(steps[3]["argv"][-6:], ["--target", "FLOOR_1", "--crank-hz", "2", "--crank-mm", "9"])
            ref1, ref2 = steps[4], steps[5]
            self.assertNotEqual(ref1["report"], ref2["report"], "two references of a kind keep both results")
            self.assertIn("--column", ref1["argv"])
            self.assertEqual(ref2["argv"][ref2["argv"].index("--target") + 1], "BASE")
            self.assertIn("--no-smooth", ref2["argv"])
            for s in steps:       # every command is accepted by the tool's own parser
                if s["tool"] == "compare":
                    compare.build_parser().parse_args(s["argv"])

    def test_template_and_example(self):
        with self.assertRaises(session.ManifestError) as e:
            session.load_manifest(HERE / "session_template.json")
        self.assertIn("ref_mm", str(e.exception), "the template must not run with an unmeasured D")
        data = json.loads((HERE / "session_template.json").read_text(encoding="utf-8"))
        data["defaults"]["ref_mm"] = 299
        with tempfile.TemporaryDirectory() as d:
            s = session.load_manifest(self.write(d, data))
        self.assertGreaterEqual(len(s["trials"]), 8)
        self.assertTrue(any(t["references"] for t in s["trials"]))
        ex = session.load_manifest(HERE / "session_example.json")
        videos = [t["video"] for t in ex["trials"]]
        for v in videos[:5]:
            self.assertTrue(v.is_file(), v)
        self.assertEqual(sum(1 for t in ex["trials"] if t["references"]), 1)

    def test_report_never_shows_a_missing_value_as_zero(self):
        row = {"id": "t1", "test": "crank", "video": "v.MOV", "notes": "", "ref_mm": 299.0, "mm_per_px": None,
               "crank_hz": 2.0, "crank_mm": 9.0, "target": "BASE", "calibration": None, "ok": False,
               "steps": [{"name": "track", "ok": True, "seconds": 3.0, "error": None},
                         {"name": "compare sine", "ok": False, "seconds": 0.1, "error": "ERROR: no motion"}],
               "check": {"suitable": False, "problems": ["BASE: acceleration possible in 50% of frames"],
                         "acceleration_usable": {"BASE": 0.5}},
               "frames": 100, "stop_reason": "end_of_video",
               "targets": {"BASE": {"position_valid": 0.9, "accel_valid": 0.0, "peak_abs_m_s2": None,
                                    "rms_m_s2": None, "range_mm": 1.5, "main_hz": None,
                                    "main_amplitude_mm": None, "main_reason": "no_motion"}},
               "comparisons": [{"mode": "sine", "step": "compare sine", "ok": False, "result": None,
                                "report": "t1/compare_report.json"}],
               "warnings": ["Plane check: FLOOR_3 looks +4.0% in size"], "files": {"plot.png": "t1/plot.png"}}
        text = session.render_report({"session": "s", "manifest": Path("s.json")}, [row],
                                     datetime.datetime(2026, 12, 20, 10, 0), 5.0)
        summary_line = next(ln for ln in text.splitlines() if ln.startswith("| t1 "))
        cells = [c.strip() for c in summary_line.strip("|").split("|")]
        self.assertEqual(cells[6:11], ["90.0%", "0.0%", "n/a", "n/a", "n/a"],
                         "a real 0 % stays 0 %, a missing peak is n/a")
        self.assertIn("compare sine failed", summary_line)
        self.assertIn("NOT suitable", summary_line)
        self.assertIn("n/a (no_motion)", text)
        self.assertIn("Plane check", text)
        self.assertIn("not an accelerometer", text)
        self.assertEqual(session.fmt(None, ".3f"), "n/a")
        self.assertEqual(session.fmt(float("nan"), ".3f"), "n/a")
        self.assertEqual(session.fmt(0.0, ".3f"), "0.000")


class SessionRun(unittest.TestCase):
    """session.py end to end on the synthetic video: every step, one failing trial does not stop the rest."""

    def test_session_end_to_end(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                quiet(syn.main)
                Path("broken.mp4").write_bytes(b"not a video")
                manifest = {"session": "t", "defaults": {"ref_mm": syn.REF_MM, "zero_at": 0}, "trials": [
                    {"id": "syn", "video": "synthetic.mp4", "test": "sine", "crank_hz": 0.8, "crank_mm": 20,
                     "rigid": True, "references": [{"kind": "position", "file": "synthetic_truth.csv",
                                                    "column": "BASE", "m3_time": "source_t_ms"}]},
                    {"id": "missing", "video": "nope.mp4"},
                    {"id": "broken", "video": "broken.mp4", "check": False},
                    {"id": "badref", "video": "synthetic.mp4", "check": False,
                     "references": [{"kind": "accel", "file": "nope.csv"}]}]}
                Path("session.json").write_text(json.dumps(manifest), encoding="utf-8")
                self.assertEqual(quiet(session.main, ["session.json", "--dry-run", "--stamp", ""]), 1,
                                 "dry run names the missing files")
                self.assertFalse(Path("trials").exists(), "dry run writes nothing")
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    code = session.main(["session.json", "--out", "res"])
                self.assertEqual(code, 1, out.getvalue())
                res = Path("res")
                report = (res / "session_report.md").read_text(encoding="utf-8")
                data = json.loads((res / "session_results.json").read_text(encoding="utf-8"))
                rows = {r["id"]: r for r in data["trials"]}
                self.assertEqual(list(rows), ["syn", "missing", "broken", "badref"], "every trial is reported")

                syn_row = rows["syn"]
                self.assertTrue(syn_row["ok"], syn_row["steps"])
                self.assertEqual([s["name"] for s in syn_row["steps"]],
                                 ["check", "track", "plot", "compare sine",
                                  "compare position (synthetic_truth.csv)", "compare rigid"])
                self.assertIsNotNone(syn_row["check"]["suitable"])
                self.assertTrue((res / "logs" / "syn_check.json").is_file())
                self.assertTrue((res / "syn" / "plot.png").is_file())
                comps = {c["mode"]: c["result"] for c in syn_row["comparisons"]}
                self.assertAlmostEqual(comps["sine"]["hz"], 0.8, delta=0.01)
                self.assertAlmostEqual(comps["position"]["gain"], 1.0, delta=0.02)
                self.assertIsNotNone(comps["rigid"]["rotation"])
                plots = {c["mode"]: c["plot"] for c in syn_row["comparisons"]}
                self.assertEqual(plots["position"], "syn/reference_1/compare_position.png")
                self.assertIn("(syn/reference_1/compare_position.png)", report)
                base = syn_row["targets"]["BASE"]
                self.assertGreater(base["accel_valid"], 0.8)
                self.assertAlmostEqual(base["main_hz"], 0.8, delta=0.05)
                summary = json.loads((res / "syn" / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual(base["peak_abs_m_s2"], summary["targets"]["BASE"]["accel"]["peak_abs_m_s2"])
                self.assertTrue(any("Scale check" in w for w in syn_row["warnings"]),
                                "setup warnings reach the report (synthetic markers are 40 mm, config 38.5)")

                self.assertIn("file not found", rows["missing"]["steps"][0]["error"])
                self.assertEqual(rows["missing"]["steps"][1]["error"], "not run")
                broken = {s["name"]: s for s in rows["broken"]["steps"]}
                self.assertIn("Cannot open video", broken["track"]["error"])
                self.assertTrue(broken["plot"]["error"].startswith("not run"))
                self.assertFalse((res / "broken").exists())
                badref = {s["name"]: s for s in rows["badref"]["steps"]}
                self.assertTrue(badref["track"]["ok"] and badref["plot"]["ok"])
                self.assertFalse(badref["compare accel (nope.csv)"]["ok"])

                for tid in rows:
                    self.assertIn(f"## {tid}", report)
                    self.assertTrue((res / "logs" / f"{tid}.log").is_file())
                self.assertIn("track failed", report)
                self.assertIn("ratio", report)
                self.assertIn(str(res / "session_report.md"), out.getvalue())

                code = quiet(session.main, ["session.json", "--out", "res", "--only", "syn"])
                self.assertEqual(code, 1, "an existing trial folder is never overwritten")
                code = quiet(session.main, ["session.json", "--out", "res2", "--only", "badref,broken",
                                            "--no-check"])
                self.assertEqual(code, 1)
                again = json.loads((Path("res2") / "session_results.json").read_text(encoding="utf-8"))
                self.assertEqual([r["id"] for r in again["trials"]], ["broken", "badref"])
                self.assertEqual(quiet(session.main, ["session.json", "--only", "nobody"]), 1)
            finally:
                os.chdir(old)


def still_images(n):
    """n frames of the synthetic scene with every marker at home (enough for a zero)."""
    cfg = core.load_config(HERE / "config.json")
    img = cv2.cvtColor(syn.render(cfg, syn.HOME), cv2.COLOR_GRAY2BGR)
    return [img.copy() for _ in range(n)]


def write_clip(path, images, fps=30.0):
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps,
                          (images[0].shape[1], images[0].shape[0]))
    for im in images:
        out.write(im)
    out.release()


class FakeCamera:
    """Stands in for cv2.VideoCapture(index, backend): serves the given images, one every 1/fps s
    when paced, then reports a failed read, as an unplugged camera does."""

    def __init__(self, images, fps=30.0, opened=True, pace=True, device_clock=False):
        self.images, self.fps, self.opened, self.pace = list(images), fps, opened, pace
        self.props, self.released, self.reads, self.due = {}, False, 0, None
        self.device_clock = device_clock      # gives its own frame times (CAP_PROP_POS_MSEC), as some backends do

    def isOpened(self):
        return self.opened

    def set(self, prop, value):
        self.props[prop] = value
        return True

    def get(self, prop):
        if prop == cv2.CAP_PROP_POS_MSEC and self.device_clock:
            return 5000.0 + self.reads * 1000 / self.fps
        return self.fps if prop == cv2.CAP_PROP_FPS else self.props.get(prop, 0.0)

    def read(self):
        self.reads += 1
        if self.pace:            # a camera that was not read for a while does not catch up in a burst
            now = time.perf_counter()
            self.due = max((self.due or now) + 1 / self.fps, now)
            time.sleep(max(0.0, self.due - now))
        if not self.images:
            return False, None
        return True, self.images.pop(0)

    def release(self):
        self.released = True


class Sources(unittest.TestCase):
    """Frame sources: a file, a camera and a file played back as if live all give the same Frames."""

    def in_temp_dir(self):
        old = os.getcwd()
        d = tempfile.TemporaryDirectory()
        os.chdir(d.name)
        self.addCleanup(d.cleanup)
        self.addCleanup(os.chdir, old)
        return Path(d.name)

    def test_file_source_gives_file_times(self):
        self.in_temp_dir()
        write_clip("clip.mp4", still_images(12))
        with sources.VideoFileSource("clip.mp4") as src:
            got = [(f.video_frame, f.t_ms, f.capture_unix_ms) for f in src]
            self.assertEqual((src.live, src.timing_basis), (False, "video_timestamps"))
            self.assertAlmostEqual(src.nominal_fps, 30.0, delta=0.01)
        self.assertEqual([g[0] for g in got], list(range(12)))
        for k, t, unix in got:
            self.assertAlmostEqual(t, k * 1000 / 30, delta=1.0)
            self.assertIsNone(unix)
        with sources.VideoFileSource("clip.mp4", assume_fps=25) as src:
            self.assertEqual([f.t_ms for f in src][:3], [0.0, 40.0, 80.0])
            self.assertEqual(src.timing_basis, "declared_constant_fps")
        with self.assertRaises(core.SetupError):
            sources.VideoFileSource("missing.mp4")

    def test_default_backend_follows_the_system(self):
        self.assertEqual(sources.default_backend("darwin"), "avfoundation")
        self.assertEqual(sources.default_backend("win32"), "dshow")
        self.assertEqual(sources.default_backend("linux"), "any")
        self.assertEqual(sources.BACKENDS["avfoundation"], cv2.CAP_AVFOUNDATION)

    def test_camera_asks_for_settings_and_reports_what_it_got(self):
        cam = FakeCamera(still_images(6), fps=60.0)
        opened = []

        def open_capture(index, api):
            opened.append((index, api))
            return cam

        with mock.patch.object(sources, "open_capture", open_capture):
            src = sources.CameraSource(2, backend="msmf", width=1920, height=1080, fps=60)
        self.addCleanup(src.close)
        self.assertEqual(opened, [(2, cv2.CAP_MSMF)])
        self.assertEqual((cam.props[cv2.CAP_PROP_FRAME_WIDTH], cam.props[cv2.CAP_PROP_FRAME_HEIGHT],
                          cam.props[cv2.CAP_PROP_FPS]), (1920, 1080, 60))
        info = src.info()
        self.assertEqual((info["kind"], info["backend"], info["index"]), ("camera", "msmf", 2))
        self.assertEqual(info["requested"], {"width": 1920, "height": 1080, "fps": 60})
        self.assertEqual(info["actual"], {"width": syn.W, "height": syn.H, "fps": 60.0}, "from the frame itself")
        self.assertEqual((src.live, src.timing_basis, src.nominal_fps), (True, "host_clock", 60.0))
        before = time.time() * 1000
        frames = list(src)
        after = time.time() * 1000
        self.assertEqual([f.video_frame for f in frames], list(range(5)),
                         "the frame read at opening only checks the camera")
        self.assertEqual(frames[0].t_ms, 0.0, "host time counts from the first frame")
        steps = np.diff([f.t_ms for f in frames])
        self.assertTrue(all(s > 0 for s in steps), steps)
        # Stamped as the frames arrive, paced by the camera. A busy shared computer may wake late; the
        # (fake) camera then hands over the next frame at once, so one step in four can be ~0 and
        # there is no upper limit, but the frames still span at least three periods.
        self.assertGreater(frames[-1].t_ms - frames[0].t_ms, 3 * 1000 / 60 - 2, steps)
        for f in frames:
            self.assertGreaterEqual(f.capture_unix_ms, before - 1)
            self.assertLessEqual(f.capture_unix_ms, after + 1)
            self.assertAlmostEqual(f.capture_unix_ms - f.t_ms, frames[0].capture_unix_ms, delta=0.01)
            self.assertEqual(f.t_ms, round(f.t_ms, 3), "stamped to 0.001 ms, as raw_timestamps.csv keeps it")
        self.assertEqual(src.end_reason, "camera_stopped")
        stats = src.stats()
        self.assertEqual((stats["frames_captured"], stats["frames_measured"], stats["frames_dropped"]), (5, 5, 0))
        self.assertIsNone(stats["device_clock"], "this camera gives no times of its own")
        self.assertEqual({f.device_t_ms for f in frames}, {None})
        src.close()
        self.assertTrue(cam.released)

    def test_camera_that_does_not_open_explains_why(self):
        for platform_name, hint in (("darwin", "Privacy & Security > Camera"), ("win32", "Privacy & security > Camera")):
            for cam in (FakeCamera([], opened=False), FakeCamera([], pace=False)):
                with self.subTest(platform_name, opened=cam.opened), \
                        mock.patch.object(sources, "open_capture", lambda i, api, cam=cam: cam), \
                        mock.patch.object(sources.sys, "platform", platform_name), \
                        self.assertRaises(core.SetupError) as e:
                    sources.CameraSource(1)
                self.assertIn("camera 1", str(e.exception))
                self.assertIn(hint, str(e.exception))
                self.assertTrue(cam.released)
        with self.assertRaises(core.SetupError):
            sources.CameraSource(0, backend="nope")

    def test_slow_measurement_drops_the_oldest_frames_and_counts_them(self):
        cam = FakeCamera(still_images(41), pace=False)
        with mock.patch.object(sources, "open_capture", lambda i, api: cam):
            src = sources.CameraSource(0, queue_size=4)
        self.addCleanup(src.close)
        src.start()               # the measurement takes nothing until the camera has delivered all
        wait_until(self, lambda: src.stats()["frames_captured"] == 40, "the camera to deliver every frame")
        got = list(src)
        stats = src.stats()
        self.assertEqual([f.video_frame for f in got], [36, 37, 38, 39], "the newest frames are kept")
        self.assertEqual((stats["frames_captured"], stats["frames_measured"], stats["frames_dropped"]), (40, 4, 36))

    def test_list_cameras(self):
        cams = {0: FakeCamera(still_images(1), fps=30.0, pace=False), 2: FakeCamera(still_images(1), fps=0.0, pace=False),
                3: FakeCamera([], pace=False)}
        with mock.patch.object(sources, "open_capture",
                               lambda i, api: cams.get(i, FakeCamera([], opened=False))):
            found = sources.list_cameras("dshow", max_index=5)
        self.assertEqual(found, [{"index": 0, "width": syn.W, "height": syn.H, "fps": 30.0},
                                 {"index": 2, "width": syn.W, "height": syn.H, "fps": None}],
                         "a camera that opens but gives no frame is not listed")
        self.assertTrue(all(c.released for c in cams.values()))

    def test_live_replay_runs_in_real_time_on_the_host_clock(self):
        self.in_temp_dir()
        write_clip("clip.mp4", still_images(15))
        start = time.perf_counter()
        with sources.LiveReplaySource("clip.mp4") as src:
            frames = list(src)
            stats = src.stats()
            info = src.info()
        elapsed = time.perf_counter() - start
        self.assertGreaterEqual(elapsed, 14 / 30 - 0.01, "frame 14 is due 0.467 s after frame 0")
        self.assertEqual([f.video_frame for f in frames], list(range(15)))
        self.assertEqual(frames[0].t_ms, 0.0)
        for f in frames:     # a busy computer may deliver a frame late, never early
            self.assertGreaterEqual(f.t_ms, f.video_frame * 1000 / 30 - 2, "never before its time in the file")
            self.assertLess(f.t_ms, f.video_frame * 1000 / 30 + 250)
        self.assertEqual((info["kind"], info["video"]), ("simulated_live", str(Path("clip.mp4").resolve())))
        self.assertEqual((stats["frames_captured"], stats["frames_dropped"]), (15, 0))

    def test_raw_recording_reads_back_with_its_timestamps(self):
        d = self.in_temp_dir() / "ölçüm_ş"     # a non-ASCII folder, as on the development PC
        d.mkdir()
        images = still_images(10)
        raw = sources.RawRecorder(d, 30.0)
        cam = FakeCamera([images[0]] + images, pace=True, device_clock=True)
        with mock.patch.object(sources, "open_capture", lambda i, api: cam):
            src = sources.CameraSource(0, raw=raw)
        with src:
            frames = list(src)
        stats = raw.stats()
        self.assertEqual((stats["frames_written"], stats["frames_dropped"], stats["error"]), (10, 0, None))
        self.assertIn(stats["writer"], ("opencv_mjpeg", "ffmpeg_mjpeg"))
        with open(d / "raw_timestamps.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(list(rows[0]), ["raw_frame", "video_frame", "source_t_ms", "capture_unix_ms", "device_t_ms"])
        self.assertEqual([int(r["raw_frame"]) for r in rows], list(range(10)))
        self.assertEqual([float(r["device_t_ms"]) for r in rows], [f.device_t_ms for f in frames],
                         "the camera's own times are kept beside the host stamps")
        clock = src.stats()["device_clock"]
        self.assertEqual((clock["frames_with_time"], clock["steps_not_increasing"]), (10, 0))
        self.assertAlmostEqual(clock["step_ms"]["p50"], 1000 / 30, delta=0.01)
        with sources.VideoFileSource(d / "raw.avi", timestamps=d / "raw_timestamps.csv") as again:
            back = list(again)
            self.assertEqual(again.timing_basis, "host_clock")
            self.assertAlmostEqual(again.info()["origin_unix_ms"], frames[0].capture_unix_ms, delta=0.01)
        self.assertEqual([(f.video_frame, f.t_ms, f.capture_unix_ms) for f in back],
                         [(f.video_frame, f.t_ms, f.capture_unix_ms) for f in frames])
        worst = max(np.abs(a.image.astype(int) - b.image.astype(int)).max() for a, b in zip(frames, back))
        self.assertLess(worst, 40, "near-lossless (MJPEG quality 95)")

    def test_timestamps_file_must_fit_the_video(self):
        self.in_temp_dir()
        write_clip("clip.mp4", still_images(5))

        def stamps(rows, name="t.csv"):
            with open(name, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["raw_frame", "video_frame", "source_t_ms", "capture_unix_ms"])
                w.writerows(rows)
            return name

        good = [[k, 2 * k, 33.4 * k, 1e12 + 33.4 * k] for k in range(5)]
        with sources.VideoFileSource("clip.mp4", timestamps=stamps(good)) as src:
            self.assertEqual([(f.video_frame, f.t_ms) for f in src], [(2 * k, 33.4 * k) for k in range(5)])
        for what, rows in {"too few rows": good[:4], "out of order": [good[1], good[0]] + good[2:],
                           "time goes back": good[:2] + [[2, 4, 10.0, 1e12]] + good[3:]}.items():
            with self.subTest(what), self.assertRaises(core.SetupError):
                with sources.VideoFileSource("clip.mp4", timestamps=stamps(rows)) as src:
                    list(src)
        with self.assertRaises(core.SetupError):
            sources.VideoFileSource("clip.mp4", assume_fps=30, timestamps=stamps(good))


def compare_accel(want_recs, got_recs):
    """(share of values with the same acceleration validity, |differences| where both are valid)."""
    same, diffs = [], []
    for f, l in zip(want_recs, got_recs):
        for a, b in zip(f["markers"], l["markers"]):
            same.append(a["accel_valid"] == b["accel_valid"])
            if a["accel_valid"] and b["accel_valid"]:
                diffs.append(abs(a["ax_m_s2"] - b["ax_m_s2"]))
    return float(np.mean(same)), diffs


class LiveTrack(unittest.TestCase):
    """track.py with a live source: --simulate-live, --camera, raw recording and reprocessing."""

    def setUp(self):
        old = os.getcwd()
        d = tempfile.TemporaryDirectory()
        os.chdir(d.name)
        self.addCleanup(d.cleanup)
        self.addCleanup(os.chdir, old)

    def load(self, trial):
        recs = [json.loads(s) for s in Path(f"trials/{trial}/measurements.jsonl").read_text(encoding="utf-8").splitlines()]
        meta = json.loads(Path(f"trials/{trial}/metadata.json").read_text(encoding="utf-8"))
        summary = json.loads(Path(f"trials/{trial}/summary.json").read_text(encoding="utf-8"))
        return recs, meta, summary

    def test_simulated_live_measures_what_the_file_path_measures_and_its_raw_recording_again(self):
        # A queue that holds every frame: a slow (shared CI) computer then lags instead of dropping
        # frames, so the comparison does not depend on its speed. Dropping has its own test.
        self.enterContext(mock.patch.object(sources, "FRAME_QUEUE", 1000))
        self.enterContext(mock.patch.object(sources, "RAW_QUEUE", 1000))
        quiet(syn.main)
        common = ["--ref-mm", str(syn.REF_MM), "--zero-at", "0", "--no-window"]
        self.assertEqual(quiet(track.main, ["synthetic.mp4", *common, "--trial-id", "file"]), 0)
        start, wall_start = time.perf_counter(), time.time() * 1000
        self.assertEqual(quiet(track.main, ["--simulate-live", "synthetic.mp4", *common, "--trial-id", "live"]), 0)
        self.assertGreater(time.perf_counter() - start, syn.STILL_S + syn.MOVE_S - 0.5, "played in real time")
        wall_end = time.time() * 1000
        file_recs, _, _ = self.load("file")
        live_recs, meta, summary = self.load("live")
        self.assertEqual(summary["source"]["frames_dropped"], 0)
        self.assertEqual(summary["source"]["raw"]["frames_written"], syn.FPS * (syn.STILL_S + syn.MOVE_S))
        self.assertEqual((meta["timing_basis"], meta["source"]["kind"]), ("host_clock_fitted", "simulated_live"))
        self.assertIn("origin_unix_ms", meta["source"])
        self.assertEqual(meta["frame_times"]["basis"], "host_clock_fitted")
        self.assertEqual(len(live_recs), len(file_recs))
        for f, l in zip(file_recs, live_recs):
            self.assertEqual((l["video_frame"], l["status"], l["timing_basis"]), (f["video_frame"], f["status"], "host_clock_fitted"))
            self.assertAlmostEqual(l["source_t_ms"], f["source_t_ms"], delta=250)
            for a, b in zip(f["markers"], l["markers"]):
                self.assertEqual((b["x_mm"], b["valid"], b["reason"]), (a["x_mm"], a["valid"], a["reason"]),
                                 (f["video_frame"], a["name"]))
        # capture_unix_ms: each live record's (fitted) frame time on this computer's wall clock. A file
        # has no capture time. capture_unix_ms - t_ms is the same for the whole trial.
        self.assertFalse(any("capture_unix_ms" in r for r in file_recs))
        origin = meta["source"]["origin_unix_ms"]
        offsets = [r["capture_unix_ms"] - r["t_ms"] for r in live_recs]
        for r in live_recs:
            self.assertAlmostEqual(r["capture_unix_ms"], origin + r["source_t_ms"], delta=0.002)
            self.assertTrue(wall_start <= r["capture_unix_ms"] <= wall_end, r["frame_id"])
        self.assertLess(max(offsets) - min(offsets), 0.005)
        self.assertIn("capture_unix_ms", meta["frame_times"])
        # The live frames reach the computer late by an amount that depends on the computer (on a
        # shared macOS runner a median of about 23 ms and up to about 80 ms). Their times are fitted
        # to the frame numbers, so the acceleration matches the file path anyway.
        same, diffs = compare_accel(file_recs, live_recs)
        timing = summary["timing"]
        late = timing["stamp_lateness_ms"]
        print(f"\n  simulated live on this computer: host stamps late by {late['p50']:.1f} ms (median), "
              f"{late['p95']:.1f} ms (95th percentile), {late['max']:.1f} ms at most; acceleration validity as in "
              f"the file path for {same:.1%} of values, values at most {max(diffs):.4f} m/s2 apart",
              file=sys.__stderr__)
        self.assertGreaterEqual(same, 0.97)
        self.assertLess(max(diffs), 0.02)
        # It is exactly what the acceleration filter gives for the records' frame numbers and times.
        cfg = core.load_config(HERE / "config.json")
        stream, again_accel = core.AccelStream(cfg, cfg["targets"], syn.FPS), []
        for r in live_recs:
            again_accel += stream.push(r["source_t_ms"], {m["name"]: m["x_mm"] for m in r["markers"]}, r["video_frame"])
        again_accel += stream.finish()
        self.assertEqual(len(again_accel), len(live_recs))
        for r, (_, acc) in zip(live_recs, again_accel):
            for m in r["markers"]:
                self.assertEqual({k: m[k] for k in ("vx_mm_s", "ax_m_s2", "accel_valid", "accel_reason")},
                                 acc[m["name"]], (r["video_frame"], m["name"]))
        # Speed and delay numbers (summary.json > timing).
        self.assertEqual((timing["basis"], timing["frames_missing"]), ("host_clock_fitted", 0))
        self.assertAlmostEqual(timing["fps"], syn.FPS, delta=0.1)
        self.assertEqual(timing["frames_processed"], syn.FPS * (syn.STILL_S + syn.MOVE_S))
        self.assertGreater(timing["processing_fps"], 0)
        lat = timing["latency_ms"]
        self.assertLessEqual(0, lat["queue"]["p50"])
        self.assertLessEqual(lat["queue"]["p50"], lat["detection"]["p50"])
        self.assertLessEqual(lat["detection"]["p50"], lat["record"]["p50"])
        k = core._frames_each_side(cfg, syn.FPS)
        self.assertGreaterEqual(lat["record"]["p50"], k * 1000 / syn.FPS,
                                "a record waits for the frames after it in the acceleration window")

        self.assertEqual(quiet(track.main, ["trials/live/raw.avi", "--timestamps", "trials/live/raw_timestamps.csv",
                                            *common, "--trial-id", "again"]), 0)
        again, meta2, summary2 = self.load("again")
        self.assertEqual(meta2["timing_basis"], "host_clock_fitted")
        self.assertNotIn("latency_ms", summary2["timing"], "measured again from a file: no capture delay")
        self.assertEqual(len(again), len(live_recs))
        worst, same = 0.0, []
        for l, a in zip(live_recs, again):    # the same frames at the same times
            self.assertEqual((a["video_frame"], a["source_t_ms"], a["t_ms"], a["timing_basis"], a["capture_unix_ms"]),
                             (l["video_frame"], l["source_t_ms"], l["t_ms"], l["timing_basis"], l["capture_unix_ms"]))
            for m, n in zip(l["markers"], a["markers"]):
                same.append((n["valid"], n["reason"]) == (m["valid"], m["reason"]))
                if m["valid"] and n["valid"]:
                    worst = max(worst, abs(n["x_mm"] - m["x_mm"]))
        # raw.avi is MJPEG at quality 95, not lossless: positions move by hundredths of a mm, and a
        # frame right at a validity limit may land on the other side.
        self.assertLess(worst, 0.02)
        self.assertGreater(np.mean(same), 0.995)

    def test_late_stamps_and_a_skipped_frame_in_simulated_live(self):
        """Frames stamped 0..30 ms late (+-15 ms), one a further 33 ms, and one frame that never
        arrives: the acceleration matches the file path within 0.02 m/s2 and the missing frame
        stays a gap."""
        self.enterContext(mock.patch.object(sources, "FRAME_QUEUE", 1000))    # see above
        skip, extra_late = 135, 190          # 4.5 s and 6.3 s, in the motion, with every marker in view
        rng, state = np.random.default_rng(11), {"n": 0, "last": -1.0}
        real_stamp, real_capture = sources._HostClock.stamp, sources.LiveReplaySource._capture

        def late_stamp(clock):
            t, _ = real_stamp(clock)
            t = round(max(t + rng.uniform(0, 30) + (33 if state["n"] == extra_late - 1 else 0),
                          state["last"] + 0.001), 3)
            state["n"], state["last"] = state["n"] + 1, t
            return t, round(clock.origin_unix_ms + t, 3)

        def capture(src):
            return (item for item in real_capture(src) if item[0] != skip)

        self.enterContext(mock.patch.object(sources._HostClock, "stamp", late_stamp))
        self.enterContext(mock.patch.object(sources.LiveReplaySource, "_capture", capture))
        quiet(syn.main)
        common = ["--ref-mm", str(syn.REF_MM), "--zero-at", "0", "--no-window"]
        self.assertEqual(quiet(track.main, ["synthetic.mp4", *common, "--trial-id", "file"]), 0)
        self.assertEqual(quiet(track.main, ["--simulate-live", "synthetic.mp4", *common, "--no-raw",
                                            "--trial-id", "late"]), 0)
        file_recs, _, _ = self.load("file")
        live_recs, _, summary = self.load("late")
        self.assertEqual([r["video_frame"] for r in live_recs],
                         [r["video_frame"] for r in file_recs if r["video_frame"] != skip])
        k = core._frames_each_side(core.load_config(HERE / "config.json"), syn.FPS)
        by_frame = {r["video_frame"]: r for r in file_recs}
        near = [r for r in live_recs if abs(r["video_frame"] - skip) <= k]
        self.assertEqual(len(near), 2 * k)
        for r in near:
            self.assertEqual({m["accel_reason"] for m in r["markers"]}, {"gap_in_window"}, r["video_frame"])
            self.assertTrue(all(m["valid"] for m in r["markers"]), "positions are still there")
            self.assertTrue(all(m["accel_valid"] for m in by_frame[r["video_frame"]]["markers"]))
        rest = [r for r in live_recs if abs(r["video_frame"] - skip) > k]
        same, diffs = compare_accel([by_frame[r["video_frame"]] for r in rest], rest)
        self.assertGreaterEqual(same, 0.97)
        self.assertLess(max(diffs), 0.02)
        timing = summary["timing"]
        self.assertEqual(timing["frames_missing"], 1)
        self.assertGreater(timing["stamp_lateness_ms"]["max"], 33)
        self.assertGreater(timing["stamp_lateness_ms"]["p50"], 5)

    def test_camera_trial_with_publish(self):
        self.enterContext(mock.patch.object(sources, "FRAME_QUEUE", 1000))    # see above
        self.enterContext(mock.patch.object(sources, "RAW_QUEUE", 1000))
        cam = FakeCamera(still_images(46))
        port = free_port()
        reader = Reader(port)
        reader.start()
        with mock.patch.object(sources, "open_capture", lambda i, api: cam):
            code = quiet(track.main, ["--camera", "0", "--ref-mm", str(syn.REF_MM), "--zero-at", "0",
                                      "--no-window", "--trial-id", "cam", "--publish", f"127.0.0.1:{port}",
                                      "--wait-for-client"])
        self.assertEqual(code, 0)
        reader.join(10)
        recs, meta, summary = self.load("cam")
        lines = Path("trials/cam/measurements.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(reader.lines, lines)
        self.assertEqual(len(recs), 45 - 30, "45 frames after the check frame, 30 of them for the zero")
        self.assertEqual({r["timing_basis"] for r in recs}, {"host_clock_fitted"})
        self.assertEqual([r["video_frame"] for r in recs], list(range(30, 45)))
        self.assertEqual((meta["video"], meta["source"]["kind"], meta["source"]["index"]), ("camera 0", "camera", 0))
        self.assertEqual(summary["stop_reason"], "camera_stopped")
        self.assertEqual(summary["source"]["frames_captured"], 45)
        self.assertEqual(summary["source"]["raw"]["frames_written"], 45)
        stamps = [r["capture_unix_ms"] for r in recs]
        self.assertEqual(stamps, sorted(stamps))
        self.assertAlmostEqual(stamps[0], meta["source"]["origin_unix_ms"] + recs[0]["source_t_ms"], delta=0.002)
        self.assertTrue(cam.released)

    def test_raw_recording_is_kept_when_no_zero_was_taken(self):
        self.enterContext(mock.patch.object(sources, "RAW_QUEUE", 1000))     # see above
        write_clip("clip.mp4", still_images(40))
        code = quiet(track.main, ["--simulate-live", "clip.mp4", "--ref-mm", "440", "--zero-at", "60",
                                  "--no-window", "--trial-id", "nozero"])
        self.assertEqual(code, 1)
        self.assertTrue(Path("trials/nozero/raw.avi").is_file())
        self.assertEqual(len(Path("trials/nozero/raw_timestamps.csv").read_text(encoding="utf-8").splitlines()), 41)
        self.assertFalse(Path("trials/nozero/measurements.jsonl").exists())
        self.assertEqual(quiet(track.main, ["--simulate-live", "clip.mp4", "--ref-mm", "440", "--zero-at", "0",
                                            "--no-window", "--trial-id", "noraw", "--no-raw"]), 0)
        self.assertFalse(Path("trials/noraw/raw.avi").exists())
        self.assertNotIn("raw", self.load("noraw")[2]["source"])

    def test_ctrl_c_ends_a_trial_cleanly(self):
        write_clip("clip.mp4", still_images(45))
        real, calls = core.detect, []

        def detect(*a):
            calls.append(1)
            if len(calls) == 38:
                raise KeyboardInterrupt
            return real(*a)

        with mock.patch.object(core, "detect", detect):
            code = quiet(track.main, ["--simulate-live", "clip.mp4", "--ref-mm", "440", "--zero-at", "0",
                                      "--no-window", "--trial-id", "stop"])
        self.assertEqual(code, 0)
        recs, _, summary = self.load("stop")
        self.assertEqual(summary["stop_reason"], "user_stop")
        self.assertEqual(len(recs), 7, "frames measured before the stop are all written")

    def test_camera_of_other_size_than_the_calibration_stops_at_once(self):
        cam = FakeCamera(still_images(5))
        small = lens.to_record(syl.K_TRUE, syl.D_TRUE, (syl.W, syl.H), 0.05, 9, 6, 25, 1, [])
        Path("small.json").write_text(json.dumps(small), encoding="utf-8")
        err = io.StringIO()
        with mock.patch.object(sources, "open_capture", lambda i, api: cam), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = track.main(["--camera", "0", "--ref-mm", str(syn.REF_MM), "--zero-at", "0", "--no-window",
                               "--trial-id", "calcam", "--calibration", "small.json"])
        self.assertEqual(code, 1)
        self.assertIn("800x600", err.getvalue())
        self.assertFalse(Path("trials/calcam").exists(), "no trial folder, no raw recording")
        self.assertTrue(cam.released)

    def test_source_options(self):
        write_clip("clip.mp4", still_images(3))
        bad = [[], ["clip.mp4", "--camera", "0"], ["--camera", "0", "--simulate-live", "clip.mp4"],
               ["--camera", "0", "--timestamps", "t.csv"], ["--simulate-live", "clip.mp4", "--assume-fps", "30"],
               ["clip.mp4", "--width", "1280"], ["clip.mp4", "--backend", "dshow"],
               ["--simulate-live", "clip.mp4", "--ruler-mm", "100"]]
        for argv in bad:
            with self.subTest(argv):
                self.assertEqual(quiet(track.main, [*argv, "--ref-mm", "440", "--zero-at", "0", "--no-window"]
                                       if "--ruler-mm" not in argv else [*argv, "--zero-at", "0", "--no-window"]), 1)
        self.assertFalse(Path("trials").exists(), "nothing is made for bad options")
        out = io.StringIO()
        with mock.patch.object(sources, "list_cameras",
                               return_value=[{"index": 1, "width": 1920, "height": 1080, "fps": 30.0}]) as lc, \
                contextlib.redirect_stdout(out):
            self.assertEqual(track.main(["--list-cameras", "--backend", "msmf"]), 0)
        lc.assert_called_once_with("msmf")
        self.assertIn("1920x1080", out.getvalue())


def same_numbers(test, got, want, path="record"):
    """Equal, except that floats need only agree to 1e-9 (relative)."""
    if isinstance(want, dict):
        test.assertEqual(list(got), list(want), path)
        for k in want:
            same_numbers(test, got[k], want[k], f"{path}.{k}")
    elif isinstance(want, list):
        test.assertEqual(len(got), len(want), path)
        for i, (g, w) in enumerate(zip(got, want)):
            same_numbers(test, g, w, f"{path}[{i}]")
    elif isinstance(want, float):
        test.assertIsInstance(got, float, path)
        test.assertAlmostEqual(got, want, delta=1e-9 * max(1.0, abs(want)), msg=path)
    else:
        test.assertEqual(got, want, path)


class Examples(unittest.TestCase):
    """examples/: short runs in the current record format, for Module 4 (made by make_examples.py)."""

    def lines(self, name):
        return (HERE / "examples" / name).read_text(encoding="utf-8").splitlines()

    def test_file_examples_are_cut_from_the_saved_results(self):
        for video, (start, count) in make_examples.WINDOWS.items():
            with self.subTest(video):
                want = make_examples.cut(HERE / "results" / video / "measurements.jsonl", start, count)
                self.assertEqual(len(want), count)
                self.assertEqual(self.lines(make_examples.file_example(video)), want)

    def test_mock_example_is_reproducible(self):
        # The same numbers up to the last bits: math.sin differs in its last digit between systems.
        same_numbers(self, [json.loads(s) for s in self.lines(make_examples.MOCK)],
                     [json.loads(s) for s in make_examples.mock_lines()])

    def test_every_record_follows_the_schema(self):
        cfg = core.load_config(HERE / "config.json")
        self.assertEqual(sorted(p.name for p in (HERE / "examples").glob("*.jsonl")), sorted(make_examples.FILES))
        for name in make_examples.FILES:
            with self.subTest(name):
                self.assertLess((HERE / "examples" / name).stat().st_size, 250_000, "small files only")
                for line in self.lines(name):
                    r = json.loads(line)
                    again = core.build_record(
                        cfg, trial_id=r["trial_id"], frame_id=r["frame_id"], video_frame=r["video_frame"],
                        source_t_ms=r["source_t_ms"], t0_ms=r["source_t_ms"] - r["t_ms"],
                        timing_basis=r["timing_basis"], markers=r["markers"], events=r["events"],
                        status=r["status"], source=r["source"], capture_unix_ms=r.get("capture_unix_ms"))
                    self.assertAlmostEqual(again.pop("t_ms"), r.pop("t_ms"), delta=1e-6)
                    self.assertEqual(again, r)

    def test_live_example(self):
        live = [json.loads(s) for s in self.lines(make_examples.LIVE)]
        video = make_examples.LIVE_VIDEO
        cut = [json.loads(s) for s in self.lines(make_examples.file_example(video))]
        self.assertEqual({r["timing_basis"] for r in live}, {"host_clock_fitted"})
        offsets = [r["capture_unix_ms"] - r["t_ms"] for r in live]
        self.assertLess(max(offsets) - min(offsets), 0.005, "capture_unix_ms - t_ms is one number per trial")
        self.assertEqual([r["video_frame"] for r in live], [r["video_frame"] for r in cut],
                         "the same stretch of the same video as its file example")
        for f, l in zip(cut, live):           # the file example was measured on macOS, the live one here
            for a, b in zip(f["markers"], l["markers"]):
                self.assertEqual(a["valid"], b["valid"], (f["video_frame"], a["name"]))
                if a["valid"]:
                    self.assertAlmostEqual(a["x_mm"], b["x_mm"], delta=0.01)
        for name in make_examples.FILES:
            if name != make_examples.LIVE:
                self.assertFalse(any("capture_unix_ms" in s for s in self.lines(name)), name)


class LiveDemo(unittest.TestCase):
    """run_live_demo.py: Module 4 in live mode and Module 3 on a video played as if live, one command."""

    def setUp(self):
        old = os.getcwd()
        d = tempfile.TemporaryDirectory()
        os.chdir(d.name)
        self.addCleanup(d.cleanup)
        self.addCleanup(os.chdir, old)

    def demo(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = run_live_demo.main(list(argv))
        return code, out.getvalue()

    def test_module_4_reads_every_record(self):
        if not (run_live_demo.M4_DIR / "app" / "__main__.py").is_file():
            self.skipTest("Module 4 code is not next to this folder")
        quiet(syn.main)
        code, text = self.demo("synthetic.mp4", "--ref-mm", str(syn.REF_MM), "--zero-at", "0",
                               "--m3-port", str(free_port()), "--dashboard-port", str(free_port()),
                               "--trial-id", "demo", "--stop-when-done")
        self.assertEqual(code, 0, text[-4000:])
        lines = Path("trials/demo/measurements.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertGreater(len(lines), 100)
        self.assertTrue(all("capture_unix_ms" in s for s in lines))
        status = json.loads(Path("trials/demo/m4_status.json").read_text(encoding="utf-8"))
        m3 = [p for p in status["producers"] if p["key"] == "m3"]
        self.assertEqual(len(m3), 1)
        self.assertEqual((status["source_mode"], m3[0]["contract"], m3[0]["lines"], status["rejections"]),
                         ("live", "ready", len(lines), []))
        summary = json.loads(Path("trials/demo/summary.json").read_text(encoding="utf-8"))
        self.assertEqual((summary["publish"]["sent"], summary["publish"]["dropped"]), (len(lines), 0))
        for want in ("[M3]", "[M4]", "http://127.0.0.1:", f"Module 4 received {len(lines)} of {len(lines)}"):
            self.assertIn(want, text)

    def test_stops_before_starting_anything_when_it_cannot_run(self):
        quiet(syn.main)
        busy = socket.socket()
        self.addCleanup(busy.close)
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = str(busy.getsockname()[1])
        for argv, why in [(["synthetic.mp4", "--m3-port", port], "busy"),
                          (["synthetic.mp4", "--dashboard-port", port], "busy"),
                          (["synthetic.mp4", "--m4-dir", "nowhere"], "Module 4"),
                          (["missing.mp4"], "missing.mp4"),
                          (["synthetic.mp4", "--m3-port", "5003", "--dashboard-port", "5003"], "different")]:
            with self.subTest(argv):
                code, text = self.demo(*argv)
                self.assertEqual(code, 1)
                self.assertIn(why, text)
        self.assertFalse(Path("trials").exists())


BOARDS = []


def boards(n=15):
    """The rendered board views (made once; each call gets copies)."""
    if not BOARDS:
        BOARDS.extend(syl.board_images(15))
    return [b.copy() for b in BOARDS[:n]]


def ideal_to_camera(ideal_px, K, D):
    """Where a lens (K, D) puts the points a distortion-free lens with the same K puts at ideal_px."""
    p = np.asarray(ideal_px, float)
    rays = np.column_stack([(p[:, 0] - K[0, 2]) / K[0, 0], (p[:, 1] - K[1, 2]) / K[1, 1], np.ones(len(p))])
    out, _ = cv2.projectPoints(rays, np.zeros(3), np.zeros(3), K, D)
    return out.reshape(-1, 2)


class LensCalibration(unittest.TestCase):
    """Calibration from rendered boards seen through a lens with known K and distortion."""

    @classmethod
    def setUpClass(cls):
        cls.images = boards(15)
        cls.views = [(f"v{k}", lens.find_board(img, syl.COLS, syl.ROWS)) for k, img in enumerate(cls.images)]
        cls.cal = lens.calibrate(cls.views, (syl.W, syl.H), syl.COLS, syl.ROWS, syl.SQUARE_MM)

    def test_board_found_in_every_view(self):
        self.assertTrue(all(c is not None for _, c in self.views))
        self.assertEqual(self.cal["views_used"], 15)
        self.assertEqual(self.cal["image_size"], [syl.W, syl.H])

    def test_known_lens_recovered(self):
        K = np.array(self.cal["camera_matrix"])
        self.assertLess(self.cal["rms_px"], 0.2)
        for got, want in ((K[0, 0], syl.K_TRUE[0, 0]), (K[1, 1], syl.K_TRUE[1, 1])):
            self.assertAlmostEqual(got / want, 1, delta=0.01)
        self.assertAlmostEqual(K[0, 2], syl.K_TRUE[0, 2], delta=3)
        self.assertAlmostEqual(K[1, 2], syl.K_TRUE[1, 2], delta=3)
        self.assertAlmostEqual(self.cal["dist_coeffs"][0], syl.D_TRUE[0], delta=0.02)

    def test_corrected_points_within_a_tenth_of_a_pixel(self):
        """Points seen through the lens, corrected with the recovered calibration, land where a
        distortion-free lens would put them: under 0.1 px everywhere the boards covered.

        The recovered camera matrix is itself a little off (fx by ~0.2 %). That only scales and
        shifts the whole corrected image, which the reference markers' scale and the zero take out,
        so the comparison allows such a scale and shift (and checks they are small)."""
        L = lens.Lens(self.cal)
        hull = cv2.convexHull(np.concatenate([c for _, c in self.views]).astype(np.float32))
        u, v = np.meshgrid(np.linspace(0, syl.W, 60), np.linspace(0, syl.H, 45))
        ideal = np.column_stack([u.ravel(), v.ravel()])
        seen = ideal_to_camera(ideal, syl.K_TRUE, syl.D_TRUE)
        inside = np.array([cv2.pointPolygonTest(hull, (float(a), float(b)), False) >= 0 for a, b in seen])
        ideal, seen = ideal[inside], seen[inside]
        self.assertGreater(len(ideal), 1500, "the boards cover most of the image")
        self.assertGreater(np.linalg.norm(seen - ideal, axis=1).max(), 30, "the lens distorts strongly")
        fixed = L.undistort(seen)
        fitted = np.empty_like(fixed)
        for k in (0, 1):
            A = np.column_stack([fixed[:, k], np.ones(len(fixed))])
            (scale, shift), *_ = np.linalg.lstsq(A, ideal[:, k], rcond=None)
            self.assertAlmostEqual(scale, 1, delta=0.005)
            self.assertLess(abs(shift), 3)
            fitted[:, k] = A @ (scale, shift)
        err = np.linalg.norm(fitted - ideal, axis=1)
        print(f"\n    lens correction on rendered boards: max {err.max():.3f} px, "
              f"p95 {np.percentile(err, 95):.3f} px, {len(err)} points", file=sys.stderr)
        self.assertLess(err.max(), 0.1)

    def test_true_lens_corrects_exactly(self):
        L = lens.Lens(lens.to_record(syl.K_TRUE, syl.D_TRUE, (syl.W, syl.H), 0, syl.COLS, syl.ROWS,
                                     syl.SQUARE_MM, 1, []))
        u, v = np.meshgrid(np.linspace(0, syl.W, 30), np.linspace(0, syl.H, 20))
        ideal = np.column_stack([u.ravel(), v.ravel()])
        self.assertLess(np.abs(L.undistort(ideal_to_camera(ideal, syl.K_TRUE, syl.D_TRUE)) - ideal).max(), 1e-6)

    def test_too_few_views_or_too_large_error_is_refused(self):
        with self.assertRaisesRegex(core.SetupError, "at least 10"):
            lens.calibrate(self.views[:6], (syl.W, syl.H), syl.COLS, syl.ROWS, syl.SQUARE_MM)
        with self.assertRaisesRegex(core.SetupError, "above the limit"):
            lens.calibrate(self.views, (syl.W, syl.H), syl.COLS, syl.ROWS, syl.SQUARE_MM, max_rms_px=0.01)
        with self.assertRaisesRegex(core.SetupError, "different"):
            lens.calibrate(self.views, (syl.W, syl.H), 6, 6, syl.SQUARE_MM)

    def test_other_image_size_is_refused(self):
        L = lens.Lens(self.cal)
        L.check_size(syl.W, syl.H)
        with self.assertRaisesRegex(core.SetupError, "1280x720 .* 800x600"):
            L.check_size(1280, 720)

    def test_calibration_id_follows_the_values(self):
        args = (syl.K_TRUE, syl.D_TRUE, (syl.W, syl.H), 0.1, 9, 6, 25.0, 1.0, [])
        a, b = lens.to_record(*args), lens.to_record(*args)
        self.assertEqual(a["calibration_id"], b["calibration_id"])
        self.assertNotEqual(a["calibration_id"], lens.to_record(syl.K_TRUE, syl.D_TRUE * 0.5, *args[2:])["calibration_id"])

    def test_malformed_calibration_is_refused(self):
        good = json.loads(json.dumps(self.cal))
        lens.Lens(good)
        bad = []
        for change in (lambda r: r.update(kind="something_else"),
                       lambda r: r.update(camera_matrix=[[1, 0], [0, 1]]),
                       lambda r: r["camera_matrix"][0].__setitem__(0, float("nan")),
                       lambda r: r["camera_matrix"][0].__setitem__(0, -700.0),
                       lambda r: r.update(dist_coeffs=[0.1, 0.2, 0.3]),
                       lambda r: r["dist_coeffs"].__setitem__(0, float("inf")),
                       lambda r: r.update(image_size=[800]),
                       lambda r: r.update(image_size=[0, 600]),
                       lambda r: r.pop("calibration_id")):
            r = json.loads(json.dumps(self.cal))
            change(r)
            bad.append(r)
        for r in bad:
            with self.assertRaises(core.SetupError, msg=str(r)[:200]):
                lens.Lens(r)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(core.SetupError, "Cannot read"):
                lens.load(Path(d) / "missing.json")
            (Path(d) / "list.json").write_text("[1, 2]", encoding="utf-8")
            with self.assertRaisesRegex(core.SetupError, "not a JSON object"):
                lens.load(Path(d) / "list.json")


class LensMarkers(Base):
    """F07's correction in detection: markers seen through a distorting lens."""
    K = np.array([[900.0, 0, 640], [0, 900.0, 360], [0, 0, 1]])
    D = np.array([-0.2, 0.05, 0.0, 0.0, 0.0])

    def setUp(self):
        super().setUp()
        self.lens = lens.Lens(lens.to_record(self.K, self.D, (syn.W, syn.H), 0, 9, 6, 25.0, 1, []))

    def scene(self, base_mm=0.0):
        pos = dict(syn.HOME)
        pos["BASE"] = (pos["BASE"][0] + base_mm / syn.MM_PER_PX, pos["BASE"][1])
        ideal = syn.render(self.cfg, pos)
        return ideal, syl.distort_image(ideal, self.K, self.D)

    def test_corrected_centres_match_the_distortion_free_image(self):
        ideal, seen = self.scene()
        truth = core.detect(ideal, self.detector, self.cfg)
        fixed = core.detect(seen, self.detector, self.cfg, self.lens)
        plain = core.detect(seen, self.detector, self.cfg)
        worst_fixed = worst_plain = 0
        for i, d in truth.items():
            self.assertTrue(fixed[i]["usable"], i)
            worst_fixed = max(worst_fixed, math.hypot(fixed[i]["u"] - d["u"], fixed[i]["v"] - d["v"]))
            worst_plain = max(worst_plain, math.hypot(plain[i]["u"] - d["u"], plain[i]["v"] - d["v"]))
            self.assertAlmostEqual(fixed[i]["side"], d["side"], delta=0.2)
            np.testing.assert_allclose(fixed[i]["corners"], plain[i]["corners"], atol=1e-9,
                                       err_msg="corners stay in camera-image pixels")
        self.assertGreater(worst_plain, 5)
        self.assertLess(worst_fixed, 0.1)

    def test_displacement_with_and_without_correction(self):
        def measured(use_lens):
            det0 = core.detect(self.scene()[1], self.detector, self.cfg, self.lens if use_lens else None)
            z = core.ZeroCapture(self.cfg)
            while not z.add(det0):
                pass
            zero = z.finish()
            det = core.detect(self.scene(20.0)[1], self.detector, self.cfg, self.lens if use_lens else None)
            return {m["name"]: m["x_mm"] for m in core.displacements(det, zero, self.cfg)[0]}
        fixed, plain = measured(True), measured(False)
        self.assertAlmostEqual(fixed["BASE"], 20.0, delta=0.05)
        self.assertGreater(abs(plain["BASE"] - 20.0), 0.2, "without the correction the lens bends the result")


class LensCommands(unittest.TestCase):
    def setUp(self):
        self.old = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def test_calibrate_folder_rejects_other_size_and_keeps_old_file_on_failure(self):
        Path("boards").mkdir()
        for k, img in enumerate(boards(12)):
            syl.write_png(Path(f"boards/view_{k:02d}.png"), img)
        small = cv2.resize(boards(1)[0], (640, 480))
        syl.write_png(Path("boards/view_99_small.png"), small)
        Path("boards/notes.txt").write_text("not an image", encoding="utf-8")
        self.assertEqual(quiet(calibrate.main, ["boards", "--out", "cal.json"]), 0)
        cal = json.loads(Path("cal.json").read_text(encoding="utf-8"))
        self.assertEqual(cal["image_size"], [syl.W, syl.H])
        self.assertEqual(cal["views_used"], 12)
        self.assertEqual([r["name"] for r in cal["views_rejected"]], ["view_99_small.png"])
        self.assertIn("640x480", cal["views_rejected"][0]["reason"])
        self.assertEqual(cal["source"]["kind"], "images")
        self.assertEqual(lens.load("cal.json").id, cal["calibration_id"])
        before = Path("cal.json").read_bytes()
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(calibrate.main(["boards", "--out", "cal.json", "--max-rms", "0.001"]), 1)
            self.assertEqual(calibrate.main(["boards", "--out", "cal.json", "--min-views", "13"]), 1)
        self.assertIn("above the limit", err.getvalue())
        self.assertIn("at least 13", err.getvalue())
        self.assertEqual(Path("cal.json").read_bytes(), before, "a failed calibration keeps the earlier file")
        self.assertFalse(Path("cal.json.tmp").exists())

    def test_calibrate_from_video(self):
        writer = cv2.VideoWriter("board.avi", cv2.VideoWriter_fourcc(*"MJPG"), 4, (syl.W, syl.H))
        self.assertTrue(writer.isOpened())
        for img in boards(12):
            for _ in range(2):
                writer.write(cv2.cvtColor(img, cv2.COLOR_GRAY2BGR))
        writer.release()
        self.assertEqual(quiet(calibrate.main, ["board.avi", "--out", "cal.json"]), 0)
        cal = json.loads(Path("cal.json").read_text(encoding="utf-8"))
        self.assertEqual(cal["source"]["kind"], "video")
        self.assertEqual(cal["views_used"], 12)
        self.assertEqual(cal["images_tried"], 12, "one frame every 0.5 s of a 4 fps video")
        self.assertAlmostEqual(cal["camera_matrix"][0][0] / syl.K_TRUE[0, 0], 1, delta=0.02)

    def test_calibrate_argument_errors(self):
        for argv in ([], ["boards", "--camera", "0"], ["boards", "--seconds", "5"],
                     ["boards", "--cols", "6", "--rows", "6"], ["boards", "--square-mm", "0"]):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(calibrate.main(argv), 1, argv)

    def test_make_board(self):
        ops = make_board.board_ops(9, 6, 25, make_board.PAGES["a4"])
        self.assertEqual(sum(o.endswith(" re f") for o in ops), 35)
        with self.assertRaisesRegex(core.SetupError, "does not fit"):
            make_board.board_ops(9, 6, 30, make_board.PAGES["a4"])
        self.assertEqual(quiet(make_board.main, ["--out", "board.pdf"]), 0)
        pdf = Path("board.pdf").read_bytes()
        self.assertTrue(pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"--cols 9 --rows 6 --square-mm 25", pdf)
        self.assertEqual(quiet(make_board.main, ["--square-mm", "40", "--out", "big.pdf"]), 1)

    def test_track_with_calibration(self):
        quiet(syn.main)
        common = ["synthetic.mp4", "--ref-mm", str(syn.REF_MM), "--zero-at", "0", "--no-window"]
        K = np.array([[1000.0, 0, 640], [0, 1000.0, 360], [0, 0, 1]])
        flat = lens.to_record(K, np.zeros(5), (syn.W, syn.H), 0.05, 9, 6, 25, 1, [])
        small = lens.to_record(syl.K_TRUE, syl.D_TRUE, (syl.W, syl.H), 0.05, 9, 6, 25, 1, [])
        Path("flat.json").write_text(json.dumps(flat), encoding="utf-8")
        Path("small.json").write_text(json.dumps(small), encoding="utf-8")
        self.assertEqual(quiet(track.main, [*common, "--trial-id", "plain"]), 0)
        self.assertEqual(quiet(track.main, [*common, "--trial-id", "flat", "--calibration", "flat.json"]), 0)

        def records(t):
            return [json.loads(s) for s in Path(f"trials/{t}/measurements.jsonl").read_text(encoding="utf-8").splitlines()]
        plain, flat = records("plain"), records("flat")
        self.assertEqual(len(plain), len(flat))
        for a, b in zip(plain, flat):
            self.assertEqual(sorted(a), sorted(b), "the record schema does not change")
            for ma, mb in zip(a["markers"], b["markers"]):
                self.assertEqual(ma["valid"], mb["valid"])
                if ma["valid"]:
                    self.assertAlmostEqual(ma["x_mm"], mb["x_mm"], delta=1e-6)
        meta = json.loads(Path("trials/flat/metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["lens_correction"], "corner_points")
        self.assertEqual(meta["calibration"]["calibration_id"], lens.load("flat.json").id)
        meta = json.loads(Path("trials/plain/metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["lens_correction"], "none")
        self.assertNotIn("calibration", meta)

        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(track.main([*common, "--trial-id", "small", "--calibration", "small.json"]), 1)
            self.assertEqual(track.main([*common, "--trial-id", "none", "--calibration", "missing.json"]), 1)
        self.assertIn("1280x720", err.getvalue())
        self.assertIn("800x600", err.getvalue())
        self.assertIn("Cannot read calibration", err.getvalue())
        self.assertFalse(Path("trials/small").exists(), "nothing is written when the size does not match")


def moving_scene(cfg, t, exposure=0.0, amp_px=30, freq_hz=2.0, hide=(), sub=8):
    """The synthetic scene with every target swinging amp_px at freq_hz; with an exposure (s), each
    frame is the mean of `sub` instants across it, as a camera blurs a moving marker."""
    times = [t] if exposure == 0 else [t + exposure * (k / (sub - 1) - 0.5) for k in range(sub)]
    total = 0.0
    for tt in times:
        dx = amp_px * math.sin(2 * math.pi * freq_hz * tt)
        pos = {n: (u + (dx if n in cfg["targets"] else 0), v) for n, (u, v) in syn.HOME.items() if n not in hide}
        total = total + syn.render(cfg, pos).astype(float)
    return np.clip(total / len(times), 0, 255).astype(np.uint8)


class CaptureCheck(unittest.TestCase):
    """check_video.py / quality.py: is a recording good enough to measure acceleration?"""

    def setUp(self):
        self.cfg = core.load_config(HERE / "config.json")
        self.detector = core.make_detector(self.cfg)

    def check(self, images, fps=30.0, numbers=None, times=None):
        c = quality.CaptureCheck(self.cfg, fps)
        for j, g in enumerate(images):
            n = j if numbers is None else numbers[j]
            c.add(n, n * 1000 / fps if times is None else times[j], g, core.detect(g, self.detector, self.cfg))
        return c.report()

    def test_still_video_is_suitable_and_fast_video_is_not(self):
        with tempfile.TemporaryDirectory() as d:
            got = {}
            for name in ("Durgun_Module3", "Hizli_Hareket_Module3"):
                out = Path(d) / f"{name}.json"
                code = quiet(check_video.main, [str(HERE / "videos" / f"{name}.MOV"), "--json", str(out)])
                got[name] = (code, json.loads(out.read_text(encoding="utf-8")))
        code, still = got["Durgun_Module3"]
        self.assertEqual((code, still["suitable"], still["problems"]), (0, True, []))
        self.assertEqual(still["timing"]["frames_missing"], 0)
        self.assertAlmostEqual(still["timing"]["fps"], 30.0, places=2)
        self.assertTrue(any("60 fps" in n for n in still["notes"]), "30 fps: 60 fps is recommended")
        for name, t in still["targets"].items():
            self.assertEqual((t["acceleration_usable"], t["lost_frames"]), (1.0, {}), name)
        self.assertEqual(still["worst_moments"], [])
        code, fast = got["Hizli_Hareket_Module3"]
        self.assertEqual((code, fast["suitable"]), (2, False))
        for name, t in fast["targets"].items():
            self.assertLess(t["acceleration_usable"], quality.MIN_USABLE, name)
            self.assertIn("blur", t["lost_frames"], name)
        self.assertGreater(fast["markers"]["BASE"]["soft"], 0.1, "blurred while it moves")
        self.assertEqual(fast["markers"]["REF_LEFT"]["soft"], 0.0, "references stay still and sharp")
        # A hand covers BASE for about 2.5 s at 5-7 s (seen in the video): hidden, not blur.
        self.assertGreater(fast["targets"]["BASE"]["lost_frames"]["hidden"], 60)
        self.assertEqual(len(fast["worst_moments"]), quality.WORST)
        self.assertEqual(fast["worst_moments"][0]["markers"]["BASE"], "hidden")
        self.assertLessEqual(fast["worst_moments"][0]["start_s"], 5.0)

    def test_synthetic_motion_blur_is_caught(self):
        frames = [j / 30 for j in range(60)]
        sharp = self.check([moving_scene(self.cfg, t) for t in frames])
        self.assertTrue(sharp["suitable"], sharp["problems"])
        blurred = self.check([moving_scene(self.cfg, t, exposure=1 / 30) for t in frames])
        self.assertFalse(blurred["suitable"])
        self.assertEqual(len(blurred["problems"]), 4, blurred["problems"])
        for p in blurred["problems"]:
            self.assertIn("Most lost frames: blur", p)
            self.assertIn("shorter exposure", p)
        for name, t in blurred["targets"].items():
            self.assertLess(t["acceleration_usable"], quality.MIN_USABLE, name)
            self.assertEqual(list(t["lost_frames"]), ["blur"], name)
            self.assertGreater(blurred["markers"][name]["soft"], 0.3, name)
        for name in self.cfg["references"]:
            self.assertEqual(blurred["markers"][name]["soft"], 0.0, name)
        self.assertTrue(blurred["worst_moments"])

    def test_hidden_marker_and_hidden_reference(self):
        still = syn.render(self.cfg, syn.HOME)
        no_f3 = syn.render(self.cfg, {n: p for n, p in syn.HOME.items() if n != "FLOOR_3"})
        no_ref = syn.render(self.cfg, {n: p for n, p in syn.HOME.items() if n != "REF_RIGHT"})
        images = [no_f3 if 20 <= j < 30 else no_ref if 45 <= j < 47 else still for j in range(60)]
        r = self.check(images)
        f3 = r["targets"]["FLOOR_3"]
        self.assertEqual(f3["lost_frames"], {"hidden": 10, "reference": 2})
        self.assertEqual(f3["position_usable"], round(48 / 60, 4))
        # 10 hidden frames remove 10 + 2 x 3 accelerations, the reference loss 2 + 2 x 3 (window 7 frames)
        self.assertEqual(f3["acceleration_usable"], round((54 - 16 - 8) / 54, 4))
        self.assertEqual(r["targets"]["BASE"]["lost_frames"], {"reference": 2})
        self.assertEqual(r["targets"]["BASE"]["acceleration_usable"], round(46 / 54, 4))
        self.assertFalse(r["suitable"])
        self.assertTrue(any(p.startswith("FLOOR_3:") and "hidden" in p for p in r["problems"]), r["problems"])
        worst = r["worst_moments"]
        self.assertEqual((worst[0]["frames"], worst[0]["markers"]), ([20, 29], {"FLOOR_3": "hidden"}))
        self.assertEqual(worst[1]["frames"], [45, 46])
        self.assertEqual(worst[1]["markers"], {"REF_RIGHT": "hidden"})
        self.assertEqual(r["markers"]["FLOOR_3"]["found"], round(50 / 60, 4))

        never = self.check([no_f3] * 12)
        self.assertTrue(any("FLOOR_3 (ID 23) was never found" in p for p in never["problems"]), never["problems"])
        short = self.check([still] * 5)
        self.assertFalse(short["suitable"])
        self.assertIn("too short", short["problems"][0])

    def test_frame_rate_and_timing(self):
        still = syn.render(self.cfg, syn.HOME)
        r = self.check([still] * 120, fps=60.0)
        self.assertEqual((r["suitable"], r["notes"]), (True, []))
        self.assertEqual(r["timing"]["fps"], 60.0)

        slow = self.check([still] * 30, fps=15.0)
        self.assertTrue(any("too low" in p for p in slow["problems"]), slow["problems"])

        # 3 frames missing (numbers 40-42) and 3 uneven steps among 100 frames
        numbers = [j for j in range(103) if not 40 <= j <= 42]
        times = [n * 1000 / 30 + (12.0 if n in (10, 60, 80) else 0.0) for n in numbers]
        r = self.check([still] * 100, numbers=numbers, times=times)
        t = r["timing"]
        self.assertEqual((t["frames_missing"], t["irregular_steps"]), (3, 6))
        self.assertTrue(any("Frame times are uneven" in p for p in r["problems"]), r["problems"])
        # the missing frames are a gap: accelerations within 3 frames of it are lost
        self.assertEqual(r["targets"]["BASE"]["acceleration_usable"], round((97 - 6 - 3) / 97, 4))
        c, det = quality.CaptureCheck(self.cfg, 30), core.detect(still, self.detector, self.cfg)
        c.add(5, 0.0, still, det)
        with self.assertRaises(ValueError):
            c.add(5, 33.3, still, det)

    def test_camera_check(self):
        cam = FakeCamera(still_images(40), fps=30.0)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "check.json"
            with mock.patch.object(sources, "open_capture", lambda index, api: cam):
                code = quiet(check_video.main, ["--camera", "1", "--seconds", "30", "--json", str(out)])
            r = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(code, 0 if r["suitable"] else 2)
        # The fake camera paces itself with sleep; a busy shared computer wakes it late, so it really
        # delivers fewer than 30 frames a second (22 fps seen on a macOS runner) and the check may
        # rightly call that too slow. Anything else would be a fault.
        self.assertGreater(r["timing"]["fps"], 10)
        self.assertLess(r["timing"]["fps"], 31)
        for p in r["problems"]:
            self.assertTrue(p.startswith("Frame rate"), r["problems"])
        for name, t in r["targets"].items():
            self.assertEqual((t["acceleration_usable"], t["lost_frames"]), (1.0, {}), name)
        self.assertEqual(r["frames"], 39, "the frame read at opening only checks the camera")
        self.assertEqual(r["timing"]["basis"], "host_clock_fitted")
        self.assertEqual((r["timing"]["frames_missing"], r["timing"]["frames_dropped"]), (0, 0))
        self.assertIn("stamp_lateness_ms", r["timing"])
        self.assertEqual(r["source"]["camera"]["index"], 1)
        self.assertTrue(cam.released)

    def test_argument_errors(self):
        for argv in ([], ["a.mp4", "--camera", "0"], ["a.mp4", "--width", "640"],
                     ["--camera", "0", "--assume-fps", "30"], ["--camera", "0", "--seconds", "0"],
                     [str(HERE / "missing.mp4")]):
            self.assertEqual(quiet(check_video.main, argv), 1, argv)


def _signal(t):
    """A smooth, non-periodic test acceleration (m/s2)."""
    return (0.8 * np.sin(2 * np.pi * 0.7 * t) + 0.5 * np.sin(2 * np.pi * 1.9 * t + 1)
            + 0.3 * np.sin(2 * np.pi * 3.1 * t + 2))


class CompareSine(unittest.TestCase):
    """compare.py sine: a crank's sine position gives the acceleration A (2 pi f)^2 to check."""

    def crank(self, gain=0.97, f=2.0, amp=9.0, fps=30.0):
        t = np.arange(int(30 * fps)) / fps
        moving = (t >= 5) & (t < 25)
        rng = np.random.default_rng(1)
        x = np.where(moving, amp * np.sin(2 * np.pi * f * (t - 5)), 0.0) + rng.normal(0, 0.01, t.size)
        a = np.where(moving, -gain * amp * (2 * np.pi * f) ** 2 * np.sin(2 * np.pi * f * (t - 5)) / 1000, 0.0)
        a = a + rng.normal(0, 0.01, t.size)
        x[400:404] = np.nan                # invalid frames are left out, never filled
        a[300:310] = np.nan
        return t, x, a

    def test_finds_segment_frequency_and_amplitude(self):
        import comparison
        t, x, a = self.crank()
        r = comparison.sine_check(t, x, a, gain=lambda f: 0.97, nominal_hz=2.0, nominal_mm=9.0)
        self.assertEqual(r["reason"], "ok")
        s0, s1 = r["segment_s"]
        self.assertTrue(5.0 <= s0 < 6.0 and 24.0 < s1 <= 25.0, r["segment_s"])
        self.assertAlmostEqual(r["hz"], 2.0, delta=0.002)
        self.assertAlmostEqual(r["amplitude_mm"], 9.0, delta=0.05)
        expected = 9.0 * (2 * np.pi * 2.0) ** 2 / 1000
        self.assertAlmostEqual(r["expected_accel_amplitude_m_s2"], expected, delta=0.01 * expected)
        self.assertAlmostEqual(r["ratio"], 0.97, delta=0.01)
        self.assertAlmostEqual(r["ratio_after_filter_gain"], 1.0, delta=0.01)
        self.assertLess(abs(r["phase_error_deg"]), 2.0)
        self.assertAlmostEqual(r["nominal"]["camera_over_nominal"], 0.97, delta=0.01)
        self.assertEqual(r["valid_position"], r["frames"] - 4)

    def test_given_segment_and_wrong_sign(self):
        import comparison
        t, x, a = self.crank()
        r = comparison.sine_check(t, x, -a, start_s=6, end_s=20)
        self.assertEqual(r["segment"], "given")
        self.assertEqual(r["segment_s"], [6.0, 20.0])
        self.assertGreater(abs(r["phase_error_deg"]), 170)     # acceleration with x: sign error shows

    def test_still_target_has_no_result(self):
        import comparison
        t = np.arange(300) / 30
        x = np.random.default_rng(2).normal(0, 0.01, t.size)
        r = comparison.sine_check(t, x, x / 1000)
        self.assertEqual(r["reason"], "no_motion")
        self.assertIsNone(r["segment_s"])

    def test_fit_needs_valid_points(self):
        import comparison
        t = np.arange(100) / 30
        y = np.full(t.size, np.nan)
        y[:10] = 1.0
        r = comparison.fit_sine(t, y)
        self.assertEqual(r["reason"], "too_few_points")
        self.assertIsNone(r["amplitude"])


class CompareReference(unittest.TestCase):
    """compare.py accel/position: shift by cross-correlation, gain, error against a reference."""

    def pair(self, lag=0.137, gain=0.9, sign=1.0):
        rng = np.random.default_rng(3)
        t_cam = np.arange(0, 30, 1 / 30) + rng.uniform(0, 0.002, 900)       # camera, 30 fps
        cam = gain * _signal(t_cam) + rng.normal(0, 0.01, t_cam.size)
        cam[200:215] = np.nan                                            # a gap: null, never 0
        t_ref = np.arange(-3, 34, 0.01)                                  # accelerometer, 100 Hz
        ref = sign * _signal(t_ref - lag) + rng.normal(0, 0.01, t_ref.size)
        return t_cam, cam, t_ref, ref

    def test_known_delay_and_gain(self):
        import comparison
        for lag in (0.137, -0.4, 1.25):
            t_cam, cam, t_ref, ref = self.pair(lag=lag)
            r, on_cam = comparison.compare_series(t_cam, cam, t_ref, ref, max_lag_s=2.0)
            self.assertEqual(r["reason"], "ok")
            self.assertLess(abs(r["lag_s"] - lag), 1 / 30, f"lag {lag}: {r['lag_s']}")   # +-1 frame
            self.assertLess(abs(r["lag_s"] - lag), 0.005)
            self.assertAlmostEqual(r["gain"], 0.9, delta=0.018)                          # +-2 %
            self.assertGreater(r["correlation"], 0.99)
            self.assertLess(r["rms_error_after_gain"], 0.03)
            self.assertTrue(np.isnan(on_cam[200:215]).sum() == 0)        # reference itself is there
            self.assertEqual(r["samples"], int(np.isfinite(cam).sum()))
            cm = comparison.clock_map(r["lag_s"], 1 / 30)
            self.assertAlmostEqual(cm["offset_ms"], r["lag_s"] * 1000)
            self.assertEqual(cm["scale"], 1.0)

    def test_reference_pointing_the_other_way(self):
        import comparison
        t_cam, cam, t_ref, ref = self.pair(sign=-1.0)
        r, _ = comparison.compare_series(t_cam, cam, t_ref, ref)
        self.assertLess(r["correlation"], -0.99)
        self.assertAlmostEqual(r["gain"], -0.9, delta=0.018)
        self.assertIn("other way", r["warnings"][0])

    def test_repeating_motion_is_flagged(self):
        import comparison
        t_cam = np.arange(0, 20, 1 / 30)
        t_ref = np.arange(-2, 22, 0.01)
        w = 2 * np.pi * 2.0
        r, _ = comparison.compare_series(t_cam, np.sin(w * t_cam), t_ref, np.sin(w * (t_ref - 0.1)), max_lag_s=0.6)
        self.assertAlmostEqual(r["lag_s"], 0.1, delta=0.005)
        self.assertIn(-0.4, r["other_matching_lags_s"])                  # a whole 0.5 s period away
        self.assertIn("whole period", r["warnings"][-1])
        env = np.clip(t_cam - 5, 0, 1) * np.clip(15 - t_cam, 0, 1)        # still, crank, still
        env_ref = np.clip(t_ref - 0.1 - 5, 0, 1) * np.clip(15 - t_ref + 0.1, 0, 1)
        r, _ = comparison.compare_series(t_cam, env * np.sin(w * t_cam), t_ref,
                                         env_ref * np.sin(w * (t_ref - 0.1)), max_lag_s=0.6)
        self.assertAlmostEqual(r["lag_s"], 0.1, delta=0.005)
        self.assertEqual(r["other_matching_lags_s"], [])

    def test_no_overlap_gives_none(self):
        import comparison
        t_cam, cam, _, _ = self.pair()
        t_ref = np.arange(100, 130, 0.01)
        r, on_cam = comparison.compare_series(t_cam, cam, t_ref, _signal(t_ref))
        self.assertEqual(r["reason"], "no_overlap")
        self.assertIsNone(r["lag_s"])
        self.assertIsNone(r["gain"])
        self.assertTrue(np.isnan(on_cam).all())

    def test_interpolation_keeps_gaps(self):
        import comparison
        t = np.arange(10) * 0.01
        y = np.arange(10.0)
        y[4:7] = np.nan
        out = comparison.interp_valid(t, y, [0.0, 0.025, 0.05, 0.085, 0.2], max_gap_s=0.025)
        self.assertEqual(out[0], 0.0)
        self.assertAlmostEqual(out[1], 2.5)
        self.assertTrue(np.isnan(out[2]))      # inside the gap
        self.assertAlmostEqual(out[3], 8.5)
        self.assertTrue(np.isnan(out[4]))      # past the end

    def test_smoothing_keeps_slow_signal(self):
        import comparison
        t = np.arange(0, 10, 0.01)
        noisy = _signal(t) + np.random.default_rng(4).normal(0, 0.2, t.size)
        sm = comparison.smooth(t, noisy, 0.11, 4)
        inner = slice(20, -20)
        self.assertLess(np.sqrt(np.mean((sm[inner] - _signal(t)[inner]) ** 2)), 0.08)


class CompareReaders(unittest.TestCase):
    """Reference files: phyphox CSV (separators and decimal commas vary), Module 2 NDJSON, encoder CSV."""

    def write(self, d, name, text):
        p = Path(d) / name
        p.write_text(text, encoding="utf-8", newline="")
        return p

    def test_reads_module2_capture(self):
        import compare
        path = HERE.parent / "M4-digital-twin" / "test-data" / "m2" / "imu_capture.ndjson"
        if not path.is_file():
            self.skipTest("Module 4 test data not present")
        valid = total = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r["type"] == "measurement":
                s = next(s for s in r["sensors"] if s["id"] == "BASE")
                total += 1
                valid += bool(s["valid"])
        t, a, label = compare.read_m2(path, "BASE")
        self.assertEqual(t.size, total)
        self.assertEqual(int(np.isfinite(a).sum()), valid)
        self.assertGreater(valid, 1000)
        self.assertTrue((np.diff(t) > 0).all())
        self.assertAlmostEqual(float(np.median(np.diff(t))), 0.01, delta=0.001)    # ~100 Hz
        self.assertIn("BASE", label)
        with self.assertRaises(compare.InputError) as e:
            compare.read_m2(path, "FLOOR_9")
        self.assertIn("STAGE", str(e.exception))

    def test_reads_phyphox_comma_and_semicolon(self):
        import compare
        with tempfile.TemporaryDirectory() as d:
            p1 = self.write(d, "a.csv", '"Time (s)","Linear Acceleration x (m/s^2)","Linear Acceleration y (m/s^2)"\n'
                                        '0.000E0,1.5E-1,9\n1.0E-2,,9\n2.0E-2,-2.5E-1,9\n')
            t, a, label = compare.read_phyphox(p1)
            np.testing.assert_allclose(t, [0, 0.01, 0.02])
            self.assertEqual(a[0], 0.15)
            self.assertTrue(np.isnan(a[1]))                      # empty cell: null, not 0
            self.assertIn("Linear Acceleration x", label)
            p2 = self.write(d, "b.csv", '"Time (s)";"Acceleration x (m/s^2)";"Acceleration z (m/s^2)"\n'
                                        '0,000;0,5;9,8\n0,010;-1,25;9,8\n')
            t, a, _ = compare.read_phyphox(p2)
            np.testing.assert_allclose(t, [0, 0.01])
            np.testing.assert_allclose(a, [0.5, -1.25])
            p3 = self.write(d, "c.csv", "time_ms\tax\n0\t1\n10\t2\n")
            t, a, _ = compare.read_phyphox(p3, column="ax")
            np.testing.assert_allclose(t, [0, 0.01])
            with self.assertRaises(compare.InputError):
                compare.read_phyphox(self.write(d, "d.csv", "a,b\n1,2\n"))

    def test_reads_position_csv(self):
        import compare
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d, "enc.csv", "t_s,x_mm,counts\n0.00,1.0,60\n0.01,1.5,90\n0.02,nan,0\n")
            t, x, label = compare.read_position_csv(p)
            np.testing.assert_allclose(t, [0, 0.01, 0.02])
            np.testing.assert_allclose(x[:2], [1.0, 1.5])
            self.assertTrue(np.isnan(x[2]))
            self.assertIn("x_mm", label)


class CompareRigid(Base):
    """compare.py rigid: targets on one rigid card, with no accelerometer."""

    def test_across_axis_positions_from_frames(self):
        import comparison
        zero = self.zero()
        across = comparison.across_axis_mm([self.see(), self.see()], self.cfg, zero)
        ref_v = syn.HOME["REF_LEFT"][1]
        for n in self.cfg["targets"]:
            self.assertAlmostEqual(across[n], (syn.HOME[n][1] - ref_v) * syn.MM_PER_PX, delta=0.2, msg=n)

    def card(self, noise=0.005):
        names = ["BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3"]
        across = {"BASE": 100.0, "FLOOR_1": 30.0, "FLOOR_2": -40.0, "FLOOR_3": -110.0}
        Y = np.array([across[n] for n in names])
        t = np.arange(0, 20, 1 / 30)
        rng = np.random.default_rng(5)
        xc, theta = 20 * np.sin(2 * np.pi * 0.5 * t), 0.03 * np.sin(2 * np.pi * 0.9 * t)      # mm, rad
        ac = -20 * (2 * np.pi * 0.5) ** 2 * np.sin(2 * np.pi * 0.5 * t) / 1000
        alpha = -0.03 * (2 * np.pi * 0.9) ** 2 * np.sin(2 * np.pi * 0.9 * t)                 # rad/s2
        X = xc[:, None] + theta[:, None] * (Y - Y.mean())[None, :]
        A = ac[:, None] + alpha[:, None] * (Y - Y.mean())[None, :] / 1000 + rng.normal(0, noise, (t.size, 4))
        A[50:60, 2] = np.nan
        return names, across, X, A, alpha

    def test_turning_explains_differences(self):
        import comparison
        names, across, X, A, alpha = self.card()
        r = comparison.rigid_card(names, across, X, A)
        self.assertEqual(r["reason"], "ok")
        rot = r["rotation"]
        self.assertEqual(rot["frames"], A.shape[0] - 10)
        self.assertAlmostEqual(rot["error_estimate_m_s2"], 0.005, delta=0.001)
        self.assertAlmostEqual(rot["residual_rms_moving_m_s2"], rot["residual_rms_all_m_s2"], delta=0.001)
        self.assertGreater(rot["share_of_differences_explained"], 0.95)
        self.assertAlmostEqual(rot["angle_deg_max"], np.degrees(0.03), delta=0.01)
        self.assertAlmostEqual(rot["angular_accel_peak_rad_s2"], np.abs(alpha).max(), delta=0.1 * np.abs(alpha).max())
        dv = r["diff_vs_distance"]
        self.assertGreater(dv["correlation"], 0.95)
        self.assertGreater(dv["rms_diff_per_100_mm_m_s2"], 0)
        far = next(p for p in r["pairs"] if p["pair"] == ["BASE", "FLOOR_3"])
        self.assertAlmostEqual(far["distance_mm"], 210.0)
        self.assertEqual(r["across_from_centre_mm"]["BASE"], 105.0)

    def test_still_card_differences_are_noise(self):
        import comparison
        names, across, X, A, _ = self.card()
        A = np.random.default_rng(6).normal(0, 0.005, A.shape)
        r = comparison.rigid_card(names, across, X * 0, A)
        for p in r["pairs"]:
            self.assertAlmostEqual(p["rms_diff_m_s2"], 0.005 * np.sqrt(2), delta=0.001)

    def test_targets_in_a_line_have_no_rotation_fit(self):
        import comparison
        names, across, X, A, _ = self.card()
        r = comparison.rigid_card(names, {n: 5.0 for n in names}, X, A)
        self.assertIsNone(r["rotation"])
        self.assertIsNotNone(r["pairs"][0]["rms_diff_m_s2"])


class CompareCommand(unittest.TestCase):
    """compare.py end to end on a trial folder."""

    def mock_trial(self, d, freq=2.0):
        cfg = core.load_config(HERE / "config.json")
        amps = {"BASE": 9.0, "FLOOR_1": 9.0, "FLOOR_2": 9.0, "FLOOR_3": 9.0}
        recs = list(core.make_mock_records(cfg, "mock", 12.0, 30.0, amps, freq, losses=[("BASE", 4.0, 4.2)]))
        folder = Path(d) / "mock"
        folder.mkdir()
        text = "".join(json.dumps(r) + "\n" for r in recs)
        (folder / "measurements.jsonl").write_text(text, encoding="utf-8", newline="")
        meta = {"config": cfg, "acceleration": {"nominal_fps": 30.0, "half_window_s": cfg["accel_half_window_s"],
                                                "poly_order": cfg["accel_poly_order"]}}
        (folder / "metadata.json").write_text(json.dumps(meta), encoding="utf-8", newline="")
        return folder

    def run_cmd(self, argv):
        import compare
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = compare.main(argv)
        return code, out.getvalue()

    def test_sine_reference_and_rigid_modes(self):
        with tempfile.TemporaryDirectory() as d:
            folder = self.mock_trial(d)
            code, text = self.run_cmd(["sine", str(folder), "--crank-hz", "2", "--crank-mm", "9"])
            self.assertEqual(code, 0, text)
            self.assertIn("ratio", text)
            self.assertTrue((folder / "compare_sine.png").is_file())

            t = np.arange(-1, 14, 0.01)              # reference clock 0.15 s behind, phone X reversed
            w = 2 * np.pi * 2.0
            ref = -(-9.0 * w * w * np.sin(w * (t - 0.15)) / 1000)
            lines = ["Time (s),Linear Acceleration x (m/s^2)"] + [f"{a:.4f},{b:.6f}" for a, b in zip(t, ref)]
            phy = Path(d) / "phone.csv"
            phy.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
            code, text = self.run_cmd(["accel", str(folder), str(phy), "--sign", "-1", "--max-lag-s", "0.3"])
            self.assertEqual(code, 0, text)
            enc = Path(d) / "enc.csv"
            rows = "".join(f"{1000 * a:.1f},{9.0 * np.sin(w * (a - 0.1)) + 2:.5f}\n" for a in t)
            enc.write_text("t_ms,x_mm\n" + rows, encoding="utf-8", newline="")
            code, text = self.run_cmd(["position", str(folder), str(enc), "--max-lag-s", "0.2",
                                       "--m3-time", "source_t_ms"])       # mock: same as t_ms
            self.assertEqual(code, 0, text)
            code, text = self.run_cmd(["position", str(folder), str(enc), "--m3-time", "capture_unix_ms"])
            self.assertEqual(code, 1)                                     # only live trials have it
            self.assertIn("capture_unix_ms", text)
            code, text = self.run_cmd(["rigid", str(folder), "--across-mm",
                                       "BASE=100,FLOOR_1=30,FLOOR_2=-40,FLOOR_3=-110", "--no-plot"])
            self.assertEqual(code, 0, text)

            rep = json.loads((folder / "compare_report.json").read_text(encoding="utf-8"))
            self.assertIs(rep["validated"], False)
            self.assertEqual(rep["trial_id"], "mock")
            s = rep["sine"]
            self.assertAlmostEqual(s["hz"], 2.0, delta=0.002)
            self.assertAlmostEqual(s["ratio"], 1.0, delta=0.01)          # mock acceleration is exact
            self.assertAlmostEqual(s["nominal"]["camera_over_nominal"], 1.0, delta=0.01)
            a = rep["accel"]
            self.assertAlmostEqual(a["lag_s"], 0.15, delta=1 / 30)
            self.assertEqual(a["other_matching_lags_s"], [])     # a period (0.5 s) is outside +-0.3 s
            self.assertAlmostEqual(a["gain"], 1.0, delta=0.03)          # smoothed like the camera's window
            self.assertGreater(a["correlation"], 0.99)
            self.assertEqual(a["reference_sign"], -1.0)
            self.assertAlmostEqual(a["clock_map_suggestion"]["offset_ms"], a["lag_s"] * 1000)
            p = rep["position"]
            self.assertEqual(p["camera_time"], "source_t_ms")
            self.assertAlmostEqual(p["lag_s"], 0.1, delta=1 / 30)
            self.assertAlmostEqual(p["gain"], 1.0, delta=0.02)
            self.assertAlmostEqual(p["offset"], -2.0, delta=0.05)
            r = rep["rigid"]
            self.assertEqual(r["across_from"], "given with --across-mm")
            self.assertLess(r["rotation"]["residual_rms_all_m_s2"], 1e-9)   # same motion everywhere
            self.assertFalse((folder / "compare_rigid.png").exists())

    def test_bad_input_stops_with_a_message(self):
        with tempfile.TemporaryDirectory() as d:
            folder = self.mock_trial(d)
            code, text = self.run_cmd(["sine", str(folder), "--target", "ROOF"])
            self.assertEqual(code, 1)
            self.assertIn("ROOF", text)
            code, text = self.run_cmd(["rigid", str(folder), "--across-mm", "BASE=1"])
            self.assertEqual(code, 1)
            self.assertIn("FLOOR_1", text)
            code, text = self.run_cmd(["sine", str(Path(d) / "nothing")])
            self.assertEqual(code, 1)
            self.assertFalse((Path(d) / "nothing").exists())

    def test_known_motion_video_is_a_rigid_card(self):
        """The five demo targets sit on one card pushed by hand: their differing peaks
        (0.87 -> 1.91 m/s2 going up the card) come from the card turning."""
        trial = HERE / "results" / "Bilinen_Hareket_Module3"
        with tempfile.TemporaryDirectory() as d:
            code, text = self.run_cmd(["rigid", str(trial), "--out", d, "--no-plot"])
            self.assertEqual(code, 0, text)
            r = json.loads((Path(d) / "compare_report.json").read_text(encoding="utf-8"))["rigid"]
        across = r["across_mm"]
        self.assertGreater(across["BASE"], across["FLOOR_1"])
        self.assertGreater(across["FLOOR_2"], across["FLOOR_3"])
        self.assertAlmostEqual(across["BASE"] - across["FLOOR_3"], 212.7, delta=2.0)
        peaks = [r["peak_abs_m_s2"][n] for n in ("BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3")]
        self.assertEqual(peaks, sorted(peaks))
        rot = r["rotation"]
        self.assertGreater(rot["share_of_differences_explained"], 0.98)
        self.assertLess(rot["residual_rms_all_m_s2"], 0.01)
        self.assertLess(rot["residual_rms_moving_m_s2"], 0.02)
        self.assertGreater(rot["frames_moving"], 100)
        self.assertGreater(max(abs(rot["angle_deg_min"]), abs(rot["angle_deg_max"])), 1.0)
        self.assertGreater(r["diff_vs_distance"]["correlation"], 0.9)


DOC_SOURCE = HERE.parent / "docs" / "Computer Vision & Tracking" / "source"


def load_doc_builder():
    import importlib.util
    spec = importlib.util.spec_from_file_location("doc_build", DOC_SOURCE / "build.py")
    module = importlib.util.module_from_spec(spec)
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True   # no __pycache__ in docs/
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    return module


class Documents(unittest.TestCase):
    """The HTML sources of the Module 3 documents and the script that prints them to PDF."""

    @classmethod
    def setUpClass(cls):
        cls.builder = load_doc_builder()
        cls.texts = {name: (DOC_SOURCE / f"{name}.html").read_text(encoding="utf-8")
                     for name in cls.builder.DOCUMENTS}

    def test_documents_listed(self):
        self.assertIn("Strata_Module3_Documentation_Rev3", self.builder.DOCUMENTS)
        self.assertIn("Module3_Progress_Report_Rev3", self.builder.DOCUMENTS)

    def test_documents_read_as_finished(self):
        """No placeholder, empty result cell or draft label: each document is complete as of its date."""
        import re
        for name, text in self.texts.items():
            low = text.lower()
            for word in ["todo", "to be filled", "draft", "placeholder", "tbd"]:
                self.assertNotIn(word, low, f"{name}: {word}")
            cells = re.findall(r"<td[^>]*>(.*?)</td>", text, re.S)
            for cell in cells:
                bare = re.sub(r"<[^>]+>", "", cell).strip()
                self.assertNotIn(bare, ["", "—", "-", "–", "…"], f"{name}: empty result cell")

    def planned_tests(self):
        import re
        text = self.texts["Strata_Module3_Documentation_Rev3"]
        m = re.search(r'<h3 id="planned">[^<]*Planned Tests</h3>(.*?)(?=<h2 )', text, re.S)
        self.assertIsNotNone(m, "no Planned tests section")
        rows = re.findall(r'<tr id="(T\d+)">(.*?)</tr>', m.group(1), re.S)
        return text, m.group(1), rows

    def test_planned_tests_section(self):
        """Every rig or camera test is in one section, with what will be done, the tool and the acceptance
        criterion, in the future tense and with no figures; the progress table points to it."""
        import re
        text, section, rows = self.planned_tests()
        self.assertGreaterEqual(len(rows), 6)
        ids = [t for t, _ in rows]
        self.assertEqual(ids, [f"T{i}" for i in range(1, len(ids) + 1)])
        for tid, row in rows:
            cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
            self.assertEqual(len(cells), 4, tid)
            what, tools, accept = (re.sub(r"<[^>]+>", "", c) for c in cells[1:])
            self.assertIn(" will ", f" {what} ", tid)
            self.assertRegex(tools, r"\.py", tid)
            self.assertRegex(accept, r"\b(will|must)\b", tid)
        for tool in ["compare.py", "check_video.py", "session.py"]:
            self.assertIn(tool, section)
        plain = re.sub(r"<[^>]+>", " ", section)
        plain = re.sub(r"\b(T\d+|Section \d+(\.\d+)?|Table \d+|Module \d|F\d\d|[\w-]+\.py)\b", " ", plain)
        self.assertNotRegex(plain, r"\d", "the planned tests give no figures")
        # Every test named elsewhere in the document exists, and each is named somewhere else.
        outside = text.replace(section, "")
        named = set(re.findall(r"\bT(\d+)\b", outside))
        self.assertTrue(named)
        self.assertLessEqual({f"T{n}" for n in named}, set(ids))
        self.assertEqual({f"T{n}" for n in named}, set(ids), "a planned test nothing refers to")
        # The progress table's last column refers to the planned tests on every unfinished row.
        table = re.search(r'<table[^>]*class="progress"[^>]*>(.*?)</table>', text, re.S).group(1)
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S):
            m = re.search(r'data-pct="(\d+)"', row)
            if m and int(m.group(1)) < 100:
                last = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[-1]
                self.assertRegex(last, r"\bT\d+\b", row[:60])

    def test_progress_report_points_to_the_planned_tests(self):
        text = self.texts["Module3_Progress_Report_Rev3"]
        self.assertIn("Revision 3", text)
        self.assertIn("20 December 2026", text)
        self.assertIn("Section 8.3", text)
        self.assertNotIn("Final Report", text)

    def test_local_files_exist(self):
        import re
        for name, text in self.texts.items():
            refs = re.findall(r'(?:src|href)="([^"#]+)"', text)
            self.assertTrue(refs, name)
            for ref in refs:
                if ":" in ref:          # http:, file: and the like
                    continue
                self.assertTrue((DOC_SOURCE / ref).is_file(), f"{name}: {ref} not found")

    def test_design_document_covers_every_function(self):
        text = self.texts["Strata_Module3_Documentation_Rev3"]
        for n in range(1, 23):
            self.assertIn(f"F{n:02d}", text)

    def test_progress_tables_add_up(self):
        """Every row's percentage is its done stages over its applicable stages; the total row likewise."""
        import re
        found = 0
        for name, text in self.texts.items():
            for table in re.findall(r'<table[^>]*class="progress"[^>]*>(.*?)</table>', text, re.S):
                found += 1
                done = total = 0
                rows = re.findall(r"<tr([^>]*)>(.*?)</tr>", table, re.S)
                body = [(attrs, row) for attrs, row in rows if 'data-pct="' in row]
                self.assertGreater(len(body), 3, name)
                for attrs, row in body:
                    pct = int(re.search(r'data-pct="(\d+)"', row).group(1))
                    self.assertIn(f">{pct} %<", row.replace("&nbsp;", " "), f"{name}: shown value differs")
                    if "total" in attrs:
                        m = re.search(r'data-done="(\d+)" data-stages="(\d+)"', row)
                        self.assertEqual((int(m.group(1)), int(m.group(2))), (done, total), name)
                        self.assertEqual(pct, round(100 * done / total), name)
                        continue
                    y, n = row.count('class="st y"'), row.count('class="st n"')
                    self.assertEqual(y + n + row.count('class="st na"'), 5, f"{name}: {row[:60]}")
                    self.assertEqual(pct, round(100 * y / (y + n)), f"{name}: {row[:60]}")
                    done, total = done + y, total + y + n
                self.assertTrue(any("total" in a for a, _ in body), name)
        self.assertGreaterEqual(found, 2)

    def test_finds_a_browser_on_each_system(self):
        b = self.builder
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            chrome = root / "Google" / "Chrome" / "Application" / "chrome.exe"
            chrome.parent.mkdir(parents=True)
            chrome.write_bytes(b"")
            self.assertEqual(b.find_browser("win32", {"PROGRAMFILES": d}), chrome)
            edge = root / "x86" / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            edge.parent.mkdir(parents=True)
            edge.write_bytes(b"")
            self.assertEqual(b.find_browser("win32", {"PROGRAMFILES(X86)": str(root / "x86")}), edge)
            mine = root / "my chrome"
            mine.write_bytes(b"")
            self.assertEqual(b.find_browser("win32", {"PROGRAMFILES": d, "CHROME": str(mine)}), mine)
            self.assertIsNone(b.find_browser("win32", {"PROGRAMFILES": str(root / "none")}))
        mac = [p.as_posix() for p in b.browser_candidates("darwin", {})]
        self.assertIn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", mac)

    def test_build_command(self):
        cmd = self.builder.print_command(Path("chrome"), Path("in dir/a.html").resolve(), Path("out/a.pdf"))
        self.assertEqual(cmd[0], "chrome")
        self.assertIn("--headless", cmd)
        self.assertIn("--no-pdf-header-footer", cmd)
        self.assertTrue(cmd[-1].startswith("file:"))
        self.assertNotIn(" ", cmd[-1])


class Portability(unittest.TestCase):
    """The code must run unchanged on macOS (the presentation laptop) and Windows."""

    def test_no_platform_specific_calls(self):
        banned = ["os.startfile", "os.system", "shell=True", "subprocess.call(\"", "\"open\"", "'open'",
                  "\"start\"", "/bin/", ".venv/bin", ".venv\\\\Scripts", "/tmp/"]
        for f in sorted(HERE.glob("*.py")) + [DOC_SOURCE / "build.py"]:
            if f.name == Path(__file__).name:
                continue
            src = f.read_text(encoding="utf-8")
            for b in banned:
                self.assertNotIn(b, src, f"{f.name} uses {b}")

    def test_text_files_opened_with_encoding(self):
        import re
        for f in sorted(HERE.glob("*.py")) + [DOC_SOURCE / "build.py"]:
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"(\bopen\(|\.read_text\(|\.write_text\()", line) and "encoding=" not in line:
                    self.fail(f"{f.name}:{i} opens a text file without encoding=")


if __name__ == "__main__":
    unittest.main()
