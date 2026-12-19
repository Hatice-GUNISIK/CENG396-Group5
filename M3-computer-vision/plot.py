"""Plot a run: acceleration (main) and displacement, per target, vs time. OpenCV only, no matplotlib.

Usage: python plot.py trials/<trial_id>
Writes plot.png (acceleration, m/s^2) and plot_displacement.png (mm) into the trial folder,
and prints the peak and RMS acceleration and the median position of every still period >= 1 s.
Runs made before acceleration was added only get the displacement plot.
"""
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

COLORS = [(180, 90, 20), (40, 140, 40), (20, 120, 220), (150, 40, 150)]


def load(d):
    recs = [json.loads(s) for s in (d / "measurements.jsonl").read_text(encoding="utf-8").splitlines()]
    names = [m["name"] for m in recs[0]["markers"]]
    t = np.array([r["t_ms"] for r in recs]) / 1000

    def series(key):
        return {n: np.array([np.nan if r["markers"][i].get(key) is None else r["markers"][i][key]
                             for r in recs]) for i, n in enumerate(names)}

    has_accel = "ax_m_s2" in recs[0]["markers"][0]
    return t, series("x_mm"), (series("ax_m_s2") if has_accel else None)


def nice_step(span):
    raw = span / 6
    p = 10 ** math.floor(math.log10(raw))
    return next(m * p for m in (1, 2, 2.5, 5, 10) if m * p >= raw)


def draw(path, title, t, X, unit, fmt, symmetric):
    names = list(X)
    W, PH, L, R, T = 1400, 230, 95, 30, 50
    img = np.full((T + PH * len(names) + 50, W, 3), 255, np.uint8)
    vals = np.concatenate([v[~np.isnan(v)] for v in X.values()] or [np.zeros(1)])
    if vals.size == 0:
        vals = np.zeros(1)
    if symmetric:
        m = max(float(np.abs(vals).max()), 1e-3)
        step = nice_step(2 * m)
        hi = math.ceil(m / step) * step
        lo = -hi
    else:
        lo, hi = min(float(vals.min()), -1.0), max(float(vals.max()), 1.0)
        step = nice_step(hi - lo)
        lo, hi = math.floor(lo / step) * step, math.ceil(hi / step) * step
    tx = lambda s: int(L + (s - t[0]) / max(t[-1] - t[0], 1e-9) * (W - L - R))
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, title, (L, 30), font, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    for k, n in enumerate(names):
        top, bot = T + k * PH + 15, T + (k + 1) * PH - 25
        ty = lambda v: int(bot - (v - lo) / (hi - lo) * (bot - top))
        cv2.rectangle(img, (L, top), (W - R, bot), (0, 0, 0), 1)
        for v in np.arange(lo, hi + step / 2, step):
            cv2.line(img, (L, ty(v)), (W - R, ty(v)), (150, 150, 150) if abs(v) < step / 2 else (225, 225, 225), 1)
            cv2.putText(img, "0" if abs(v) < step / 2 else fmt % v, (L - 60, ty(v) + 4), font, 0.4, (90, 90, 90),
                        1, cv2.LINE_AA)
        for s in range(int(t[0]), int(t[-1]) + 1, 2):
            cv2.line(img, (tx(s), bot), (tx(s), bot + 4), (0, 0, 0), 1)
            if k == len(names) - 1:
                cv2.putText(img, str(s), (tx(s) - 6, bot + 18), font, 0.4, (0, 0, 0), 1, cv2.LINE_AA)
        x = X[n]
        for i in range(1, len(t)):
            if not (np.isnan(x[i]) or np.isnan(x[i - 1])):
                cv2.line(img, (tx(t[i - 1]), ty(x[i - 1])), (tx(t[i]), ty(x[i])), COLORS[k % 4], 2, cv2.LINE_AA)
        for i in np.where(np.isnan(x))[0]:
            cv2.line(img, (tx(t[i]), bot - 8), (tx(t[i]), bot), (0, 0, 230), 1)
        bad = int(np.isnan(x).sum())
        cv2.putText(img, f"{n} ({unit})   valid {len(x) - bad}/{len(x)}", (L + 8, top + 18), font, 0.55,
                    COLORS[k % 4], 2, cv2.LINE_AA)
    cv2.imwrite(str(path), img)


def stops(t, X, max_step_mm=0.3, min_s=1.0):
    still = np.ones(len(t), bool)
    for x in X.values():
        still &= ~np.isnan(x) & (np.abs(np.diff(x, prepend=x[0])) < max_step_mm)
    out, i = [], 0
    while i < len(t):
        if still[i]:
            j = i
            while j + 1 < len(t) and still[j + 1]:
                j += 1
            if t[j] - t[i] >= min_s:
                out.append((t[i], t[j], {n: float(np.median(v[i:j + 1])) for n, v in X.items()}))
            i = j + 1
        else:
            i += 1
    return out


def main(argv):
    d = Path(argv[0])
    t, X, A = load(d)
    note = "Red ticks = invalid frame (null)."
    if A is not None:
        draw(d / "plot.png", f"{d.name}: acceleration from camera (m/s^2) vs time (s). {note}", t, A,
             "m/s2", "%+g", True)
        print(f"Saved {d / 'plot.png'} (acceleration)")
        print("acceleration   peak |a|    RMS     valid")
        for n, a in A.items():
            v = a[~np.isnan(a)]
            if v.size:
                print(f"  {n:<9} {np.abs(v).max():8.3f} {np.sqrt((v ** 2).mean()):8.3f}   {v.size}/{a.size}  m/s2")
            else:
                print(f"  {n:<9}  no valid acceleration")
    disp = d / ("plot_displacement.png" if A is not None else "plot.png")
    draw(disp, f"{d.name}: displacement (mm) vs time (s). {note}", t, X, "mm", "%+g", False)
    print(f"Saved {disp} (displacement)")
    print("stop  from-to (s)     " + "  ".join(f"{n:>8}" for n in X) + "   (mm)")
    for k, (a, b, v) in enumerate(stops(t, X), 1):
        print(f"{k:>3}  {a:5.1f}-{b:5.1f}    " + "  ".join(f"{v[n]:+8.2f}" for n in X))


if __name__ == "__main__":
    main(sys.argv[1:])
