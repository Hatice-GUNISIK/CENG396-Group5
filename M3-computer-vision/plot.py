"""Draw x_mm vs time for each target and list the stops (OpenCV only, no matplotlib).

Usage: python plot.py trials/<trial_id>
Writes <trial_dir>/plot.png and prints the median value of every still period >= 1 s.
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np


def load(d):
    recs = [json.loads(s) for s in (d / "measurements.jsonl").read_text().splitlines()]
    names = [m["name"] for m in recs[0]["markers"]]
    t = np.array([r["t_ms"] for r in recs]) / 1000
    x = {n: np.array([np.nan if r["markers"][i]["x_mm"] is None else r["markers"][i]["x_mm"] for r in recs])
         for i, n in enumerate(names)}
    return t, x


def draw(d, t, X):
    names = list(X)
    W, PH, L, R, T = 1400, 230, 90, 30, 50
    img = np.full((T + PH * len(names) + 50, W, 3), 255, np.uint8)
    lo = np.floor(min(np.nanmin(v) for v in X.values()) / 10) * 10
    hi = np.ceil(max(np.nanmax(v) for v in X.values()) / 10) * 10
    lo, hi = min(lo, -10), max(hi, 10)
    step = 10 if hi - lo <= 100 else 20
    tx = lambda s: int(L + (s - t[0]) / (t[-1] - t[0]) * (W - L - R))
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, f"{d.name}: x along reference axis (mm) vs time (s). Red ticks = invalid frame (null).",
                (L, 30), font, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    colors = [(180, 90, 20), (40, 140, 40), (20, 120, 220), (150, 40, 150)]
    for k, n in enumerate(names):
        top, bot = T + k * PH + 15, T + (k + 1) * PH - 25
        ty = lambda v: int(bot - (v - lo) / (hi - lo) * (bot - top))
        cv2.rectangle(img, (L, top), (W - R, bot), (0, 0, 0), 1)
        for v in np.arange(lo, hi + 1, step):
            cv2.line(img, (L, ty(v)), (W - R, ty(v)), (225, 225, 225) if v else (150, 150, 150), 1)
            cv2.putText(img, f"{v:+.0f}" if v else "0", (L - 45, ty(v) + 4), font, 0.4, (90, 90, 90), 1, cv2.LINE_AA)
        for s in range(int(t[0]), int(t[-1]) + 1, 2):
            cv2.line(img, (tx(s), bot), (tx(s), bot + 4), (0, 0, 0), 1)
            if k == len(names) - 1:
                cv2.putText(img, str(s), (tx(s) - 6, bot + 18), font, 0.4, (0, 0, 0), 1, cv2.LINE_AA)
        x = X[n]
        for i in range(1, len(t)):
            if not (np.isnan(x[i]) or np.isnan(x[i - 1])):
                cv2.line(img, (tx(t[i - 1]), ty(x[i - 1])), (tx(t[i]), ty(x[i])), colors[k % 4], 2, cv2.LINE_AA)
        for i in np.where(np.isnan(x))[0]:
            cv2.line(img, (tx(t[i]), bot - 8), (tx(t[i]), bot), (0, 0, 230), 1)
        bad = int(np.isnan(x).sum())
        cv2.putText(img, f"{n}   valid {len(x) - bad}/{len(x)}", (L + 8, top + 18), font, 0.55, colors[k % 4], 2,
                    cv2.LINE_AA)
    cv2.imwrite(str(d / "plot.png"), img)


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
    t, X = load(d)
    draw(d, t, X)
    print(f"Saved {d / 'plot.png'}")
    print("stop  from-to (s)     " + "  ".join(f"{n:>8}" for n in X))
    for k, (a, b, v) in enumerate(stops(t, X), 1):
        print(f"{k:>3}  {a:5.1f}-{b:5.1f}    " + "  ".join(f"{v[n]:+8.2f}" for n in X))


if __name__ == "__main__":
    main(sys.argv[1:])
