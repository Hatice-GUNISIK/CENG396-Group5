"""Strata Module 3: where the frames come from (F05, F06, F18).

Every source yields Frame objects, so the measurement does not know where its images come from:

  VideoFileSource   a recorded video; times from the file, from --assume-fps, or from the
                    raw_timestamps.csv of an earlier live trial
  CameraSource      a live camera (--camera N)
  LiveReplaySource  a recorded video played back in real time and stamped like a camera
                    (--simulate-live VIDEO), to try the live path without a camera

Live sources stamp each frame on the host clock as it is captured: t_ms is milliseconds since the
first frame (time.perf_counter, monotonic, rounded to 0.001 ms) and capture_unix_ms is the wall-clock
time of the same instant (the wall clock is read once, at the first frame, so later stamps do not
jump if the system clock is adjusted). A camera's own timestamp for the frame, if its backend gives
one (CAP_PROP_POS_MSEC), is kept as device_t_ms; it is recorded, not yet used. The measurement turns
the host stamps into steady frame times (core.FrameTimer). A separate thread captures. Frames wait
for the measurement in a short queue; when the measurement falls behind, the oldest waiting frame is dropped and
counted, as a real camera would lose it. With a RawRecorder every captured frame is also kept
(raw.avi + raw_timestamps.csv), so a live trial can be measured again later:
    python track.py trials/<id>/raw.avi --timestamps trials/<id>/raw_timestamps.csv ...
"""
import collections
import csv
import math
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2

from core import SetupError, spread

FRAME_QUEUE = 15      # live frames waiting for the measurement (0.5 s at 30 fps)
RAW_QUEUE = 30        # frames waiting to be written to raw.avi (1 s at 30 fps)
RAW_QUALITY = 95      # MJPEG quality of raw.avi: marker centres move by about 0.005 px (median)
CAMERA_READ_FAILURES = 30    # failed reads in a row that mean the camera has stopped
RAW_COLUMNS = ["raw_frame", "video_frame", "source_t_ms", "capture_unix_ms"]   # needed to read one back
RAW_EXTRA = ["device_t_ms"]          # written too; a file without it (older trials) still reads

BACKENDS = {"any": cv2.CAP_ANY, "avfoundation": cv2.CAP_AVFOUNDATION, "dshow": cv2.CAP_DSHOW,
            "msmf": cv2.CAP_MSMF, "v4l2": cv2.CAP_V4L2}


@dataclass
class Frame:
    video_frame: int          # frame number in the file, or in the camera stream
    t_ms: float               # source time (see the module docstring)
    image: object             # BGR image
    capture_unix_ms: float = None   # wall-clock capture time; None for a plain video file
    device_t_ms: float = None       # the camera's own timestamp, if its backend gives one


def default_backend(platform=None):
    """macOS: AVFoundation (also Continuity Camera). Windows: DirectShow. Elsewhere: OpenCV's choice."""
    platform = platform or sys.platform
    return {"darwin": "avfoundation", "win32": "dshow"}.get(platform, "any")


def open_capture(index, api):
    return cv2.VideoCapture(index, api)


def _usable_fps(value):
    return float(value) if value and math.isfinite(value) and value > 0 else None


def _device_time(value):
    """A camera timestamp in ms, or None where the backend gives none (0, negative or not a number)."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return round(value, 3) if math.isfinite(value) and value > 0 else None


class _Source:
    live = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class VideoFileSource(_Source):  # F05 + F06
    """A recorded video. Times come from the file, or a declared constant rate (--assume-fps), or
    a raw_timestamps.csv written by a live trial (--timestamps), which also gives each frame's
    video_frame back, so the live trial's records come out again."""

    def __init__(self, path, assume_fps=None, timestamps=None):
        if assume_fps is not None and timestamps is not None:
            raise SetupError("Use either --assume-fps or --timestamps, not both.")
        self.path, self.assume_fps = Path(path), assume_fps
        self.timestamps = Path(timestamps) if timestamps is not None else None
        self.rows = read_timestamps(self.timestamps) if timestamps is not None else None
        self.cap = cv2.VideoCapture(str(path))
        if not self.cap.isOpened():
            self.cap.release()
            raise SetupError(f"Cannot open video {path}")
        self.nominal_fps = assume_fps or _usable_fps(self.cap.get(cv2.CAP_PROP_FPS)) or 30.0
        self.timing_basis = ("host_clock" if self.rows is not None else
                             "declared_constant_fps" if assume_fps else "video_timestamps")
        self.end_reason, self.delivered = "end_of_video", 0

    @property
    def name(self):
        return str(self.path.resolve())

    def __iter__(self):
        last, i = -1.0, 0
        while True:
            ok, img = self.cap.read()
            if not ok:
                break
            if self.rows is not None:
                if i >= len(self.rows):
                    raise SetupError(f"{self.path} has more frames than {self.timestamps} has rows "
                                     f"({len(self.rows)}). Use the timestamps file of this video.")
                video_frame, t, unix = self.rows[i]
            else:
                video_frame, unix = i, None
                t = i * 1000.0 / self.assume_fps if self.assume_fps else self.cap.get(cv2.CAP_PROP_POS_MSEC)
            if not math.isfinite(t) or t <= last:
                raise SetupError(f"Video timestamps stop increasing at frame {i}. If the video has a "
                                 "constant frame rate, rerun with --assume-fps.")
            last = t
            self.delivered += 1
            yield Frame(video_frame, t, img, unix)
            i += 1
        if self.rows is not None and i != len(self.rows):
            raise SetupError(f"{self.path} has {i} frames but {self.timestamps} has {len(self.rows)} rows. "
                             "Use the timestamps file of this video.")

    def info(self):
        """Extra metadata; None for a plain video file (its metadata stays as it was)."""
        if self.rows is None:
            return None
        first = self.rows[0] if self.rows else None
        origin = first[2] - first[1] if first and first[2] is not None else None
        return {"kind": "file", "video": self.name, "timestamps": str(self.timestamps.resolve()),
                "origin_unix_ms": origin}

    def close(self):
        self.cap.release()


def read_timestamps(path):
    """raw_timestamps.csv -> [(video_frame, source_t_ms, capture_unix_ms or None)], one per raw frame."""
    try:
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None or not set(RAW_COLUMNS) <= set(reader.fieldnames):
                raise SetupError(f"{path} needs the columns {RAW_COLUMNS}.")
            rows = []
            for k, r in enumerate(reader):
                if int(r["raw_frame"]) != k:
                    raise SetupError(f"{path}: raw_frame {r['raw_frame']} on row {k + 1}; rows must be in order.")
                unix = float(r["capture_unix_ms"]) if r["capture_unix_ms"] else None
                rows.append((int(r["video_frame"]), float(r["source_t_ms"]), unix))
    except OSError as e:
        raise SetupError(f"Cannot read {path}: {e}")
    except (ValueError, TypeError) as e:
        raise SetupError(f"{path} has a value that is not a number: {e}")
    return rows


class _HostClock:
    """Times on the host, counted from the first frame."""

    def __init__(self):
        self.origin_ns = self.origin_unix_ms = None

    def stamp(self):
        now = time.perf_counter_ns()
        if self.origin_ns is None:
            self.origin_ns, self.origin_unix_ms = now, round(time.time_ns() / 1e6, 3)
        t = round((now - self.origin_ns) / 1e6, 3)
        return t, round(self.origin_unix_ms + t, 3)

    def now_ms(self):
        """Now, on the same scale as the stamps (None before the first frame)."""
        return None if self.origin_ns is None else (time.perf_counter_ns() - self.origin_ns) / 1e6


class _LiveSource(_Source):
    """A capture thread fills a short queue; iterating takes frames from it (see module docstring)."""

    live, timing_basis = True, "host_clock"

    def __init__(self, raw=None, queue_size=None):
        self.raw, self.size = raw, queue_size or FRAME_QUEUE
        self.clock = _HostClock()
        self.queue, self.cond = collections.deque(), threading.Condition()
        self.captured = self.dropped = self.delivered = 0
        self.first_t = self.last_t = None
        self.done, self.error, self.thread = False, None, None
        self.stop_flag = threading.Event()
        self.device_times = 0
        self.device_steps, self.device_back, self.last_device = [], 0, None

    def _capture(self):
        """Yield (video_frame, image, device_t_ms or None) as frames arrive. Runs in the capture thread."""
        raise NotImplementedError

    def _note_device_time(self, d):
        if d is None:
            return
        self.device_times += 1
        if self.last_device is not None:
            self.device_steps.append(d - self.last_device)
            self.device_back += d <= self.last_device
        self.last_device = d

    def _run(self):
        try:
            for video_frame, image, device in self._capture():
                if self.stop_flag.is_set():
                    break
                t, unix = self.clock.stamp()
                self._note_device_time(device)
                frame = Frame(video_frame, t, image, unix, device)
                if self.raw:
                    self.raw.offer(frame)
                with self.cond:
                    if len(self.queue) >= self.size:
                        self.queue.popleft()
                        self.dropped += 1
                    self.queue.append(frame)
                    self.captured += 1
                    self.first_t = t if self.first_t is None else self.first_t
                    self.last_t = t
                    self.cond.notify_all()
        except Exception as e:       # reported to the measurement by __iter__
            self.error = e
        finally:
            with self.cond:
                self.done = True
                self.cond.notify_all()

    def start(self):
        """Start capturing (iterating starts it too)."""
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, name="m3-capture", daemon=True)
            self.thread.start()
        return self

    def __iter__(self):
        self.start()
        while True:
            with self.cond:
                while not self.queue and not self.done:
                    self.cond.wait(0.25)
                if not self.queue:
                    break
                frame = self.queue.popleft()
                self.delivered += 1
            yield frame
        if self.error is not None:
            if isinstance(self.error, SetupError):
                raise self.error
            raise SetupError(f"Capture failed: {self.error!r}")

    def stats(self):
        with self.cond:
            span = (self.last_t - self.first_t) / 1000 if self.captured > 1 else None
            out = {"kind": self.kind, "frames_captured": self.captured, "frames_measured": self.delivered,
                   "frames_dropped": self.dropped,
                   "capture_fps": round((self.captured - 1) / span, 3) if span else None}
            out["device_clock"] = None if not self.device_times else {
                "frames_with_time": self.device_times, "steps_not_increasing": self.device_back,
                "step_ms": spread(self.device_steps)}
        if self.raw:
            out["raw"] = self.raw.stats()
        return out

    def info(self):
        out = {"kind": self.kind, "timing_basis": self.timing_basis,
               "clock": "t_ms: host monotonic clock (time.perf_counter), ms since the first frame",
               "origin_unix_ms": self.clock.origin_unix_ms, "queue_size": self.size}
        if self.raw:
            out["raw"] = self.raw.info()
        return out

    def close(self):
        self.stop_flag.set()
        if self.thread is not None:
            self.thread.join(5)
        self._release()
        if self.raw:
            self.raw.close()

    def _release(self):
        pass


def camera_help(index, backend):
    if sys.platform == "darwin":
        fix = ("macOS may be blocking it: System Settings > Privacy & Security > Camera, allow Terminal "
               "(or VS Code) and restart that app. For an iPhone (Continuity Camera), keep it close, "
               "locked and on the same Apple ID.")
    elif sys.platform == "win32":
        fix = ("Windows may be blocking it: Settings > Privacy & security > Camera, turn on 'Let desktop "
               "apps access your camera'. Close other apps using the camera, or try --backend msmf.")
    else:
        fix = "Check that the camera is connected and not used by another program."
    return (f"Cannot get frames from camera {index} (backend {backend}). {fix} "
            "List the cameras with: python track.py --list-cameras")


class CameraSource(_LiveSource):  # F05 live
    """A live camera. Asks for the given size and frame rate, and reports what it really got."""

    kind = "camera"

    def __init__(self, index, backend=None, width=None, height=None, fps=None, raw=None, queue_size=None):
        super().__init__(raw, queue_size)
        self.index, self.backend = int(index), backend or default_backend()
        if self.backend not in BACKENDS:
            raise SetupError(f"Unknown camera backend {self.backend!r}; use one of {sorted(BACKENDS)}.")
        self.requested = {"width": width, "height": height, "fps": fps}
        cap = open_capture(self.index, BACKENDS[self.backend])
        if not cap.isOpened():
            cap.release()
            raise SetupError(camera_help(self.index, self.backend))
        for prop, value in ((cv2.CAP_PROP_FRAME_WIDTH, width), (cv2.CAP_PROP_FRAME_HEIGHT, height),
                            (cv2.CAP_PROP_FPS, fps)):
            if value:
                cap.set(prop, value)
        ok, img = cap.read()            # the camera must give a frame; its size is the real one
        if not ok or img is None:
            cap.release()
            raise SetupError(camera_help(self.index, self.backend))
        self.cap = cap
        reported = _usable_fps(cap.get(cv2.CAP_PROP_FPS))
        self.actual = {"width": int(img.shape[1]), "height": int(img.shape[0]), "fps": reported}
        self.nominal_fps = reported or fps or 30.0
        self.end_reason = "user_stop"
        self.warnings = [f"Camera gives {self.actual[k]} {k}, not the {v} asked for."
                         for k, v in self.requested.items() if v and self.actual[k] is not None
                         and abs(self.actual[k] - v) > 0.01 * v]

    @property
    def name(self):
        return f"camera {self.index}"

    def _capture(self):
        n = fails = 0
        while not self.stop_flag.is_set():
            ok, img = self.cap.read()
            if not ok or img is None:
                fails += 1
                if fails >= CAMERA_READ_FAILURES:
                    self.end_reason = "camera_stopped"
                    return
                time.sleep(0.01)
                continue
            fails = 0
            yield n, img, _device_time(self.cap.get(cv2.CAP_PROP_POS_MSEC))
            n += 1

    def info(self):
        return {**super().info(), "index": self.index, "backend": self.backend,
                "requested": self.requested, "actual": self.actual}

    def _release(self):
        self.cap.release()


class LiveReplaySource(_LiveSource):
    """A recorded video played back at its own pace and stamped on the host clock like a camera."""

    kind = "simulated_live"

    def __init__(self, path, raw=None, queue_size=None):
        super().__init__(raw, queue_size)
        self.file = VideoFileSource(path)
        self.nominal_fps, self.end_reason = self.file.nominal_fps, "end_of_video"

    @property
    def name(self):
        return self.file.name

    def _capture(self):
        start = t0 = None
        for f in self.file:
            if self.stop_flag.is_set():
                return
            if start is None:
                start, t0 = time.perf_counter(), f.t_ms
            wait = start + (f.t_ms - t0) / 1000 - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            yield f.video_frame, f.image, None

    def info(self):
        return {**super().info(), "video": self.name, "video_fps": self.nominal_fps}

    def _release(self):
        self.file.close()


def list_cameras(backend=None, max_index=8):
    """Cameras that open and give a frame: [{index, width, height, fps}]."""
    backend = backend or default_backend()
    if backend not in BACKENDS:
        raise SetupError(f"Unknown camera backend {backend!r}; use one of {sorted(BACKENDS)}.")
    found = []
    for i in range(max_index + 1):
        cap = open_capture(i, BACKENDS[backend])
        try:
            if not cap.isOpened():
                continue
            ok, img = cap.read()
            if ok and img is not None:
                found.append({"index": i, "width": int(img.shape[1]), "height": int(img.shape[0]),
                              "fps": _usable_fps(cap.get(cv2.CAP_PROP_FPS))})
        finally:
            cap.release()
    return found


def open_raw_writer(path, fps, size):
    """MJPEG writer for raw.avi: OpenCV's own encoder at RAW_QUALITY, else FFmpeg's MJPEG.

    OpenCV's own encoder needs no FFmpeg (it is there on every system) but on Windows cannot open a
    path with non-ASCII characters, so the path relative to the working folder is tried too.
    """
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    paths = [str(path)]
    try:
        paths.append(os.path.relpath(path))
    except ValueError:            # another drive on Windows
        pass
    attempts = [("opencv_mjpeg", p, cv2.CAP_OPENCV_MJPEG, [cv2.VIDEOWRITER_PROP_QUALITY, RAW_QUALITY])
                for p in paths] + [("ffmpeg_mjpeg", str(path), cv2.CAP_FFMPEG, [])]
    for name, p, api, params in attempts:
        writer = cv2.VideoWriter(p, api, fourcc, fps, size, params)
        if writer.isOpened():
            return writer, name
        writer.release()
    raise SetupError(f"Cannot write {path}.")


class RawRecorder:  # F18
    """Keeps every captured frame: raw.avi (MJPEG) and raw_timestamps.csv (one row per frame of
    raw.avi). Writing happens in its own thread and never holds up capture: if it falls behind,
    frames are dropped from the recording (and get no row) and counted."""

    def __init__(self, folder, fps, queue_size=None):
        self.folder, self.fps, self.size = Path(folder), fps, queue_size or RAW_QUEUE
        self.video_path, self.csv_path = self.folder / "raw.avi", self.folder / "raw_timestamps.csv"
        self.writer = self.writer_name = self.error = None
        self.written = self.dropped = 0
        self.queue, self.cond, self.closed = collections.deque(), threading.Condition(), False
        self.csv_file = open(self.csv_path, "w", newline="", encoding="utf-8")
        self.csv = csv.writer(self.csv_file)
        self.csv.writerow(RAW_COLUMNS + RAW_EXTRA)
        self.thread = threading.Thread(target=self._run, name="m3-raw", daemon=True)
        self.thread.start()

    def offer(self, frame):
        with self.cond:
            if self.closed or self.error is not None:
                return
            if len(self.queue) >= self.size:
                self.dropped += 1
                return
            self.queue.append(frame)
            self.cond.notify_all()

    def _run(self):
        while True:
            with self.cond:
                while not self.queue and not self.closed:
                    self.cond.wait(0.25)
                if not self.queue:
                    return
                frame = self.queue[0]
            try:
                self._write(frame)
            except Exception as e:   # the measurement goes on without a raw recording
                with self.cond:
                    self.error = f"{e}"
                    self.dropped += len(self.queue)
                    self.queue.clear()
                    self.cond.notify_all()
                print(f"WARNING: raw recording stopped: {e}. Measuring continues.")
                return
            with self.cond:
                self.queue.popleft()
                self.cond.notify_all()

    def _write(self, frame):
        if self.writer is None:
            size = (frame.image.shape[1], frame.image.shape[0])
            self.writer, self.writer_name = open_raw_writer(self.video_path, self.fps, size)
        self.writer.write(frame.image)
        cell = lambda v: "" if v is None else f"{v:.3f}"
        self.csv.writerow([self.written, frame.video_frame, f"{frame.t_ms:.3f}",
                           cell(frame.capture_unix_ms), cell(frame.device_t_ms)])
        self.written += 1
        if self.written % 30 == 0:
            self.csv_file.flush()

    def close(self):
        """Write what is queued, then close both files."""
        if self.thread is None:
            return
        with self.cond:
            self.closed = True
            self.cond.notify_all()
        self.thread.join(30)
        self.thread = None
        if self.writer is not None:
            self.writer.release()
        self.csv_file.close()

    def stats(self):
        with self.cond:
            return {"video": self.video_path.name, "timestamps": self.csv_path.name, "writer": self.writer_name,
                    "frames_written": self.written, "frames_dropped": self.dropped, "error": self.error}

    def info(self):
        return {"video": self.video_path.name, "timestamps": self.csv_path.name, "codec": "MJPEG",
                "quality": RAW_QUALITY}
