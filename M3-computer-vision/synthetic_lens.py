"""Make synthetic_board/, computer-drawn chessboard photos through a lens with KNOWN distortion.

It tests calibrate.py and the lens correction: the camera matrix and distortion it should find are
K_TRUE and D_TRUE below. It says nothing about how well a real phone camera calibrates.

    python synthetic_lens.py            -> synthetic_board/view_00.png ...
    python calibrate.py synthetic_board --out synthetic_calibration.json
"""
import argparse
from pathlib import Path

import cv2
import numpy as np

import lens

W, H = 800, 600
K_TRUE = np.array([[700.0, 0, 403.0], [0, 702.0, 297.0], [0, 0, 1]])
D_TRUE = np.array([-0.28, 0.09, 0.0008, -0.0005, 0.0])      # strong barrel, like a wide phone lens
COLS, ROWS, SQUARE_MM = 9, 6, 25.0
DARK, LIGHT = 20.0, 240.0


class Distorter:
    """Where a camera pixel (lens with distortion D) looks, in normalized pinhole coordinates.

    Solved exactly on a 2-pixel grid and interpolated bilinearly in between (the field is smooth,
    so the interpolation error is far below 0.01 px).
    """
    STEP = 2

    def __init__(self, K, D, size):
        w, h = size
        self.u0 = self.v0 = -4.0
        gu = np.arange(self.u0, w + 5, self.STEP, dtype=float)
        gv = np.arange(self.v0, h + 5, self.STEP, dtype=float)
        uu, vv = np.meshgrid(gu, gv)
        pts = np.stack([uu.ravel(), vv.ravel()], 1).reshape(-1, 1, 2)
        self.n = cv2.undistortPointsIter(pts, K, D, None, None, lens.UNDISTORT_CRITERIA).reshape(len(gv), len(gu), 2)

    def __call__(self, u, v):
        fu, fv = (u - self.u0) / self.STEP, (v - self.v0) / self.STEP
        i, j = np.floor(fv).astype(int), np.floor(fu).astype(int)
        a, b = (fv - i)[..., None], (fu - j)[..., None]
        n = self.n
        return (1 - a) * ((1 - b) * n[i, j] + b * n[i, j + 1]) + a * ((1 - b) * n[i + 1, j] + b * n[i + 1, j + 1])


def outer_corners():
    w, h = lens.board_outer_mm(COLS, ROWS, SQUARE_MM)
    s = SQUARE_MM
    return np.array([[-s, -s, 0], [w - s, -s, 0], [-s, h - s, 0], [w - s, h - s, 0]], np.float32)


def render_board(dist, R, t, samples=4):
    """Board seen with rotation R and translation t (mm), each pixel the mean of samples^2 points."""
    p, _ = cv2.projectPoints(outer_corners(), cv2.Rodrigues(R)[0], t, K_TRUE, D_TRUE)
    p = p.reshape(-1, 2)
    x0, y0 = np.maximum(np.floor(p.min(0)).astype(int) - 3, 0)
    x1, y1 = np.minimum(np.ceil(p.max(0)).astype(int) + 4, [W, H])
    off = (np.arange(samples) + 0.5) / samples - 0.5
    uu, vv = np.meshgrid((np.arange(x0, x1, dtype=float)[:, None] + off).ravel(),
                         (np.arange(y0, y1, dtype=float)[:, None] + off).ravel())
    n = dist(uu, vv)
    Mi = np.linalg.inv(np.column_stack([R[:, 0], R[:, 1], t]))       # image ray -> board plane
    x, y = n[..., 0], n[..., 1]
    z = Mi[2, 0] * x + Mi[2, 1] * y + Mi[2, 2]
    bx = (Mi[0, 0] * x + Mi[0, 1] * y + Mi[0, 2]) / z
    by = (Mi[1, 0] * x + Mi[1, 1] * y + Mi[1, 2]) / z
    c, r = np.floor(bx / SQUARE_MM) + 1, np.floor(by / SQUARE_MM) + 1   # square index, 0..cols
    black = (c >= 0) & (c <= COLS) & (r >= 0) & (r <= ROWS) & ((c + r) % 2 == 0)
    img = np.full((H, W), LIGHT, np.uint8)
    patch = np.where(black, DARK, LIGHT).reshape(y1 - y0, samples, x1 - x0, samples).mean(axis=(1, 3))
    img[y0:y1, x0:x1] = np.round(patch).astype(np.uint8)
    return img


def poses(n, seed=3):
    """n board poses that keep the whole board in the image, spread over a 3 x 3 grid of places
    (the corners of the image matter most for distortion) and tilted up to 30 degrees."""
    rng = np.random.default_rng(seed)
    centre = lens.board_points(COLS, ROWS, SQUARE_MM).mean(0)
    places = [(x, y) for y in (0.2, 0.5, 0.8) for x in (0.2, 0.5, 0.8)]
    out = []
    while len(out) < n:
        px, py = places[len(out) % len(places)]
        R, _ = cv2.Rodrigues(rng.uniform(-30, 30, 3) * np.array([1, 1, 0.5]) * np.pi / 180)
        z = rng.uniform(500, 750)
        aim = np.array([(px * W - K_TRUE[0, 2]) / K_TRUE[0, 0] * z, (py * H - K_TRUE[1, 2]) / K_TRUE[1, 1] * z, z])
        t = aim - R @ centre
        p, _ = cv2.projectPoints(outer_corners(), cv2.Rodrigues(R)[0], t, K_TRUE, D_TRUE)
        p = p.reshape(-1, 2)
        if p.min() > 5 and p[:, 0].max() < W - 5 and p[:, 1].max() < H - 5:
            out.append((R, t))
    return out


def board_images(n=15):
    dist = Distorter(K_TRUE, D_TRUE, (W, H))
    return [render_board(dist, R, t) for R, t in poses(n)]


def distort_image(img, K, D):
    """The image a lens with distortion D would give of the pinhole image img (same K)."""
    h, w = img.shape[:2]
    uu, vv = np.meshgrid(np.arange(w, dtype=float), np.arange(h, dtype=float))
    n = Distorter(K, D, (w, h))(uu, vv)
    mx = (n[..., 0] * K[0, 0] + K[0, 2]).astype(np.float32)
    my = (n[..., 1] * K[1, 1] + K[1, 2]).astype(np.float32)
    return cv2.remap(img, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def write_png(path, img):
    """cv2.imwrite cannot open paths with non-ASCII characters on Windows; this can."""
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise OSError(f"cannot encode {path}")
    Path(path).write_bytes(buf.tobytes())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", default="synthetic_board")
    p.add_argument("--views", type=int, default=15)
    a = p.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for k, img in enumerate(board_images(a.views)):
        write_png(out / f"view_{k:02d}.png", img)
    print(f"Wrote {a.views} board images to {out} ({W}x{H}, board {COLS}x{ROWS} inner corners, "
          f"{SQUARE_MM:g} mm squares).")
    print("True camera matrix:", K_TRUE.tolist())
    print("True distortion (k1 k2 p1 p2 k3):", D_TRUE.tolist())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
