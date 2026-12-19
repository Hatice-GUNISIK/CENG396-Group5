"""Lens calibration (F03) and lens correction of marker corners (F02 + the correction part of F07).

No windows or files here, so it can be unit tested; calibrate.py and track.py do the reading and
writing. Only the detected marker corners are corrected (cv2.undistortPoints), not the whole image:
the markers are found in the camera's own image and their corners are then moved to where a lens
without distortion would have put them. That is much cheaper than remapping every frame and gives
the same positions to well under 0.1 pixel.
"""
import hashlib
import json
import math

import cv2
import numpy as np

from core import SetupError

KIND = "strata_m3_lens_calibration"
VERSION = 1
UNDISTORT_CRITERIA = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 100, 1e-10)
SUBPIX_CRITERIA = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 100, 1e-5)


def board_outer_mm(cols, rows, square_mm):
    """Width and height of the printed board: (cols + 1) x (rows + 1) squares."""
    return (cols + 1) * square_mm, (rows + 1) * square_mm


def board_squares(cols, rows, square_mm):
    """Black squares of a board with cols x rows INNER corners, as (x_mm, y_mm) of their top-left
    corner, measured from the top-left of the board (y down). The top-left square is black."""
    return [(c * square_mm, r * square_mm)
            for r in range(rows + 1) for c in range(cols + 1) if (r + c) % 2 == 0]


def board_points(cols, rows, square_mm):
    """Inner corners on the board plane (z = 0), in the order OpenCV finds them: row by row."""
    pts = np.zeros((rows * cols, 3), np.float32)
    pts[:, :2] = np.mgrid[0:cols, 0:rows].T.reshape(-1, 2) * square_mm
    return pts


def check_board(cols, rows, square_mm):
    if not (isinstance(cols, int) and isinstance(rows, int) and cols >= 3 and rows >= 3):
        raise SetupError("The board needs at least 3 x 3 inner corners.")
    if cols == rows:
        raise SetupError("Use a board with different inner-corner counts (e.g. 9 x 6), so its "
                         "orientation is never ambiguous.")
    if not (_finite(square_mm) and square_mm > 0):
        raise SetupError("The square size must be a positive number of mm.")


def find_board(gray, cols, rows):  # F03: detect and refine the board corners
    """Inner corners (N x 2, float32) or None if the whole board is not found.

    findChessboardCorners + cornerSubPix: on rendered boards with a known lens it gave corners
    about twice as accurate as findChessboardCornersSB, and it is much faster. The refinement
    window follows the size of the squares in the image (a quarter of the smallest one).
    """
    ok, corners = cv2.findChessboardCorners(
        gray, (cols, rows), flags=cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE)
    if not ok:
        return None
    grid = corners.reshape(rows, cols, 2)
    step = min(np.linalg.norm(np.diff(grid, axis=1), axis=2).min(),
               np.linalg.norm(np.diff(grid, axis=0), axis=2).min())
    half = int(np.clip(step / 4, 2, 11))
    corners = cv2.cornerSubPix(gray, corners, (half, half), (-1, -1), SUBPIX_CRITERIA)
    return corners.reshape(-1, 2).astype(np.float32)


def calibrate(views, image_size, cols, rows, square_mm, min_views=10, max_rms_px=1.0):  # F03
    """Solve the camera matrix and distortion from board views.

    views: list of (name, corners) with corners from find_board, all from images of image_size
    (width, height). Views far worse than the rest (more than 3 x the median error and over
    0.5 px) are dropped once and the solve is repeated. Returns the calibration as a dict ready for
    JSON (see to_record); raises SetupError when there are too few views or the error is too large.
    """
    check_board(cols, rows, square_mm)
    size = _size(image_size)
    if len(views) < min_views:
        raise SetupError(f"Only {len(views)} usable board views; at least {min_views} are needed. "
                         "Show the whole board from more positions and angles.")
    obj = board_points(cols, rows, square_mm)
    kept, dropped = list(views), []
    for attempt in (1, 2):
        rms, K, D, errs = _solve(kept, obj, size)
        med = float(np.median(errs))
        bad = [k for k, e in enumerate(errs) if e > 3 * med and e > 0.5]
        if attempt == 2 or not bad or len(kept) - len(bad) < min_views:
            break
        dropped += [{"name": kept[k][0], "reason": "large_error", "rms_px": round(errs[k], 4)} for k in bad]
        kept = [v for k, v in enumerate(kept) if k not in bad]
    if not rms <= max_rms_px:
        raise SetupError(f"Reprojection error {rms:.3f} px is above the limit {max_rms_px} px. Use sharper, "
                         "still images (no motion blur) and check that the board is flat.")
    return to_record(K, D, size, rms, cols, rows, square_mm, max_rms_px,
                     [{"name": n, "rms_px": round(e, 4)} for (n, _), e in zip(kept, errs)], dropped)


def _solve(views, obj, size):
    image_pts = [np.asarray(c, np.float32).reshape(-1, 1, 2) for _, c in views]
    rms, K, D, rvecs, tvecs = cv2.calibrateCamera([obj] * len(views), image_pts, size, None, None)
    errs = []
    for pts, r, t in zip(image_pts, rvecs, tvecs):
        proj, _ = cv2.projectPoints(obj, r, t, K, D)
        errs.append(float(np.sqrt(np.mean(np.sum((proj - pts) ** 2, axis=2)))))
    return float(rms), K, D.ravel(), errs


def to_record(K, D, image_size, rms, cols, rows, square_mm, max_rms_px, views, rejected=()):
    K = [[float(v) for v in row] for row in np.asarray(K, float)]
    D = [float(v) for v in np.asarray(D, float).ravel()]
    size = list(_size(image_size))
    digest = hashlib.sha256(json.dumps([K, D, size]).encode()).hexdigest()[:12]
    return {"kind": KIND, "version": VERSION, "calibration_id": f"lens_{digest}",
            "image_size": size, "camera_matrix": K, "dist_coeffs": D,
            "distortion_model": "opencv k1 k2 p1 p2 k3",
            "rms_px": round(float(rms), 4), "max_rms_px": max_rms_px,
            "board": {"inner_corners": [cols, rows], "square_mm": square_mm},
            "views_used": len(views), "views": list(views), "views_rejected": list(rejected)}


class Lens:  # F02 (load) and the corner correction of F07
    def __init__(self, record):
        """record: a dict as written by calibrate.py. Raises SetupError if it is not usable."""
        try:
            if record.get("kind") != KIND:
                raise SetupError("This is not a Module 3 lens calibration file.")
            K = np.asarray(record["camera_matrix"], float)
            D = np.asarray(record["dist_coeffs"], float).ravel()
            size = _size(record["image_size"])
            cal_id = record["calibration_id"]
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise SetupError(f"Calibration file is malformed: {e!r}")
        if K.shape != (3, 3) or D.size not in (4, 5, 8, 12, 14):
            raise SetupError("Calibration needs a 3 x 3 camera matrix and 4, 5, 8, 12 or 14 distortion values.")
        if not (np.all(np.isfinite(K)) and np.all(np.isfinite(D))):
            raise SetupError("Calibration contains values that are not finite numbers.")
        fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
        if not (fx > 0 and fy > 0 and 0 <= cx <= size[0] and 0 <= cy <= size[1]
                and K[1, 0] == K[2, 0] == K[2, 1] == 0 and K[2, 2] == 1):
            raise SetupError("Calibration camera matrix is not valid (focal lengths, centre or last row).")
        if not isinstance(cal_id, str) or not cal_id:
            raise SetupError("Calibration has no calibration_id.")
        self.K, self.D, self.size, self.id = K, D, size, cal_id
        self.record = record

    def check_size(self, width, height):
        """The camera image must have the size the lens was calibrated at."""
        if (width, height) != self.size:
            raise SetupError(f"The image is {width}x{height} but the lens calibration {self.id} was made at "
                             f"{self.size[0]}x{self.size[1]}. Calibrate at this size, or set the camera to the "
                             "calibrated size.")

    def undistort(self, pts):
        """Pixel points (N x 2) in the camera image -> where a distortion-free lens with the same
        camera matrix would put them (N x 2, float64)."""
        src = np.asarray(pts, np.float64).reshape(-1, 1, 2)
        out = cv2.undistortPointsIter(src, self.K, self.D, None, self.K, UNDISTORT_CRITERIA)
        return out.reshape(-1, 2)

    def info(self, path=None):
        """For metadata.json."""
        r = self.record
        out = {"calibration_id": self.id, "image_size": list(self.size),
               "camera_matrix": self.K.tolist(), "dist_coeffs": self.D.tolist(),
               "rms_px": r.get("rms_px"), "views_used": r.get("views_used"), "created": r.get("created")}
        if path is not None:
            out["file"] = str(path)
        return out


def load(path):  # F02
    try:
        with open(path, encoding="utf-8") as f:
            record = json.load(f)
    except (OSError, ValueError) as e:
        raise SetupError(f"Cannot read calibration {path}: {e!r}")
    if not isinstance(record, dict):
        raise SetupError(f"Calibration {path} is not a JSON object.")
    return Lens(record)


def _size(image_size):
    try:
        w, h = (int(v) for v in image_size)
    except (TypeError, ValueError):
        raise SetupError("Image size must be two positive whole numbers (width, height).")
    if w <= 0 or h <= 0 or list(image_size) != [w, h]:
        raise SetupError("Image size must be two positive whole numbers (width, height).")
    return w, h


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
