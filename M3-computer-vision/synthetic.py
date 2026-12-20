"""Make synthetic.mp4, a computer-drawn test video with known motion, and synthetic_truth.csv.

It tests the program's arithmetic and missing-marker handling. It says nothing about real accuracy.
"""
import csv
import math
from pathlib import Path

import cv2
import numpy as np

import core

W, H, FPS, STILL_S, MOVE_S = 1280, 720, 30, 2.0, 5.0
MM_PER_PX, SIZE_PX = 0.5, 80                     # 40 mm markers; true scale 0.5 mm/px
HOME = {"REF_LEFT": (200, 620), "REF_RIGHT": (1080, 620), "BASE": (640, 620),
        "FLOOR_1": (640, 470), "FLOOR_2": (640, 320), "FLOOR_3": (640, 170)}
REF_MM = (1080 - 200) * MM_PER_PX                # 440 mm
AMP = {"BASE": (20, 0.0), "FLOOR_1": (14, 0.4), "FLOOR_2": (10, 0.8), "FLOOR_3": (8, 1.2)}
HIDE = {"FLOOR_3": (3.5, 4.0), "REF_RIGHT": (5.0, 5.3)}   # seconds


def truth_mm(name, t):
    if name not in AMP or t < STILL_S:
        return 0.0
    a, phase = AMP[name]
    tau = t - STILL_S
    return a * min(1.0, tau) * math.sin(2 * math.pi * 0.8 * tau - phase)


def truth_accel_m_s2(name, t):
    """True acceleration where the motion is a pure sine (from 1 s after the start of motion)."""
    if name not in AMP or t < STILL_S + 1.0:
        return None
    a, phase = AMP[name]
    w = 2 * math.pi * 0.8
    return -a * w * w * math.sin(w * (t - STILL_S) - phase) / 1000


def hidden(name, t):
    return name in HIDE and HIDE[name][0] <= t < HIDE[name][1]


def render(cfg, positions, size=SIZE_PX, sizes=None):
    """positions: {name: (u, v)} sub-pixel centres. Names left out are not drawn."""
    img = np.full((H, W), 235, np.uint8)
    d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, cfg["dictionary"]))
    ids = {**cfg["references"], **cfg["targets"]}
    for name, (u, v) in positions.items():
        src = cv2.copyMakeBorder(cv2.aruco.generateImageMarker(d, ids[name], 96),
                                 16, 16, 16, 16, cv2.BORDER_CONSTANT, value=255)
        s = (sizes or {}).get(name, size) / 96
        m = np.array([[s, 0, u - s * 63.5], [0, s, v - s * 63.5]])
        cv2.warpAffine(src, m, (W, H), dst=img, flags=cv2.INTER_LINEAR,
                       borderMode=cv2.BORDER_TRANSPARENT)
    return cv2.GaussianBlur(img, (3, 3), 0.7)


def main():
    cfg = core.load_config(Path(__file__).with_name("config.json"))
    out = cv2.VideoWriter("synthetic.mp4", cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    if not out.isOpened():
        raise SystemExit("Cannot write synthetic.mp4")
    rng = np.random.default_rng(0)
    with open("synthetic_truth.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["video_frame", "t_s"] + list(AMP))
        for i in range(int((STILL_S + MOVE_S) * FPS)):
            t = i / FPS
            pos = {n: (u + truth_mm(n, t) / MM_PER_PX, v) for n, (u, v) in HOME.items()
                   if not hidden(n, t)}
            g = render(cfg, pos).astype(float) + rng.normal(0, 3, (H, W))
            out.write(cv2.cvtColor(np.clip(g, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR))
            w.writerow([i, f"{t:.4f}"] + [f"{truth_mm(n, t):.4f}" for n in AMP])
    out.release()
    print(f"Wrote synthetic.mp4. Run: python track.py synthetic.mp4 --ref-mm {REF_MM:g} --zero-at 0")


if __name__ == "__main__":
    main()
