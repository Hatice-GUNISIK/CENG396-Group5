"""Measurement logic for Module 3. No windows or files here, so it can be unit tested.

F-numbers refer to the functions in Strata_Module3_Documentation.pdf.
"""
import collections
import json
import math

import cv2
import numpy as np


class SetupError(Exception):
    """A problem the user must fix before measurement can start."""


def load_config(path):  # F01
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        ids = list(cfg["references"].values()) + list(cfg["targets"].values())
        dict_name = cfg["dictionary"]
        ref_count = len(cfg["references"])
        positive = [cfg[k] for k in (
            "marker_size_mm", "zero_samples", "zero_max_frames", "zero_max_std_px",
            "min_side_px", "loss_threshold_frames", "reference_max_rotation_deg",
            "reference_max_stretch_percent", "warn_percent", "max_edge_change_percent")]
        sign, low, high = cfg["x_sign"], cfg["sharpness_low"], cfg["sharpness_high"]
        dist = cfg["reference_distance_mm"]
        threshold = cfg["confidence_threshold"]
        half, order = cfg["accel_half_window_s"], cfg["accel_poly_order"]
    except (OSError, ValueError, KeyError, AttributeError) as e:
        raise SetupError(f"Cannot use config {path}: {e!r}")
    if ref_count != 2:
        raise SetupError("Config needs exactly two reference markers.")
    if len(set(ids)) != len(ids):
        raise SetupError("Marker IDs in config must all be different.")
    if not dict_name.startswith("DICT_") or not hasattr(cv2.aruco, dict_name):
        raise SetupError(f"Unknown ArUco dictionary {dict_name}.")
    if not all(_is_number(v) and v > 0 for v in positive):
        raise SetupError("Sizes, counts and limits in config must be positive numbers.")
    if sign not in (1, -1):
        raise SetupError("x_sign must be 1 (+X points from reference 0 to reference 1) or -1.")
    if not (_is_number(low) and _is_number(high) and low < high):
        raise SetupError("sharpness_low must be smaller than sharpness_high.")
    if not (_is_number(threshold) and 0 <= threshold <= 1):
        raise SetupError("confidence_threshold must be between 0 and 1.")
    if dist is not None and not (_is_number(dist) and dist > 0):
        raise SetupError("reference_distance_mm must be a positive number or null.")
    if not (_is_number(half) and 0 < half <= 2):
        raise SetupError("accel_half_window_s must be between 0 and 2 seconds.")
    if order not in (2, 3, 4, 5, 6):
        raise SetupError("accel_poly_order must be a whole number from 2 to 6.")
    return cfg


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def make_detector(cfg):
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, cfg["dictionary"]))
    return cv2.aruco.ArucoDetector(dictionary, params)


def detect(gray, detector, cfg, lens=None):  # F08 + F09 (+ the lens correction of F07)
    """Return {marker_id: {usable, reason, confidence, u, v, side, corners}} for EVERY expected ID.

    A marker that is not seen is still listed, with usable=False and reason "missing".
    With a lens (lens.Lens), u, v, side and edges come from the corners corrected for lens
    distortion; corners stays in camera-image pixels (for drawing and the sharpness check).
    """
    expected = set(cfg["references"].values()) | set(cfg["targets"].values())
    found = {}
    corners_list, ids, _ = detector.detectMarkers(gray)
    if ids is not None:
        for c, i in zip(corners_list, ids.ravel()):
            if int(i) in expected:
                found.setdefault(int(i), []).append(c.reshape(4, 2).astype(float))

    out = {}
    for i in expected:
        d = {"usable": False, "reason": "missing", "confidence": 0.0,
             "u": None, "v": None, "side": None, "edges": None, "corners": None}
        hits = found.get(i, [])
        if len(hits) > 1:
            d["reason"] = "ambiguous"
        elif hits:
            c = hits[0]
            ideal = c if lens is None else lens.undistort(c)
            edges = np.linalg.norm(np.roll(ideal, -1, axis=0) - ideal, axis=1)
            u, v = ideal.mean(axis=0)
            q = _confidence(gray, c, edges, cfg)
            d.update(u=float(u), v=float(v), side=float(edges.mean()), edges=edges, corners=c, confidence=q)
            if edges.min() >= cfg["min_side_px"] and q >= cfg["confidence_threshold"]:
                d.update(usable=True, reason="ok")
            else:
                d["reason"] = "low_quality"
        out[i] = d
    return out


def marker_sharpness(gray, c):
    """Variance of the Laplacian inside the box around corners c; None if the box leaves the image."""
    h, w = gray.shape
    x0, y0 = np.floor(c.min(axis=0)).astype(int)
    x1, y1 = np.ceil(c.max(axis=0)).astype(int) + 1
    if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
        return None
    return float(cv2.Laplacian(gray[y0:y1, x0:x1], cv2.CV_64F).var())


def _confidence(gray, c, edges, cfg):
    """Heuristic 0..1 from sharpness and squareness. It is NOT a probability."""
    sharp = marker_sharpness(gray, c)
    if sharp is None:
        return 0.0
    low, high = cfg["sharpness_low"], cfg["sharpness_high"]
    return float(min(np.clip((sharp - low) / (high - low), 0, 1), edges.min() / edges.max()))


def reference_pair(det, cfg):
    """Both reference detections in config order (first = REF_LEFT); None unless both usable."""
    pair = [det[i] for i in cfg["references"].values()]
    return pair if all(p["usable"] for p in pair) else None


def reference_frame(pair):
    """Midpoint, unit axis from the first reference to the second, and their distance in px.

    The measurement axis (+X) points from REF_LEFT (ID 0) to REF_RIGHT (ID 1). With a level
    side-on camera that is image-right, exactly as in the original design; with a turned or
    top-down camera it follows the references instead of the image edges.
    """
    a = np.array([pair[0]["u"], pair[0]["v"]])
    b = np.array([pair[1]["u"], pair[1]["v"]])
    length = float(np.linalg.norm(b - a))
    return (a + b) / 2, (b - a) / length, length


def along_axis(d, pair, zero_length):
    """Target position along the reference axis, in pixels at the zero-time scale.

    Expressing the target in the references' own frame cancels camera shift, small in-plane
    rotation of the camera or board, and small changes in camera distance.
    """
    mid, axis, length = reference_frame(pair)
    return float(np.dot(np.array([d["u"], d["v"]]) - mid, axis)) * zero_length / length


def scale_from_references(separations_px, distance_mm):  # F04
    """separations_px: centre-to-centre distances between the two references, in px."""
    seps = np.abs(np.asarray(separations_px, float))
    if not (math.isfinite(distance_mm) and distance_mm > 0):
        raise SetupError("The known distance must be a positive number of mm.")
    if seps.size == 0 or seps.min() < 10:
        raise SetupError("Reference markers are too close together to set a scale.")
    s = distance_mm / seps
    return float(np.median(s)), float(np.std(s))


def scale_from_points(p1, p2, distance_mm):
    px = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    if px < 10 or not (math.isfinite(distance_mm) and distance_mm > 0):
        raise SetupError("Ruler points must be at least 10 px apart and the distance positive.")
    return distance_mm / px


class ZeroCapture:  # F10
    """Collect stationary frames in which all six markers are usable."""

    def __init__(self, cfg):
        self.cfg, self.samples, self.frames = cfg, [], 0

    def add(self, det):
        """Returns True when enough samples have been collected; raises if it never will be."""
        self.frames += 1
        if all(d["usable"] for d in det.values()):
            self.samples.append(det)
        if len(self.samples) >= self.cfg["zero_samples"]:
            return True
        if self.frames >= self.cfg["zero_max_frames"]:
            raise SetupError(f"Zero failed: only {len(self.samples)} complete frames out of "
                             f"{self.frames}. All six markers must be visible and sharp.")
        return False

    def finish(self, mm_per_px=None):
        cfg = self.cfg
        pairs = [[s[i] for i in cfg["references"].values()] for s in self.samples]
        lengths = np.array([reference_frame(p)[2] for p in pairs])
        length0 = float(np.median(lengths))
        zero, noise = {}, {}
        for name, i in cfg["targets"].items():
            rel = np.array([along_axis(s[i], p, length0) for s, p in zip(self.samples, pairs)])
            half = len(rel) // 2
            drift = abs(np.median(rel[:half]) - np.median(rel[half:])) if half else 0.0
            zero[name], noise[name] = float(np.median(rel)), float(rel.std())
            if max(noise[name], drift) > cfg["zero_max_std_px"]:
                raise SetupError(f"Zero failed: {name} was not still (std {noise[name]:.2f} px, "
                                 f"drift {drift:.2f} px, limit {cfg['zero_max_std_px']} px).")
        scale_std = None
        if mm_per_px is None:
            if cfg["reference_distance_mm"] is None:
                raise SetupError("No scale: set reference_distance_mm in config, or use "
                                 "--ruler-mm or --mm-per-px.")
            mm_per_px, scale_std = scale_from_references(lengths, cfg["reference_distance_mm"])
        line = np.median([reference_frame(p)[1] for p in pairs], axis=0)
        side = {i: float(np.median([s[i]["side"] for s in self.samples])) for i in self.samples[0]}
        edges = {i: np.median([s[i]["edges"] for s in self.samples], axis=0).tolist()
                 for i in self.samples[0]}
        return {"along_axis_px": zero, "noise_px": noise,
                "noise_mm": {n: v * mm_per_px for n, v in noise.items()},
                "mm_per_px": float(mm_per_px), "mm_per_px_std": scale_std,
                "reference_length_px": length0,
                "reference_angle_deg": math.degrees(math.atan2(line[1], line[0])),
                "marker_side_px": side, "marker_edges_px": edges, "samples": len(self.samples)}


def setup_warnings(zero, cfg):
    """Things that make the numbers doubtful. They do not stop the trial."""
    out, limit = [], cfg["warn_percent"]
    ref_side = np.mean([zero["marker_side_px"][i] for i in cfg["references"].values()])
    off = (cfg["marker_size_mm"] / ref_side / zero["mm_per_px"] - 1) * 100
    if abs(off) > limit:
        out.append(f"Scale check: reference marker size suggests a scale {off:+.1f}% different from "
                   "the one in use. Re-measure marker_size_mm and the known distance.")
    for name, i in cfg["targets"].items():
        off = (zero["marker_side_px"][i] / ref_side - 1) * 100
        if abs(off) > limit:
            where = "closer to" if off > 0 else "farther from"
            out.append(f"Plane check: {name} looks {off:+.1f}% in size versus the references, so it may be "
                       f"{where} the camera, or the camera is not square to the plane. Its "
                       f"displacement would be wrong by roughly {off:+.1f}%.")
    refs = [zero["marker_side_px"][i] for i in cfg["references"].values()]
    diff = (refs[1] / refs[0] - 1) * 100
    if abs(diff) > limit:
        out.append(f"Angle check: the two reference markers differ {diff:+.1f}% in apparent size. "
                   "The camera may not be facing the plane squarely.")
    return out


def check_size(det, zero, cfg):
    """Mark a marker unusable if any of its four edges differs from its zero-time length.

    A partly covered marker is often still detected, but with wrong corners, so its centre
    is wrong. Its edges then look shorter or longer than when the scene was still. Normal
    frame-to-frame variation is well under 1 %, so the limit (max_edge_change_percent)
    can be small. Motion blur can also trigger it; such frames are then reported invalid.
    """
    limit = cfg["max_edge_change_percent"] / 100
    for i, d in det.items():
        if d["usable"]:
            ref = np.asarray(zero["marker_edges_px"][i])
            if np.max(np.abs(np.asarray(d["edges"]) / ref - 1)) > limit:
                d.update(usable=False, reason="size_changed")
    return det


def check_reference(det, zero, cfg):  # F11
    """Return (pair, confidence, reason). pair is None if the references cannot be trusted.

    Small turning and shifting are corrected in along_axis(); larger changes mean the setup was
    disturbed, so the frame is rejected as reference_moved.
    """
    pair = reference_pair(det, cfg)
    if pair is None:
        return None, 0.0, "reference_lost"
    _, axis, length = reference_frame(pair)
    turn = math.degrees(math.atan2(axis[1], axis[0])) - zero["reference_angle_deg"]
    turn = (turn + 180) % 360 - 180
    stretch = (length / zero["reference_length_px"] - 1) * 100
    if (abs(turn) > cfg["reference_max_rotation_deg"]
            or abs(stretch) > cfg["reference_max_stretch_percent"]):
        return None, 0.0, "reference_moved"
    return pair, min(p["confidence"] for p in pair), "ok"


def displacements(det, zero, cfg):  # F12
    """One entry per target, always. Invalid means x_mm is None, never 0."""
    pair, ref_conf, ref_reason = check_reference(det, zero, cfg)
    out = []
    for name, i in cfg["targets"].items():
        d = det[i]
        reason = d["reason"] if not d["usable"] else ref_reason
        if reason == "ok":
            a = along_axis(d, pair, zero["reference_length_px"])
            x = cfg["x_sign"] * zero["mm_per_px"] * (a - zero["along_axis_px"][name])
            out.append({"name": name, "id": i, "x_mm": float(x), "valid": True,
                        "confidence": min(d["confidence"], ref_conf), "reason": "ok"})
        else:
            out.append({"name": name, "id": i, "x_mm": None, "valid": False,
                        "confidence": 0.0, "reason": reason})
    status = ref_reason if ref_reason != "ok" else (
        "ok" if all(m["valid"] for m in out) else "degraded")
    return out, status


def fit_derivatives(t_s, x_mm, tc, order):
    """Least-squares polynomial of `order` through (t_s, x_mm); its slope and curvature at tc.

    Returns (velocity in mm/s, acceleration in mm/s^2). Real timestamps are used, so uneven
    frame spacing is handled.
    """
    tau = np.asarray(t_s, float) - tc
    h = max(np.abs(tau).max(), 1e-9)
    coef = np.linalg.lstsq(np.vander(tau / h, order + 1, increasing=True), np.asarray(x_mm, float),
                           rcond=None)[0]
    return coef[1] / h, 2 * coef[2] / h ** 2


def _frames_each_side(cfg, fps):
    """Frames on each side of the centre in the acceleration window: as many as fit in
    accel_half_window_s at the nominal frame rate (|t - tc| <= h at a steady rate)."""
    return int(math.floor(cfg["accel_half_window_s"] * fps + 1e-6 * fps))


def _accel_weights(cfg, fps):
    """The filter as weights on the window's positions, at a steady frame rate."""
    k = _frames_each_side(cfg, fps)
    t = np.arange(-k, k + 1) / fps
    return t, 2 * np.linalg.pinv(np.vander(t, cfg["accel_poly_order"] + 1, increasing=True))[2]


def accel_gain(cfg, fps, f_hz):
    """Measured / true acceleration amplitude for a sine of f_hz (1.0 = exact)."""
    t, w = _accel_weights(cfg, fps)
    return float(w @ np.cos(2 * np.pi * f_hz * t) / -(2 * np.pi * f_hz) ** 2)


def accel_response(cfg, fps, noise_mm=None, freqs_hz=(0.5, 1, 2, 3, 4, 5)):
    """What the acceleration filter does at a steady frame rate.

    gain: measured / true amplitude for a sine at each frequency (1.0 = exact).
    noise_m_s2: acceleration noise that a still position noise of noise_mm would give.
    """
    t, w = _accel_weights(cfg, fps)
    gain = {str(f): round(accel_gain(cfg, fps, f), 3) for f in freqs_hz}
    out = {"frames_in_window": len(t), "gain_at_hz": gain}
    if noise_mm is not None:
        out["noise_m_s2"] = {n: float(v * np.sqrt((w ** 2).sum()) / 1000) for n, v in noise_mm.items()}
    return out


def accel_window_warnings(cfg, fps):
    """Window settings that would quietly lose acceleration at this frame rate."""
    out, h = [], cfg["accel_half_window_s"]
    frames = 2 * _frames_each_side(cfg, fps) + 1
    if frames < cfg["accel_poly_order"] + 3:
        out.append(f"Acceleration window +-{h:g} s holds {frames} frames at {fps:g} fps; the fit needs "
                   f"{cfg['accel_poly_order'] + 3}, so there will be no acceleration at all. "
                   "Increase accel_half_window_s.")
    return out


MIN_FREQ_SEGMENT_S = 2.0     # shortest unbroken stretch the main frequency is taken from
MIN_MOTION_MM = 1.0          # smaller peak-to-peak motion has no main frequency worth reporting
LOW_GAIN = 0.9               # below this share of the true amplitude, the acceleration is shown too low


def longest_valid_run(x_mm):
    """(first, last) index of the longest stretch with no invalid (None) value, or None."""
    best, start = None, None
    for i, v in enumerate(list(x_mm) + [None]):
        if v is not None and start is None:
            start = i
        elif v is None and start is not None:
            if best is None or i - 1 - start > best[1] - best[0]:
                best = (start, i - 1)
            start = None
    return best


def dominant_frequency(t_ms, x_mm):
    """Main frequency of a target's motion, from its longest unbroken stretch of valid positions.

    The stretch is resampled to an even rate, detrended, Hann-windowed and zero-padded; the
    strongest FFT peak above one cycle per stretch is refined by parabolic interpolation.
    hz is None (never 0) when there is no valid data, the stretch is shorter than
    MIN_FREQ_SEGMENT_S, or the motion is under MIN_MOTION_MM peak to peak.
    """
    none = {"hz": None, "amplitude_mm": None, "segment_s": None}
    run = longest_valid_run(x_mm)
    if run is None:
        return {**none, "reason": "no_valid_data"}
    t = np.asarray(t_ms[run[0]:run[1] + 1], float) / 1000
    x = np.asarray(x_mm[run[0]:run[1] + 1], float)
    seg = float(t[-1] - t[0]) if t.size > 1 else 0.0
    if seg < MIN_FREQ_SEGMENT_S:
        return {**none, "segment_s": seg, "reason": "too_short"}
    dt = float(np.median(np.diff(t)))
    tu = np.arange(t[0], t[-1] + dt / 2, dt)
    xu = np.interp(tu, t, x)
    xu = xu - np.polyval(np.polyfit(tu - tu[0], xu, 1), tu - tu[0])
    if np.ptp(xu) < MIN_MOTION_MM:
        return {**none, "segment_s": seg, "reason": "no_motion"}
    win = np.hanning(xu.size)
    n = 1 << int(math.ceil(math.log2(16 * xu.size)))
    mag = np.abs(np.fft.rfft(xu * win, n))
    freqs = np.fft.rfftfreq(n, dt)
    lo = int(np.searchsorted(freqs, 1.0 / seg))
    k = lo + int(np.argmax(mag[lo:-1]))
    a, b, c = mag[k - 1], mag[k], mag[k + 1]
    shift = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    hz = float(freqs[k] + shift * (freqs[1] - freqs[0]))
    amp = float(2 * (b - 0.25 * (a - c) * shift) / win.sum())
    return {"hz": hz, "amplitude_mm": amp, "segment_s": seg, "reason": "ok"}


def motion_check(name, t_ms, x_mm, cfg, fps):
    """Main frequency of a target and how much of its acceleration the filter keeps there.

    Returns (info, warning); warning is None unless the kept share is below LOW_GAIN.
    """
    info = dominant_frequency(t_ms, x_mm)
    info["accel_gain"] = None if info["hz"] is None else round(accel_gain(cfg, fps, info["hz"]), 3)
    warning = None
    if info["accel_gain"] is not None and info["accel_gain"] < LOW_GAIN:
        warning = (f"{name}: main motion at {info['hz']:.2f} Hz, where the acceleration filter keeps only "
                   f"{info['accel_gain']:.0%} of the true amplitude, so the acceleration is shown too low. "
                   "Use a higher frame rate or a smaller accel_half_window_s.")
    return info, warning


def file_frame_number(t_ms, fps, previous=None):
    """The frame number of a video-file frame at t_ms: its time in frame periods, rounded, and at
    least one more than the previous one. A frame missing from the file (a time step of about two
    periods) then shows as a skipped number, as a frame dropped on the way does in a live source."""
    n = int(round(t_ms * fps / 1000))
    return n if previous is None else max(n, previous + 1)


class AccelStream:
    """Acceleration from displacement, frame by frame, about accel_half_window_s after each frame.

    For each frame, a polynomial (accel_poly_order) is fitted to that marker's displacement in the
    window of k frames on each side, k = the frames that fit in accel_half_window_s at the nominal
    frame rate (3 at 30 fps, 6 at 60 fps). The window is counted in frames, not in time, so a frame
    stamped a few ms late cannot fall out of it; the fit itself uses the frames' times. Frames are
    numbered (a live source's frame number, or file_frame_number()); a number that never arrives
    is a missing frame. A frame's value is ready once a frame more than accel_half_window_s
    (in frames at the nominal rate) after it has arrived, or at finish().

    The value is None, never 0, when it cannot be trusted:
      gap_in_window   a frame inside the window has no valid displacement or is missing (a frame
                      number that never arrived)
      edge            the recording does not cover accel_half_window_s on both sides of the frame
      too_few_points  the window holds fewer frames than the fit needs (window set too short)
    """

    def __init__(self, cfg, names, fps):
        self.k = _frames_each_side(cfg, fps)
        self.reach = cfg["accel_half_window_s"] * fps       # frames the recording must cover on each side
        self.eps = 1e-6 * fps
        self.order = cfg["accel_poly_order"]
        self.min_points = cfg["accel_poly_order"] + 3
        self.names = list(names)
        self.n, self.t, self.x = [], [], {name: [] for name in self.names}
        self.first = self.last = None        # numbers of the first and the latest frame pushed
        self.base, self.next = 0, 0          # list index 0 is push number `base`

    def push(self, t_ms, values, frame=None):
        """values: {name: x_mm or None}; frame: the frame's number (default: one after the last).
        Returns [(push_number, {name: result})] now ready, in push order."""
        last = self.last
        frame = (0 if last is None else last + 1) if frame is None else int(frame)
        if last is not None and frame <= last:
            raise ValueError(f"frame numbers must increase: {frame} after {last}")
        if self.first is None:
            self.first = frame
        self.last = frame
        self.n.append(frame)
        self.t.append(t_ms / 1000)
        for name in self.names:
            self.x[name].append(values.get(name))
        ready = []
        while (self.next - self.base < len(self.n)
               and frame - self.n[self.next - self.base] > self.reach + self.eps):
            ready.append((self.next, self._value(self.next - self.base, end=False)))
            self.next += 1
        self._trim()
        return ready

    def finish(self):
        """Values for the frames still waiting (their window runs past the end)."""
        ready = []
        while self.next - self.base < len(self.n):
            ready.append((self.next, self._value(self.next - self.base, end=True)))
            self.next += 1
        return ready

    def _value(self, j, end):
        c, k = self.n[j], self.k
        idx = [i for i in range(len(self.n)) if abs(self.n[i] - c) <= k]
        if c - self.first < self.reach - self.eps or (end and self.n[-1] - c < self.reach - self.eps):
            reason = "edge"
        else:
            reason = "gap_in_window" if len(idx) < 2 * k + 1 else None
        tc, out = self.t[j], {}
        for name in self.names:
            xs = [self.x[name][i] for i in idx]
            r = reason or ("gap_in_window" if any(v is None for v in xs) else
                           "too_few_points" if len(xs) < self.min_points else "ok")
            if r == "ok":
                v, a = fit_derivatives([self.t[i] for i in idx], xs, tc, self.order)
                out[name] = {"vx_mm_s": float(v), "ax_m_s2": float(a) / 1000, "accel_valid": True,
                             "accel_reason": "ok"}
            else:
                out[name] = {"vx_mm_s": None, "ax_m_s2": None, "accel_valid": False, "accel_reason": r}
        return out

    def _trim(self):
        """Forget frames no waiting frame's window can reach."""
        if self.next - self.base >= len(self.n):
            return
        keep_from = self.n[self.next - self.base] - self.k
        drop = 0
        while drop < self.next - self.base and self.n[drop] < keep_from:
            drop += 1
        if drop:
            del self.n[:drop]
            del self.t[:drop]
            for name in self.names:
                del self.x[name][:drop]
            self.base += drop


def lower_hull(points):
    """Vertices of the lower convex hull of (x, y) points given in increasing x."""
    hull = []
    for p in points:
        while len(hull) >= 2 and ((hull[-1][0] - hull[-2][0]) * (p[1] - hull[-2][1])
                                  - (hull[-1][1] - hull[-2][1]) * (p[0] - hull[-2][0])) <= 0:
            hull.pop()
        hull.append(p)
    return hull


def _on_hull(hull, x):
    """The hull's height at x (straight between vertices)."""
    for a, b in zip(hull, hull[1:]):
        if b[0] >= x:
            return a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])
    return hull[-1][1]


def clock_line(points):
    """(slope, intercept) of a clock line under (frame number, host time) points, or None.

    Every host stamp is late by some amount >= 0, so the earliest stamps mark the clock and late
    ones must not pull it. The lower convex hull of the points lies between the true line and the
    earliest stamps; the line is read off the hull at a quarter and three quarters of the way
    through the points, far enough apart that a few ms there change the slope very little.
    """
    if len(points) < 2:
        return None
    hull = lower_hull(points)
    x0, x1 = points[0][0], points[-1][0]
    a, b = x0 + (x1 - x0) / 4, x0 + 3 * (x1 - x0) / 4
    slope = (_on_hull(hull, b) - _on_hull(hull, a)) / (b - a)
    return slope, _on_hull(hull, a) - slope * a


class FrameTimer:
    """Steady frame times for a live source, whose frames are stamped when they reach the computer.

    A host stamp is late by a varying amount (the operating system hands a frame over a few ms, at
    times tens of ms, after it was taken), and acceleration, a second derivative, is very sensitive
    to that: on a jittery computer raw stamps put errors of whole m/s2 into it. The camera itself
    runs at a steady rate, so each frame's time is taken from its frame number instead:
      - the frame period is the slope of clock_line() through the host stamps of the last
        HISTORY_S (the nominal period until FIT_AFTER_S of frames have arrived);
      - each frame's time is the previous frame's time plus the period times the frame-number
        step, nudged towards the clock line so that the times follow the host clock over minutes
        (time constant PULL_S) without taking on its jitter.
    A missing frame number (a frame dropped on the way) gives a time step of two periods, so
    AccelStream sees the gap. Times are in ms on the host clock, like the stamps, and rounded to
    0.001 ms. The same stamps always give the same times, so a live trial measured again from
    raw.avi + raw_timestamps.csv gives the same records.
    Not seen: a frame the camera itself skipped without the frame number showing it.
    """

    HISTORY_S = 6.0
    FIT_AFTER_S = 1.0
    PULL_S = 60.0

    def __init__(self, fps):
        self.nominal_ms = 1000.0 / fps
        self.points = collections.deque(maxlen=max(2, int(round(self.HISTORY_S * fps))))
        self.fit_after = max(2, int(round(self.FIT_AFTER_S * fps)))
        self.last = None             # (frame number, time)
        self.period_ms = self.nominal_ms
        self.lateness, self.missing = [], 0

    def add(self, frame, host_ms):
        """The steady time (ms) for frame number `frame`, stamped host_ms on arrival."""
        frame, host_ms = int(frame), float(host_ms)
        if self.last is not None and frame <= self.last[0]:
            raise ValueError(f"frame numbers must increase: {frame} after {self.last[0]}")
        self.points.append((frame, host_ms))
        line = clock_line(self.points)
        if line is not None and frame - self.points[0][0] + 1 >= self.fit_after and line[0] > 0:
            self.period_ms = line[0]
        on_line = host_ms if line is None else line[0] * frame + line[1]
        self.lateness.append(host_ms - on_line)
        if self.last is None:
            t = host_ms
        else:
            step = frame - self.last[0]
            self.missing += step - 1
            ahead = self.last[1] + self.period_ms * step
            pull = min(1.0, self.period_ms * step / (self.PULL_S * 1000))
            t = max(ahead + pull * (on_line - ahead), self.last[1] + 0.5 * self.period_ms * step)
        t = round(t, 3)
        self.last = (frame, t)
        return t

    def stats(self):
        return {"frame_period_ms": round(self.period_ms, 4), "fps": round(1000 / self.period_ms, 3),
                "stamp_lateness_ms": spread(self.lateness), "frames_missing": self.missing}


def spread(values):
    """{p50, p95, max} of the values, rounded to 0.01; None if there are none."""
    v = np.asarray([x for x in values if x is not None], float)
    if v.size == 0:
        return None
    return {"p50": round(float(np.percentile(v, 50)), 2), "p95": round(float(np.percentile(v, 95)), 2),
            "max": round(float(v.max()), 2)}


class RecordError(Exception):
    """A record that breaks the schema. It is a program error, so it stops the trial."""


MARKER_KEYS = ("name", "id", "x_mm", "valid", "confidence", "reason",
               "vx_mm_s", "ax_m_s2", "accel_valid", "accel_reason")
REFERENCE_REASONS = ("reference_lost", "reference_moved")
EVENT_TYPES = ("marker_lost", "marker_recovered")


def build_record(cfg, *, trial_id, frame_id, video_frame, source_t_ms, t0_ms, timing_basis,
                 markers, events, status=None, source="cv", capture_unix_ms=None):  # F14
    """The one `type: measurement` record (schema_version 1) that every producer writes or sends.

    t_ms is the time since the trial's first record (source_t_ms - t0_ms). capture_unix_ms (live
    sources only; left out when None) is the frame's time on the host's wall clock, in Unix ms.
    Markers come in config target order, each with every field of MARKER_KEYS. A valid value is a
    finite number; an invalid one is None (never 0) with a reason other than "ok", and confidence
    0. An acceleration needs a valid position in the same frame. Status precedence: reference_lost /
    reference_moved (every target invalid), degraded (some invalid), ok (all valid). Without a
    status it is taken from the markers; a given one must agree. Raises RecordError on any breach.
    """
    def fail(msg):
        raise RecordError(f"frame {frame_id}: {msg}")

    if not (isinstance(trial_id, str) and trial_id and isinstance(source, str) and source):
        fail("trial_id and source must be non-empty strings")
    for name, v in (("frame_id", frame_id), ("video_frame", video_frame)):
        if not (isinstance(v, int) and not isinstance(v, bool) and v >= 0):
            fail(f"{name} must be a non-negative integer")
    if not (_is_number(source_t_ms) and _is_number(t0_ms) and source_t_ms >= t0_ms):
        fail("times must be finite and not before the first record")
    if not (isinstance(timing_basis, str) and timing_basis):
        fail("timing_basis must be a non-empty string")
    if capture_unix_ms is not None and not (_is_number(capture_unix_ms) and capture_unix_ms > 0):
        fail("capture_unix_ms must be a positive finite number when given")

    targets = list(cfg["targets"].items())
    if [(m.get("name"), m.get("id")) for m in markers] != targets:
        fail(f"markers must be exactly {targets}, in that order")
    out = []
    for m in markers:
        if set(m) != set(MARKER_KEYS):
            fail(f"{m['name']} fields {sorted(m)} are not {sorted(MARKER_KEYS)}")
        m = {k: m[k] for k in MARKER_KEYS}
        for flag, value, reason in (("valid", "x_mm", "reason"), ("accel_valid", "ax_m_s2", "accel_reason")):
            if not isinstance(m[flag], bool):
                fail(f"{m['name']} {flag} must be true or false")
            if not (isinstance(m[reason], str) and m[reason]):
                fail(f"{m['name']} {reason} must be a non-empty string")
            if m[flag] != (m[reason] == "ok"):
                fail(f"{m['name']} {reason} {m[reason]!r} disagrees with {flag}")
            if m[flag] != _is_number(m[value]) or (not m[flag] and m[value] is not None):
                fail(f"{m['name']} {value} must be a finite number when valid and null when not")
        if m["accel_valid"] != _is_number(m["vx_mm_s"]) or (not m["accel_valid"] and m["vx_mm_s"] is not None):
            fail(f"{m['name']} vx_mm_s must follow accel_valid")
        if m["accel_valid"] and not m["valid"]:
            fail(f"{m['name']} has an acceleration without a position")
        if not (_is_number(m["confidence"]) and 0 <= m["confidence"] <= 1):
            fail(f"{m['name']} confidence must be within 0..1")
        if not m["valid"] and m["confidence"] != 0:
            fail(f"{m['name']} is invalid, so its confidence must be 0")
        out.append(m)

    # A target that was already missing keeps its own reason when the references are lost too,
    # so a reference status cannot always be read from the markers; given, it is checked.
    ref = {m["reason"] for m in out} & set(REFERENCE_REASONS)
    if len(ref) > 1:
        fail(f"two reference problems {sorted(ref)} in one frame")
    if status is None:
        status = ref.pop() if ref else "ok" if all(m["valid"] for m in out) else "degraded"
    elif status in REFERENCE_REASONS:
        if any(m["valid"] for m in out) or ref - {status}:
            fail(f"status {status!r} needs every target invalid and no other reference reason")
    elif status not in ("ok", "degraded") or ref or (status == "ok") != all(m["valid"] for m in out):
        fail(f"status {status!r} disagrees with the markers")

    ids = set(cfg["references"].values()) | set(cfg["targets"].values())
    for e in events:
        if not (isinstance(e, dict) and e.get("type") in EVENT_TYPES and e.get("id") in ids):
            fail(f"unknown event {e!r}")
    rec = {"type": "measurement", "schema_version": 1, "source": source, "trial_id": trial_id,
           "frame_id": frame_id, "video_frame": video_frame, "t_ms": source_t_ms - t0_ms,
           "source_t_ms": source_t_ms}
    if capture_unix_ms is not None:
        rec["capture_unix_ms"] = capture_unix_ms
    rec.update({"timing_basis": timing_basis, "status": status, "markers": out, "events": list(events)})
    return rec


def make_mock_records(cfg, trial_id, duration_s, fps, amplitudes_mm, freq_hz, losses=()):  # F15
    """Records with a known answer, for Module 4 and the transport, with no camera or video.

    Each target moves as x = A sin(2 pi f t) mm, so its true acceleration is
    -A (2 pi f)^2 sin(2 pi f t) / 1000 m/s2 (and velocity A 2 pi f cos(2 pi f t) mm/s).
    losses: (marker_name, start_s, end_s); the marker is unusable for start_s <= t < end_s.
    A lost target is null ("missing"); a lost reference makes every target null
    ("reference_lost"). As in a real trial, acceleration is null ("edge") within
    accel_half_window_s of either end and ("gap_in_window") wherever its window holds a lost
    position, and one marker_lost / marker_recovered event comes from the same LossTracker.
    The source is "cv_mock". Records go through build_record like the camera's.
    """
    names = {**cfg["references"], **cfg["targets"]}
    if set(amplitudes_mm) != set(cfg["targets"]) or not all(_is_number(a) for a in amplitudes_mm.values()):
        raise SetupError(f"Give a finite amplitude in mm for each target: {list(cfg['targets'])}.")
    if not all(_is_number(v) and v > 0 for v in (duration_s, fps, freq_hz)):
        raise SetupError("Duration, frame rate and frequency must be positive.")
    for name, start, end in losses:
        if name not in names:
            raise SetupError(f"Unknown marker {name!r} in a loss window; use one of {list(names)}.")
        if not (_is_number(start) and _is_number(end) and start < end):
            raise SetupError(f"Loss window for {name} must have start < end (seconds).")

    t = np.arange(int(round(duration_s * fps))) / fps
    usable = {i: np.ones(t.size, bool) for i in names.values()}
    for name, start, end in losses:
        usable[names[name]] &= ~((t >= start - 1e-9) & (t < end - 1e-9))
    refs_ok = np.logical_and.reduce([usable[i] for i in cfg["references"].values()])
    valid = {n: usable[i] & refs_ok for n, i in cfg["targets"].items()}
    w, h, eps = 2 * math.pi * freq_hz, cfg["accel_half_window_s"], 1e-6
    tracker = LossTracker(cfg)

    for k, tc in enumerate(t):
        window = np.abs(t - tc) <= h + eps
        edge = t[0] > tc - h + eps or t[-1] < tc + h - eps
        markers = []
        for n, i in cfg["targets"].items():
            a = amplitudes_mm[n]
            if valid[n][k]:
                m = {"name": n, "id": i, "x_mm": a * math.sin(w * tc), "valid": True,
                     "confidence": 1.0, "reason": "ok"}
            else:
                m = {"name": n, "id": i, "x_mm": None, "valid": False, "confidence": 0.0,
                     "reason": "missing" if refs_ok[k] else "reference_lost"}
            r = ("edge" if edge else "gap_in_window" if not valid[n][window].all() else
                 "too_few_points" if window.sum() < cfg["accel_poly_order"] + 3 else "ok")
            if r == "ok":
                m.update(vx_mm_s=a * w * math.cos(w * tc), ax_m_s2=-a * w * w * math.sin(w * tc) / 1000,
                         accel_valid=True, accel_reason="ok")
            else:
                m.update(vx_mm_s=None, ax_m_s2=None, accel_valid=False, accel_reason=r)
            markers.append(m)
        t_ms = float(tc * 1000)
        det = {i: {"usable": bool(usable[i][k])} for i in names.values()}
        yield build_record(cfg, trial_id=trial_id, frame_id=k, video_frame=k, source_t_ms=t_ms, t0_ms=0.0,
                           timing_basis="declared_constant_fps", markers=markers,
                           events=tracker.update(det, k, t_ms), source="cv_mock")


class LossTracker:  # F13
    """One marker_lost event after N bad frames in a row; one marker_recovered on return."""

    def __init__(self, cfg):
        self.limit = cfg["loss_threshold_frames"]
        self.bad = {}

    def update(self, det, frame_id, t_ms):
        events = []
        for i in sorted(det):
            n = self.bad.get(i, 0)
            if det[i]["usable"]:
                if n >= self.limit:
                    events.append({"type": "marker_recovered", "id": i,
                                   "frame_id": frame_id, "t_ms": t_ms})
                self.bad[i] = 0
            else:
                self.bad[i] = n + 1
                if n + 1 == self.limit:
                    events.append({"type": "marker_lost", "id": i,
                                   "frame_id": frame_id, "t_ms": t_ms})
        return events
