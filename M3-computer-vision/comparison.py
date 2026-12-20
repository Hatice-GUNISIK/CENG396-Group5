"""Arithmetic for comparing Module 3 results with something else. No windows or files here.

Four checks, used by compare.py:
- sine_check: a sine fitted to a target's position gives the acceleration a crank should
  produce, A (2 pi f)^2, to set against the camera's own acceleration.
- compare_series: a reference signal (accelerometer acceleration, or a position from an
  encoder) against the camera's; time shift by cross-correlation, gain, RMS error, correlation.
- rigid_card: targets fixed to one rigid card must move alike, apart from the card turning.
  Their differences give a lower bound on the error of the camera's acceleration with no
  accelerometer at all.
- across_axis_mm: where each target sits across the measurement axis (needed by rigid_card).

Invalid values are NaN here (None in the records) and never take part in a fit.
"""
import math

import numpy as np

import core

MIN_POINTS = 20          # fewer valid samples than this: no result (None), never a guess
GOLDEN = (math.sqrt(5) - 1) / 2
MOVING_M_S2 = 0.05       # a frame counts as moving when some target's |a| is above this (~10x still noise)


def as_array(values):
    """List with None for invalid values -> float array with NaN."""
    return np.array([np.nan if v is None else float(v) for v in values], float)


def _none_if_nan(v):
    return None if v is None or not math.isfinite(v) else float(v)


# ---------------------------------------------------------------- sine (crank) check

def sine_at(t_s, y, f_hz, trend=True):
    """Least-squares y ~ c + d (t - tm) + a cos(wt) + b sin(wt) at a fixed frequency.

    Returns (amplitude, phase_rad, offset, rms_residual) with y's sine part = amplitude
    sin(wt + phase). NaN samples are left out.
    """
    t, y = np.asarray(t_s, float), np.asarray(y, float)
    ok = np.isfinite(t) & np.isfinite(y)
    t, y = t[ok], y[ok]
    w = 2 * math.pi * f_hz
    cols = [np.ones_like(t), np.cos(w * t), np.sin(w * t)]
    if trend:
        cols.append(t - t.mean())
    m = np.column_stack(cols)
    coef = np.linalg.lstsq(m, y, rcond=None)[0]
    res = y - m @ coef
    amp = float(math.hypot(coef[1], coef[2]))
    phase = float(math.atan2(coef[1], coef[2]))
    return amp, phase, float(coef[0]), float(np.sqrt(np.mean(res ** 2)))


def _fft_peak(t, y):
    """Strongest frequency above one cycle per span, from y resampled to an even rate."""
    dt = float(np.median(np.diff(t)))
    tu = np.arange(t[0], t[-1] + dt / 2, dt)
    yu = np.interp(tu, t, y)
    yu = yu - np.polyval(np.polyfit(tu - tu[0], yu, 1), tu - tu[0])
    n = 1 << int(math.ceil(math.log2(16 * yu.size)))
    mag = np.abs(np.fft.rfft(yu * np.hanning(yu.size), n))
    freqs = np.fft.rfftfreq(n, dt)
    lo = int(np.searchsorted(freqs, 1.0 / (t[-1] - t[0])))
    return float(freqs[lo + int(np.argmax(mag[lo:-1]))])


def fit_sine(t_s, y, f_hz=None):
    """Sine (with offset and linear drift) fitted to y. Frequency from the FFT peak, refined by
    a golden-section search on the residual within one FFT bin; or fixed if f_hz is given.

    Returns {hz, amplitude, phase_rad, offset, rms_residual, r2, n}; all None if there are fewer
    than MIN_POINTS valid samples or the span is under two periods of the found frequency.
    """
    t, y = np.asarray(t_s, float), np.asarray(y, float)
    ok = np.isfinite(t) & np.isfinite(y)
    t, y = t[ok], y[ok]
    out = {"hz": None, "amplitude": None, "phase_rad": None, "offset": None, "rms_residual": None,
           "r2": None, "n": int(t.size)}
    if t.size < MIN_POINTS or t[-1] - t[0] <= 0:
        return {**out, "reason": "too_few_points"}
    if f_hz is None:
        f0 = _fft_peak(t, y)
        step = 1.0 / (t[-1] - t[0])
        lo, hi = max(f0 - step, step / 4), f0 + step
        cost = lambda f: sine_at(t, y, f)[3]
        a, b = hi - GOLDEN * (hi - lo), lo + GOLDEN * (hi - lo)
        fa, fb = cost(a), cost(b)
        while hi - lo > 1e-6 * f0:
            if fa < fb:
                hi, b, fb = b, a, fa
                a = hi - GOLDEN * (hi - lo)
                fa = cost(a)
            else:
                lo, a, fa = a, b, fb
                b = lo + GOLDEN * (hi - lo)
                fb = cost(b)
        f_hz = (lo + hi) / 2
    if (t[-1] - t[0]) * f_hz < 2:
        return {**out, "hz": float(f_hz), "reason": "under_two_periods"}
    amp, phase, offset, rms = sine_at(t, y, f_hz)
    var = float(np.var(y))
    return {"hz": float(f_hz), "amplitude": amp, "phase_rad": phase, "offset": offset, "rms_residual": rms,
            "r2": None if var == 0 else 1 - rms ** 2 / var, "n": int(t.size), "reason": "ok"}


def active_segment(t_s, x, window_s=1.0, share=0.5, min_ptp=core.MIN_MOTION_MM):
    """(start_s, end_s) of the longest stretch where the target moves: its peak-to-peak position
    over a sliding window_s is at least `share` of the largest such value. The stretch is
    shortened by window_s / 2 at both ends, so the start and stop of the motion are left out.
    Returns (segment or None, reason): "no_motion" if the target never moves min_ptp mm peak to
    peak, "no_steady_motion" if no moving stretch is longer than window_s.
    """
    t, x = np.asarray(t_s, float), np.asarray(x, float)
    ptp = np.full(t.size, np.nan)
    for i in range(t.size):
        w = x[np.abs(t - t[i]) <= window_s / 2]
        w = w[np.isfinite(w)]
        if w.size >= 3:
            ptp[i] = w.max() - w.min()
    if not np.isfinite(ptp).any() or np.nanmax(ptp) < min_ptp:
        return None, "no_motion"
    moving = np.nan_to_num(ptp, nan=0.0) >= share * np.nanmax(ptp)
    best, start = None, None
    for i, m in enumerate(list(moving) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            if best is None or t[i - 1] - t[start] > t[best[1]] - t[best[0]]:
                best = (start, i - 1)
            start = None
    a, b = t[best[0]] + window_s / 2, t[best[1]] - window_s / 2
    return ((float(a), float(b)), "ok") if b > a else (None, "no_steady_motion")


def sine_check(t_s, x_mm, a_m_s2, gain=None, start_s=None, end_s=None, nominal_hz=None, nominal_mm=None):
    """Crank check: the acceleration a sine motion should have, against the camera's.

    x_mm, a_m_s2: one target's position and acceleration (NaN = invalid). gain(f) is the
    acceleration filter's kept share at f (core.accel_gain), if known. Without start/end the
    longest moving stretch is used (active_segment). nominal_hz / nominal_mm: the crank's set
    frequency and amplitude (pin hole), if known.
    """
    t = np.asarray(t_s, float)
    x, a = np.asarray(x_mm, float), np.asarray(a_m_s2, float)
    seg_auto = start_s is None and end_s is None
    if seg_auto:
        seg, why = active_segment(t, x)
        if seg is None:
            return {"reason": why, "segment_s": None}
        start_s, end_s = seg
    start_s = t[0] if start_s is None else start_s
    end_s = t[-1] if end_s is None else end_s
    inside = (t >= start_s) & (t <= end_s)
    out = {"segment_s": [float(start_s), float(end_s)], "segment": "auto" if seg_auto else "given",
           "valid_position": int(np.isfinite(x[inside]).sum()),
           "valid_acceleration": int(np.isfinite(a[inside]).sum()), "frames": int(inside.sum())}
    pos = fit_sine(t[inside], x[inside])
    out["position_fit"] = pos
    if pos["reason"] != "ok":
        return {**out, "reason": f"position_{pos['reason']}"}
    f, amp = pos["hz"], pos["amplitude"]
    w2 = (2 * math.pi * f) ** 2
    expected = amp * w2 / 1000
    acc = fit_sine(t[inside], a[inside], f_hz=f)
    out["acceleration_fit"] = acc
    out.update(hz=f, amplitude_mm=amp, expected_accel_amplitude_m_s2=expected,
               camera_accel_amplitude_m_s2=acc["amplitude"])
    if acc["reason"] != "ok":
        return {**out, "reason": f"acceleration_{acc['reason']}"}
    out["ratio"] = acc["amplitude"] / expected
    # a = -w^2 x, so the acceleration's phase should be the position's + 180 degrees
    d = math.degrees(acc["phase_rad"] - pos["phase_rad"]) - 180
    out["phase_error_deg"] = (d + 180) % 360 - 180
    out["filter_gain"] = None if gain is None else float(gain(f))
    out["ratio_after_filter_gain"] = None if gain is None else out["ratio"] / out["filter_gain"]
    if nominal_hz is not None and nominal_mm is not None:
        nom = nominal_mm * (2 * math.pi * nominal_hz) ** 2 / 1000
        out["nominal"] = {"hz": nominal_hz, "amplitude_mm": nominal_mm, "accel_amplitude_m_s2": nom,
                          "camera_over_nominal": acc["amplitude"] / nom,
                          "measured_hz_minus_nominal": f - nominal_hz,
                          "measured_mm_minus_nominal": amp - nominal_mm}
    out["reason"] = "ok"
    return out


# ---------------------------------------------------------------- reference signals

def interp_valid(t_src, y_src, t_dst, max_gap_s):
    """y_src at t_dst by linear interpolation between valid samples. NaN outside the source's
    span and wherever the two valid samples around t_dst are more than max_gap_s apart."""
    t, y = np.asarray(t_src, float), np.asarray(y_src, float)
    ok = np.isfinite(t) & np.isfinite(y)
    t, y = t[ok], y[ok]
    q = np.asarray(t_dst, float)
    out = np.full(q.shape, np.nan)
    if t.size < 2:
        return out
    j = np.searchsorted(t, q)
    inside = (j > 0) & (j < t.size)
    jj = np.clip(j, 1, t.size - 1)
    inside |= (q == t[0])
    jj = np.where(q == t[0], 1, jj)
    gap_ok = (t[jj] - t[jj - 1]) <= max_gap_s
    use = inside & gap_ok
    out[use] = np.interp(q[use], t, y)
    return out


def smooth(t_s, y, half_s, order):
    """Local least-squares polynomial (value at the centre) over +-half_s: roughly the smoothing
    the camera's acceleration gets, to put a noisy reference on an equal footing. A sample with
    fewer than order + 2 valid neighbours on the window is NaN."""
    t, y = np.asarray(t_s, float), np.asarray(y, float)
    out = np.full(y.shape, np.nan)
    ok = np.isfinite(t) & np.isfinite(y)
    tv, yv = t[ok], y[ok]
    lo = np.searchsorted(tv, t - half_s)
    hi = np.searchsorted(tv, t + half_s, side="right")
    for i in range(t.size):
        if not ok[i] or hi[i] - lo[i] < order + 2:
            continue
        tau = tv[lo[i]:hi[i]] - t[i]
        m = np.vander(tau / half_s, order + 1, increasing=True)
        out[i] = np.linalg.lstsq(m, yv[lo[i]:hi[i]], rcond=None)[0][0]
    return out


def _corr(a, b):
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < MIN_POINTS:
        return np.nan, int(ok.sum())
    a, b = a[ok] - a[ok].mean(), b[ok] - b[ok].mean()
    d = math.sqrt(float(a @ a) * float(b @ b))
    return (np.nan if d == 0 else float(a @ b) / d), int(ok.sum())


TURNED_ROUND = 0.5           # a negative match wins if it leaves at most this share of the positive's misfit
REPEAT_SHARE = 0.98          # another peak this close to the best: the shift is ambiguous
TIE = 0.002                  # matches this close count as equal; the smallest shift is taken


def align(t_m3, m3, t_ref, ref, max_lag_s, max_gap_s, step_s=None, min_overlap=0.5):
    """Time shift between the two signals by cross-correlation: the same event is at time t in
    the camera data and at t + lag_s in the reference. Searched over +-max_lag_s in step_s,
    refined around the best step and by a parabola through the top three.

    The best positive correlation wins. A negative one wins only if it is clearly stronger
    (its unexplained share 1 - r^2 under TURNED_ROUND of the positive's): the reference's X
    then points the other way. (For a pure sine,
    half a period of shift and a sign change look the same, hence the preference.)
    Lags at which fewer than min_overlap of the camera's valid samples have a reference value
    are skipped. Of equally good matches (within TIE) the smallest shift is taken. Other lags
    matching within REPEAT_SHARE of the best are returned as
    `alternatives`: a repeating motion (a crank) only fixes the shift to a whole period, unless
    the record includes the start or stop of the motion.
    Returns {lag_s, correlation, samples, alternatives_s} or None.
    """
    t_m3, m3 = np.asarray(t_m3, float), np.asarray(m3, float)
    need = max(MIN_POINTS, int(min_overlap * np.isfinite(m3).sum()))
    if step_s is None:
        steps = [np.median(np.diff(np.asarray(t_ref, float))), np.median(np.diff(t_m3))]
        step_s = float(min(steps)) / 2

    def corr_at(lag):
        c, n = _corr(m3, interp_valid(t_ref, ref, t_m3 + lag, max_gap_s))
        return (c if n >= need and np.isfinite(c) else np.nan), n

    lags = np.arange(-max_lag_s, max_lag_s + step_s / 2, step_s)
    coarse = np.array([corr_at(lag)[0] for lag in lags])
    if not np.isfinite(coarse).any():
        return None
    pos, neg = np.nanmax(coarse), -np.nanmin(coarse)
    sign = -1.0 if neg > 0 and (1 - neg ** 2) < TURNED_ROUND * (1 - max(pos, 0) ** 2) else 1.0
    score = np.nan_to_num(sign * coarse, nan=-2.0)
    best = float(score.max())
    tops = [i for i in range(len(score)) if score[i] >= best - TIE
            and (i == 0 or score[i] >= score[i - 1]) and (i == len(score) - 1 or score[i] >= score[i + 1])]
    k = min(tops, key=lambda i: abs(lags[i]))         # equal matches: the smallest shift
    peaks = [i for i in range(1, len(score) - 1)
             if score[i] >= score[i - 1] and score[i] >= score[i + 1] and score[i] >= REPEAT_SHARE * best
             and abs(lags[i] - lags[k]) > 3 * step_s]
    fine = lags[k] + np.arange(-step_s, step_s + step_s / 20, step_s / 10)
    fs = np.array([sign * corr_at(lag)[0] for lag in fine])
    j = int(np.nanargmax(fs))
    lag = float(fine[j])
    if 0 < j < len(fine) - 1 and np.isfinite(fs[j - 1:j + 2]).all():
        a, b, c = fs[j - 1:j + 2]
        den = a - 2 * b + c
        if den < 0:
            lag += 0.5 * (a - c) / den * (fine[1] - fine[0])
    corr, n = corr_at(lag)
    alts = sorted({round(float(lags[i]), 4) for i in peaks})
    return {"lag_s": lag, "correlation": float(corr), "samples": n, "alternatives_s": alts}


def compare_series(t_m3, m3, t_ref, ref, max_lag_s=2.0, max_gap_s=None):
    """Camera signal against a reference signal of the same quantity and unit.

    The reference is shifted by the cross-correlation lag and interpolated onto the camera's
    frame times. gain: the least-squares slope of camera on reference (1.0 = same size);
    rms_error: camera - reference after the shift, as they are; rms_error_after_gain: what is
    left once gain and offset are fitted out (shape error). Returns (report, ref_on_m3) where
    ref_on_m3 is the shifted reference on the camera's times (NaN where it has none).
    """
    t_m3, m3 = np.asarray(t_m3, float), np.asarray(m3, float)
    t_ref, ref = np.asarray(t_ref, float), np.asarray(ref, float)
    if max_gap_s is None:
        max_gap_s = 2.5 * float(np.median(np.diff(t_ref)))
    empty = {"lag_s": None, "correlation": None, "gain": None, "offset": None, "rms_error": None,
             "rms_error_after_gain": None, "samples": 0}
    if np.isfinite(m3).sum() < MIN_POINTS or np.isfinite(ref).sum() < MIN_POINTS:
        return {**empty, "reason": "too_few_points"}, np.full(t_m3.shape, np.nan)
    found = align(t_m3, m3, t_ref, ref, max_lag_s, max_gap_s)
    if found is None:
        return {**empty, "reason": "no_overlap"}, np.full(t_m3.shape, np.nan)
    lag, corr = found["lag_s"], found["correlation"]
    r = interp_valid(t_ref, ref, t_m3 + lag, max_gap_s)
    ok = np.isfinite(r) & np.isfinite(m3)
    gain, offset = np.polyfit(r[ok], m3[ok], 1)
    err = m3[ok] - r[ok]
    fit_err = m3[ok] - (gain * r[ok] + offset)
    rep = {"lag_s": lag, "correlation": corr, "gain": float(gain), "offset": float(offset),
           "rms_error": float(np.sqrt(np.mean(err ** 2))), "mean_error": float(err.mean()),
           "rms_error_after_gain": float(np.sqrt(np.mean(fit_err ** 2))),
           "peak_abs_error": float(np.abs(err).max()),
           "camera_rms": float(np.sqrt(np.mean(m3[ok] ** 2))),
           "reference_rms": float(np.sqrt(np.mean(r[ok] ** 2))),
           "samples": int(ok.sum()), "camera_valid": int(np.isfinite(m3).sum()),
           "overlap_s": [float(t_m3[ok][0]), float(t_m3[ok][-1])],
           "other_matching_lags_s": found["alternatives_s"], "reason": "ok"}
    warnings = []
    if corr < 0:
        warnings.append("The best match is with the reference turned round (negative correlation): "
                        "its X axis points the other way. Repeat with the sign flipped.")
    if found["alternatives_s"]:
        warnings.append(f"Other shifts match almost as well ({', '.join(f'{v:+.3f}' for v in found['alternatives_s'])} s):"
                        " the motion repeats, so the shift is only known to a whole period. Record the "
                        "start or stop of the motion, or narrow --max-lag-s around the true shift.")
    if warnings:
        rep["warnings"] = warnings
    return rep, r


def clock_map(lag_s, frame_period_s):
    """Module 4's form trial_t = scale * t + offset_ms, taking the camera's time onto the
    reference's clock. The scale is not estimated (1.0); uncertainty is half a camera frame."""
    if lag_s is None:
        return None
    return {"scale": 1.0, "offset_ms": lag_s * 1000, "method": "cross-correlation",
            "uncertainty_ms": frame_period_s * 1000 / 2,
            "means": "reference_t_ms = 1.0 * camera_t_ms + offset_ms"}


# ---------------------------------------------------------------- rigid card

def across_axis_mm(dets, cfg, zero):
    """Each target's median position across the measurement axis, in mm, from detections
    (core.detect output) of a still scene. +Y is +X turned a quarter turn the way image rows
    run (with +X to the right of the image, +Y points down). None for a target never seen with
    both references."""
    vals = {n: [] for n in cfg["targets"]}
    for det in dets:
        pair = core.reference_pair(det, cfg)
        if pair is None:
            continue
        mid, axis, length = core.reference_frame(pair)
        normal = np.array([-axis[1], axis[0]])
        for name, i in cfg["targets"].items():
            d = det[i]
            if d["usable"]:
                px = float(np.dot(np.array([d["u"], d["v"]]) - mid, normal))
                vals[name].append(px * zero["reference_length_px"] / length * zero["mm_per_px"])
    return {n: (float(np.median(v)) if v else None) for n, v in vals.items()}


def _line_fit(Y, V):
    """Per row of V (frames x targets): V = c + s * (Y - mean Y). Returns slopes and residuals."""
    yc = Y - Y.mean()
    c = V.mean(axis=1)
    s = (V - c[:, None]) @ yc / float(yc @ yc)
    return s, V - c[:, None] - np.outer(s, yc)


def rigid_card(names, across_mm, x_mm, a_m_s2):
    """Targets on one rigid card: how far apart their accelerations are, and how much of that
    the card's turning explains.

    names: target names; across_mm: {name: mm across the axis}; x_mm, a_m_s2: arrays (frames x
    targets), NaN = invalid. A rigid card that moves along X and turns a small angle theta in
    the image plane moves a target at Y by x = x_c + theta * Y, so its acceleration is
    a = a_c + alpha * Y (alpha: angular acceleration). Fitting that line in every frame leaves
    the part no rigid motion can make: measurement error (plus the card bending). It is a
    LOWER bound on the error: errors common to all targets (scale, frame times, the window's
    gain) cancel out here and need an accelerometer or the crank to show.

    Y is taken from the card's centre (the targets' mean Y). theta > 0: a target at +Y moves
    further toward +X. The residual is also given for moving frames only (some target above
    MOVING_M_S2), since a mostly still record would otherwise show mainly the still noise.
    """
    names = list(names)
    Y = np.array([across_mm[n] for n in names], float)
    x, a = np.asarray(x_mm, float), np.asarray(a_m_s2, float)
    yc = Y - Y.mean()
    out = {"targets": names, "across_from_centre_mm": {n: float(v) for n, v in zip(names, yc)}}

    pairs = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            ok = np.isfinite(a[:, i]) & np.isfinite(a[:, j])
            p = {"pair": [names[i], names[j]], "distance_mm": float(abs(Y[i] - Y[j])), "frames": int(ok.sum())}
            if ok.sum() >= MIN_POINTS:
                d = a[ok, j] - a[ok, i]
                c, _ = _corr(a[ok, i], a[ok, j])
                p.update(rms_diff_m_s2=float(np.sqrt(np.mean(d ** 2))), peak_abs_diff_m_s2=float(np.abs(d).max()),
                         correlation=_none_if_nan(c))
            else:
                p.update(rms_diff_m_s2=None, peak_abs_diff_m_s2=None, correlation=None)
            pairs.append(p)
    out["pairs"] = pairs
    usable = [p for p in pairs if p["rms_diff_m_s2"] is not None]
    if len(usable) >= 3 and np.ptp([p["distance_mm"] for p in usable]) > 0:
        dist = np.array([p["distance_mm"] for p in usable])
        rms = np.array([p["rms_diff_m_s2"] for p in usable])
        slope, icpt = np.polyfit(dist, rms, 1)
        c = np.corrcoef(dist, rms)[0, 1] if np.ptp(rms) > 0 else np.nan
        out["diff_vs_distance"] = {"rms_diff_per_100_mm_m_s2": float(slope * 100),
                                   "rms_diff_at_0_mm_m_s2": float(icpt), "correlation": _none_if_nan(c)}
    else:
        out["diff_vs_distance"] = None

    peaks = {}
    for k, n in enumerate(names):
        v = a[:, k][np.isfinite(a[:, k])]
        peaks[n] = float(np.abs(v).max()) if v.size else None
    out["peak_abs_m_s2"] = peaks

    if len(names) < 3 or np.ptp(Y) == 0:
        out["rotation"] = None
        out["reason"] = "need_three_targets_at_different_heights"
        return out
    rows = np.isfinite(a).all(axis=1)
    rot = {"frames": int(rows.sum())}
    if rows.sum() >= MIN_POINTS:
        A = a[rows]
        alpha, res = _line_fit(Y, A)
        moving = np.abs(A).max(axis=1) > MOVING_M_S2
        centre = A.mean(axis=1)
        spread = A - centre[:, None]
        total = float((spread ** 2).sum())
        dof = (len(names) - 2) * rows.sum()
        rot.update(
            angular_accel_peak_rad_s2=float(np.abs(alpha).max() * 1000),
            residual_rms_m_s2={n: float(np.sqrt(np.mean(res[:, k] ** 2))) for k, n in enumerate(names)},
            residual_rms_all_m_s2=float(np.sqrt(np.mean(res ** 2))),
            residual_peak_abs_m_s2=float(np.abs(res).max()),
            frames_moving=int(moving.sum()),
            residual_rms_moving_m_s2=float(np.sqrt(np.mean(res[moving] ** 2))) if moving.any() else None,
            error_estimate_m_s2=float(np.sqrt((res ** 2).sum() / dof)),
            share_of_differences_explained=None if total == 0 else 1 - float((res ** 2).sum()) / total,
            centre_peak_abs_m_s2=float(np.abs(centre).max()),
            turning_peak_abs_m_s2={n: float(np.abs(alpha * yc[k]).max()) for k, n in enumerate(names)})
    xrows = np.isfinite(x).all(axis=1)
    if xrows.sum() >= MIN_POINTS:
        theta, xres = _line_fit(Y, x[xrows])
        rot.update(angle_deg_min=float(np.degrees(theta.min())), angle_deg_max=float(np.degrees(theta.max())),
                   position_residual_rms_mm={n: float(np.sqrt(np.mean(xres[:, k] ** 2))) for k, n in enumerate(names)})
    out["rotation"] = rot
    out["reason"] = "ok" if rows.sum() >= MIN_POINTS else "too_few_frames"
    return out


def rigid_series(names, across_mm, a_m_s2):
    """Per frame: card-centre acceleration, angular acceleration (rad/s^2) and the residuals
    (frames x targets), NaN where a target is invalid. For plots."""
    Y = np.array([across_mm[n] for n in names], float)
    a = np.asarray(a_m_s2, float)
    rows = np.isfinite(a).all(axis=1)
    centre = np.full(a.shape[0], np.nan)
    alpha = np.full(a.shape[0], np.nan)
    res = np.full(a.shape, np.nan)
    if rows.any():
        s, r = _line_fit(Y, a[rows])
        centre[rows], alpha[rows], res[rows] = a[rows].mean(axis=1), s * 1000, r
    return centre, alpha, res
