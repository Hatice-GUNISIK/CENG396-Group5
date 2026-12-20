"""Strata Module 3: is a recording, or a camera, good enough to measure acceleration? (capture check)

No windows or files here, so it can be unit tested; check_video.py reads the frames and prints the report.

Every frame's markers are found as the measurement finds them (core.detect), and each marker is judged as
the measurement would judge it: usable, and its edges within max_edge_change_percent of their usual length
(the measurement compares them with the zero; here the median over the recording stands in for it). A
target's position needs the target and both references; its acceleration needs that in every frame of the
window around it (core's frames_each_side on each side), so one bad frame removes several accelerations.

Why a frame is lost (for the advice):
  blur         the marker is soft (Laplacian variance under SOFT_FRACTION of its sharp level: its own 90th
               percentile, or the references' median if that is higher, since the references never
               move and a marker that moves all the time may never be sharp), or it
               is missing or distorted within BLUR_NEAR frames of a soft frame: it moved too fast for
               the exposure
  hidden       missing with no blur around it: covered (a hand), out of the picture, or too small or dark
  distorted    sharp, but its edges changed length: partly covered, or turned
  low_quality  sharp and found, but below the confidence limit or too small (min_side_px)
  reference    the target is fine, but a reference marker is not

The check does not measure anything and says nothing about accuracy.
"""
import collections

import numpy as np

import core

MIN_USABLE = 0.90         # each target's acceleration must be possible in this share of frames
SOFT_FRACTION = 0.5       # softer than half of the marker's own sharp frames (90th percentile) = blurred
SHARP_PERCENTILE = 90
BLUR_NEAR = 2             # a missing marker within this many frames of a soft one was lost to blur
MIN_FPS = 24.0            # below this the recording is refused
GOOD_FPS = 50.0           # below this a note recommends 60 fps
IRREGULAR_STEP = 0.25     # a frame step more than this share off the usual one is irregular
GAP_STEP = 1.5            # a step this many usual steps long (or more) means frames are missing
MAX_TIMING_PROBLEMS = 0.01
SMALL_MARKER_FACTOR = 2.0  # markers under this many times min_side_px are noted as small
WORST = 5
CAUSES = ("blur", "hidden", "distorted", "low_quality", "reference")
ADVICE = {
    "blur": "shorter exposure (1/500-1/1000 s), more light, 60 fps",
    "hidden": "keep every marker in the picture and uncovered; check the framing",
    "distorted": "nothing should cover part of a marker; markers flat and square to the camera",
    "low_quality": "move the camera closer, focus on the markers, more light",
    "reference": "keep both reference markers visible, sharp and uncovered",
}


class CaptureCheck:
    """Add every frame in order with add(); report() gives the verdict and the numbers behind it."""

    def __init__(self, cfg, fps):
        self.cfg, self.fps = cfg, float(fps)
        self.k = core._frames_each_side(cfg, fps)
        self.names = {**{n: i for n, i in cfg["references"].items()}, **cfg["targets"]}
        self.numbers, self.times = [], []
        self.reason = {i: [] for i in self.names.values()}     # detect() reason per frame
        self.sharp = {i: [] for i in self.names.values()}      # None where not found
        self.edges = {i: [] for i in self.names.values()}
        self.side = {i: [] for i in self.names.values()}

    def add(self, number, t_ms, gray, det):
        """number: frame number (gaps = frames missing); det: core.detect() of this gray image."""
        if self.numbers and number <= self.numbers[-1]:
            raise ValueError(f"frame numbers must increase: {number} after {self.numbers[-1]}")
        self.numbers.append(int(number))
        self.times.append(float(t_ms))
        for i, d in det.items():
            found = d["corners"] is not None
            self.reason[i].append(d["reason"])
            self.sharp[i].append(core.marker_sharpness(gray, d["corners"]) if found else None)
            self.edges[i].append(np.asarray(d["edges"], float) if found else None)
            self.side[i].append(d["side"] if found else None)

    # --- per marker -------------------------------------------------------------------------------

    def _sharp_level(self, i):
        values = [s for s in self.sharp[i] if s is not None]
        own = float(np.percentile(values, SHARP_PERCENTILE)) if values else 0.0
        refs = [s for r in self.cfg["references"].values() for s in self.sharp[r] if s is not None]
        return max(own, float(np.median(refs)) if refs else 0.0)

    def _marker(self, i):
        """(ok, cause, summary) for marker i: ok and cause are per frame (cause None where ok)."""
        n = len(self.numbers)
        reason, sharp = self.reason[i], self.sharp[i]
        found = [r != "missing" for r in reason]
        values = np.array([s for s in sharp if s is not None], float)
        level = self._sharp_level(i)
        soft = [s is not None and s < SOFT_FRACTION * level for s in sharp]
        usable_edges = [e for e, r in zip(self.edges[i], reason) if r == "ok"]
        usual = np.median(usable_edges, axis=0) if usable_edges else None
        limit = self.cfg["max_edge_change_percent"] / 100
        ok, cause = [False] * n, [None] * n
        for j in range(n):
            if reason[j] == "ok" and np.max(np.abs(self.edges[i][j] / usual - 1)) <= limit:
                ok[j] = True        # the measurement would use it (soft or not)
                continue
            near = range(max(0, j - BLUR_NEAR), min(n, j + BLUR_NEAR + 1))
            if soft[j] or (reason[j] in ("missing", "ok") and any(soft[m] for m in near)):
                cause[j] = "blur"
            elif reason[j] == "missing":
                cause[j] = "hidden"
            elif reason[j] == "ok":
                cause[j] = "distorted"
            else:
                cause[j] = "low_quality"
        sides = [s for s in self.side[i] if s is not None]
        summary = {
            "found": _share(sum(found), n), "usable": _share(sum(ok), n),
            "sharpness_p50": _round(np.median(values)) if values.size else None,
            "soft": _share(sum(soft), sum(found)) if any(found) else None,
            "side_px_p50": _round(np.median(sides)) if sides else None,
        }
        return ok, cause, summary

    # --- report -----------------------------------------------------------------------------------

    def report(self, live_timing=None):
        """The verdict. live_timing: for a camera, {"fps", "frames_missing", "frames_dropped",
        "stamp_lateness_ms"} from core.FrameTimer and the source; None for a video file."""
        n = len(self.numbers)
        problems, notes = [], []
        if n < 2 * self.k + 2:
            return {"frames": n, "suitable": False, "problems": [
                f"Only {n} frames: too short to check (at least {2 * self.k + 2})."], "notes": []}

        timing = self._timing(live_timing)
        fps = timing["fps"]
        if fps < MIN_FPS:
            problems.append(f"Frame rate {fps:.1f} fps is too low (at least {MIN_FPS:g}); use 60 fps.")
        elif fps < GOOD_FPS:
            notes.append(f"Frame rate {fps:.1f} fps. 60 fps is recommended: the acceleration window then holds "
                         "about twice the frames, so the same position noise gives less acceleration noise.")
        if timing["problem"]:
            problems.append(timing.pop("problem"))
        else:
            timing.pop("problem")
        if live_timing and live_timing.get("frames_dropped"):
            share = live_timing["frames_dropped"] / max(1, n + live_timing["frames_dropped"])
            if share > MAX_TIMING_PROBLEMS:
                problems.append(f"This computer fell behind the camera: {live_timing['frames_dropped']} frames "
                                f"({share:.1%}) dropped. Use a lower resolution (e.g. 1280x720) or 30 fps.")

        marker_ok, marker_cause, markers = {}, {}, {}
        for name, i in self.names.items():
            marker_ok[i], marker_cause[i], markers[name] = self._marker(i)
            if markers[name]["found"] == 0:
                problems.append(f"{name} (ID {i}) was never found. Check that it is in the picture and printed "
                                f"from markers.pdf ({self.cfg['dictionary']}).")
            elif markers[name]["side_px_p50"] < SMALL_MARKER_FACTOR * self.cfg["min_side_px"]:
                notes.append(f"{name} is small in the picture ({markers[name]['side_px_p50']:.0f} px a side); "
                             "move the camera closer or use a higher resolution.")

        refs = list(self.cfg["references"].values())
        ref_ok = [all(marker_ok[r][j] for r in refs) for j in range(n)]
        index = {num: j for j, num in enumerate(self.numbers)}
        first, last = self.numbers[0] + self.k, self.numbers[-1] - self.k   # edge frames have no acceleration
        targets, lost = {}, collections.Counter()
        for name, i in self.cfg["targets"].items():
            pos = [marker_ok[i][j] and ref_ok[j] for j in range(n)]
            causes = collections.Counter()
            for j in range(n):
                if not pos[j]:
                    c = marker_cause[i][j]
                    if c is None:     # the target is fine; a reference is not (blurred: camera shake)
                        c = "blur" if any(marker_cause[r][j] == "blur" for r in refs) else "reference"
                    causes[c] += 1
                    lost[j] += 1
            middle = range(first, last + 1)
            acc = sum(all(m in index and pos[index[m]] for m in range(num - self.k, num + self.k + 1))
                      for num in middle)
            targets[name] = {"position_usable": _share(sum(pos), n),
                             "acceleration_usable": _share(acc, len(middle)),
                             "lost_frames": {c: causes[c] for c in CAUSES if causes[c]}}
            if targets[name]["acceleration_usable"] < MIN_USABLE:
                main = causes.most_common(1)[0][0] if causes else "hidden"
                share = causes[main] / sum(causes.values()) if causes else 0
                problems.append(
                    f"{name}: acceleration possible in {targets[name]['acceleration_usable']:.0%} of frames "
                    f"(at least {MIN_USABLE:.0%} needed). Most lost frames: {main} ({share:.0%}). "
                    f"Fix: {ADVICE[main]}.")

        worst = self._worst(lost, marker_ok, marker_cause)
        return {"frames": n, "duration_s": round((self.times[-1] - self.times[0]) / 1000, 3),
                "suitable": not problems, "problems": problems, "notes": notes,
                "timing": timing, "markers": markers, "targets": targets, "worst_moments": worst,
                "limits": {"min_acceleration_usable": MIN_USABLE, "frames_each_side": self.k,
                           "soft_below_share_of_sharp": SOFT_FRACTION, "min_fps": MIN_FPS,
                           "max_timing_problems": MAX_TIMING_PROBLEMS,
                           "max_edge_change_percent": self.cfg["max_edge_change_percent"]}}

    def _timing(self, live):
        n = len(self.numbers)
        if live is not None:
            missing = max(0, live.get("frames_missing", 0) - live.get("frames_dropped", 0))
            out = {"basis": "host_clock_fitted", "fps": live["fps"], "frames_missing": missing,
                   "frames_dropped": live.get("frames_dropped", 0),
                   "stamp_lateness_ms": live.get("stamp_lateness_ms"), "problem": None}
            if missing > MAX_TIMING_PROBLEMS * n:
                out["problem"] = (f"{missing} frame numbers are missing from the camera ({missing / n:.1%}): the "
                                  "camera skipped frames. Use more light or a lower frame rate or resolution.")
            return out
        steps = np.diff(self.times)
        usual = float(np.median(steps))
        gaps = steps >= GAP_STEP * usual
        missing = int(sum(round(s / usual) - 1 for s in steps[gaps]))
        irregular = int(np.sum(~gaps & (np.abs(steps - usual) > IRREGULAR_STEP * usual)))
        out = {"basis": "video_timestamps", "fps": round(1000 / usual, 3),
               "step_ms": {"p50": round(usual, 3), "min": round(float(steps.min()), 3),
                           "max": round(float(steps.max()), 3)},
               "irregular_steps": irregular, "frames_missing": missing, "problem": None}
        if irregular + missing > MAX_TIMING_PROBLEMS * n:
            out["problem"] = (f"Frame times are uneven: {irregular} irregular steps and {missing} missing frames "
                              f"in {n}. Use a camera app with a fixed frame rate (no variable frame rate).")
        return out

    def _worst(self, lost, marker_ok, marker_cause):
        """The WORST stretches with lost target frames (stretches closer than a window are joined)."""
        runs = []
        for j in sorted(lost):
            if runs and self.numbers[j] - self.numbers[runs[-1][-1]] <= 2 * self.k:
                runs[-1].append(j)
            else:
                runs.append([j])
        out = []
        for run in runs:
            a, b = run[0], run[-1]
            who = {}
            for name, i in self.names.items():
                c = collections.Counter(marker_cause[i][j] for j in range(a, b + 1) if not marker_ok[i][j])
                if c:
                    who[name] = c.most_common(1)[0][0]
            out.append({"start_s": round((self.times[a] - self.times[0]) / 1000, 3),
                        "end_s": round((self.times[b] - self.times[0]) / 1000, 3),
                        "frames": [self.numbers[a], self.numbers[b]],
                        "lost_target_frames": sum(lost[j] for j in run), "markers": who})
        out.sort(key=lambda w: (-w["lost_target_frames"], w["start_s"]))
        return out[:WORST]


def _share(count, total):
    return round(count / total, 4) if total else 0.0


def _round(v):
    return round(float(v), 2)
