"""Lens calibration (F03): find the camera matrix and lens distortion from chessboard views.

Print the board with make_board.py, then show it to the camera that will measure, at the SAME
resolution and zoom as the trials, from 15-20 places and angles (all of the image, corners too;
tilted up to ~30 degrees; held still, no motion blur). Then one of:

    calibrate.py photos/                      a folder of images (png, jpg, bmp, tif)
    calibrate.py board.mov                    a video: a frame is tried every --every-s seconds
    calibrate.py --camera N --width 1920 --height 1080 --seconds 60
                                              live: a window shows the board when it is found; Q stops

Use the camera itself for the views: phone photos have another size and crop than the video, so
they would not fit. A live trial's raw.avi works as a video too.

Writes calibration.json (camera matrix, distortion, image size, calibration_id, reprojection error
per view). Give it to track.py with --calibration. If the calibration fails (too few views, mixed
image sizes, error above --max-rms), nothing is written and an earlier file stays as it was.
"""
import argparse
import datetime
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

import lens
import sources
from core import SetupError

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}


class Views:
    """Board views of one image size; images of another size are rejected (F03)."""

    def __init__(self, cols, rows):
        self.cols, self.rows = cols, rows
        self.size, self.found, self.rejected, self.tried = None, [], [], 0

    def add(self, name, gray):
        """Returns the corners if the board was found in this image (and it has the right size)."""
        self.tried += 1
        size = (gray.shape[1], gray.shape[0])
        if self.size is None:
            self.size = size
        elif size != self.size:
            self.rejected.append({"name": name, "reason": f"size {size[0]}x{size[1]}, the others are "
                                                          f"{self.size[0]}x{self.size[1]}"})
            return None
        corners = lens.find_board(gray, self.cols, self.rows)
        if corners is None:
            self.rejected.append({"name": name, "reason": "no_board"})
        else:
            self.found.append((name, corners))
        return corners


def read_gray(path):
    """cv2.imread cannot open paths with non-ASCII characters on Windows; this can."""
    data = np.fromfile(str(path), np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE) if data.size else None


def from_folder(folder, views):
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    if not files:
        raise SetupError(f"No images ({', '.join(sorted(IMAGE_SUFFIXES))}) in {folder}.")
    for p in files:
        gray = read_gray(p)
        if gray is None:
            views.rejected.append({"name": p.name, "reason": "unreadable"})
        else:
            views.add(p.name, gray)


def from_frames(source, views, every_s, seconds=None, window=False, save=None):
    """Try a frame every every_s seconds of source time; stop at the end, after seconds, or Q."""
    next_t, start = None, time.monotonic()
    for frame in source:
        if seconds is not None and time.monotonic() - start > seconds:
            break
        found = None
        if next_t is None or frame.t_ms >= next_t:
            next_t = frame.t_ms + every_s * 1000
            gray = cv2.cvtColor(frame.image, cv2.COLOR_BGR2GRAY)
            name = f"frame_{frame.video_frame:06d}"
            found = views.add(name, gray)
            if found is not None and save is not None:
                ok, buf = cv2.imencode(".png", frame.image)
                if ok:
                    (save / f"{name}.png").write_bytes(buf.tobytes())
        if window:
            view = frame.image.copy()
            if found is not None:
                cv2.drawChessboardCorners(view, (views.cols, views.rows), found.reshape(-1, 1, 2), True)
            cv2.putText(view, f"views {len(views.found)}  (Q stops)", (20, 40), cv2.FONT_HERSHEY_SIMPLEX,
                        1.0, (0, 220, 0), 2, cv2.LINE_AA)
            cv2.imshow("calibrate", view)
            if cv2.waitKey(1) & 0xFF in (ord("q"), ord("Q")):
                break


def spread_out(found, most):
    """At most `most` views, evenly over the list (calibrateCamera slows down with many)."""
    if len(found) <= most:
        return found
    keep = np.round(np.linspace(0, len(found) - 1, most)).astype(int)
    return [found[k] for k in keep]


def write_json_safely(path, data):
    """Write next to the target, then replace it, so a failure never leaves half a file."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="")
    os.replace(tmp, path)


def run(a):
    lens.check_board(a.cols, a.rows, a.square_mm)
    if (a.input is None) == (a.camera is None):
        raise SetupError("Give one input: a folder of images, a video file, or --camera N.")
    if a.camera is None and any(v is not None for v in (a.width, a.height, a.fps, a.backend, a.seconds)):
        raise SetupError("--width, --height, --fps, --backend and --seconds are for --camera.")
    for name in ("every_s", "max_rms", "seconds"):
        v = getattr(a, name)
        if v is not None and not v > 0:
            raise SetupError(f"--{name.replace('_', '-')} must be positive.")
    if a.min_views < 3 or a.max_views < a.min_views:
        raise SetupError("--min-views must be at least 3 and --max-views at least --min-views.")

    views = Views(a.cols, a.rows)
    if a.camera is not None:
        save = Path(a.save_views) if a.save_views else Path(a.out).with_name("calibration_views")
        save.mkdir(parents=True, exist_ok=True)
        source = sources.CameraSource(a.camera, a.backend, a.width, a.height, a.fps)
        for w in source.warnings:
            print("WARNING:", w)
        described = {"kind": "camera", "camera": a.camera, "backend": source.backend, "actual": source.actual,
                     "saved_views": str(save.resolve())}
        until = (f"for {a.seconds:g} s" if a.seconds else
                 "until you press Q" if not a.no_window else "until Ctrl+C")
        print(f"Camera {a.camera}: {source.actual['width']}x{source.actual['height']}. Show the board {until}.")
        try:
            from_frames(source, views, a.every_s, a.seconds, not a.no_window, save)
        except KeyboardInterrupt:
            pass
        finally:
            source.close()
            if not a.no_window:
                cv2.destroyAllWindows()
    elif Path(a.input).is_dir():
        described = {"kind": "images", "folder": str(Path(a.input).resolve())}
        from_folder(a.input, views)
    else:
        described = {"kind": "video", "video": str(Path(a.input).resolve()), "every_s": a.every_s}
        with sources.VideoFileSource(a.input) as source:
            from_frames(source, views, a.every_s)

    for r in views.rejected:
        if r["reason"] != "no_board" or described["kind"] == "images":
            print(f"  not used: {r['name']}: {r['reason']}")
    print(f"Board found in {len(views.found)} of {views.tried} images.")
    if views.size is None:
        raise SetupError("No image could be read.")
    used = spread_out(views.found, a.max_views)
    cal = lens.calibrate(used, views.size, a.cols, a.rows, a.square_mm, a.min_views, a.max_rms)
    cal["views_rejected"] = cal["views_rejected"] + [r for r in views.rejected if r["reason"] != "no_board"]
    cal.update({"created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                "source": described, "images_tried": views.tried, "board_found": len(views.found),
                "opencv": cv2.__version__,
                "note": "Demonstration calibration. rms_px is the fit to these views, not a measured accuracy."})
    write_json_safely(a.out, cal)
    K, D = cal["camera_matrix"], cal["dist_coeffs"]
    print(f"Wrote {a.out}: {cal['calibration_id']}, {cal['views_used']} views, image {views.size[0]}x{views.size[1]}, "
          f"reprojection error {cal['rms_px']:.3f} px (limit {a.max_rms} px).")
    print(f"  fx {K[0][0]:.1f}  fy {K[1][1]:.1f}  cx {K[0][2]:.1f}  cy {K[1][2]:.1f}  "
          f"k1 {D[0]:+.4f}  k2 {D[1]:+.4f}  p1 {D[2]:+.5f}  p2 {D[3]:+.5f}  k3 {D[4]:+.4f}")
    worst = max(cal["views"], key=lambda v: v["rms_px"])
    print(f"  worst view {worst['name']}: {worst['rms_px']:.3f} px")
    for r in cal["views_rejected"]:
        if r["reason"] == "large_error":
            print(f"  dropped {r['name']}: error {r['rms_px']:.3f} px, far above the others")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("input", nargs="?", help="folder of board images, or a video of the board")
    p.add_argument("--camera", type=int, metavar="N", help="take the views live from camera N")
    p.add_argument("--backend", choices=sorted(sources.BACKENDS),
                   help=f"camera backend (default on this system: {sources.default_backend()})")
    p.add_argument("--width", type=int, help="camera: image width (use the one of the trials)")
    p.add_argument("--height", type=int, help="camera: image height (use the one of the trials)")
    p.add_argument("--fps", type=float, help="camera: frame rate")
    p.add_argument("--seconds", type=float, help="camera: stop after this many seconds")
    p.add_argument("--no-window", action="store_true", help="camera: no preview window")
    p.add_argument("--save-views", metavar="DIR",
                   help="camera: keep the frames with the board here (default: calibration_views/ next to --out)")
    p.add_argument("--cols", type=int, default=9, help="inner corners along the board (default 9)")
    p.add_argument("--rows", type=int, default=6, help="inner corners across the board (default 6)")
    p.add_argument("--square-mm", type=float, default=25.0, help="measured square size (default 25)")
    p.add_argument("--every-s", type=float, default=0.5, help="video/camera: try a frame every this many s")
    p.add_argument("--min-views", type=int, default=10, help="fewest usable views (default 10)")
    p.add_argument("--max-views", type=int, default=40, help="most views used, spread evenly (default 40)")
    p.add_argument("--max-rms", type=float, default=1.0, help="largest accepted reprojection error, px (default 1)")
    p.add_argument("--out", default="calibration.json")
    a = p.parse_args(argv)
    try:
        run(a)
    except SetupError as e:
        print("STOPPED:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
