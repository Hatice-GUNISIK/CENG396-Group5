"""Strata Module 3, demonstration version: marker acceleration (and displacement) from a recorded video.

Acceleration is calculated from the tracked displacement, so each record is written about
accel_half_window_s (0.11 s) after its frame.

With --publish HOST:PORT every record is also sent to Module 4 over TCP (NDJSON, see publish.py).

Keys in the window:  SPACE pause   Z take zero (model must be still)   Q quit
"""
import argparse
import collections
import csv
import datetime
import json
import math
import platform
import sys
from pathlib import Path

import cv2
import numpy as np

import core
import publish
from core import SetupError

GREEN, RED, WHITE, AMBER = (80, 220, 80), (60, 60, 255), (255, 255, 255), (0, 190, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def frames(path, assume_fps):  # F05 + F06
    """Yield (index, time_ms, image). Times come from the file unless a fixed rate is declared."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise SetupError(f"Cannot open video {path}")
    last, i = -1.0, 0
    try:
        while True:
            ok, img = cap.read()
            if not ok:
                return
            t = i * 1000.0 / assume_fps if assume_fps else cap.get(cv2.CAP_PROP_POS_MSEC)
            if not math.isfinite(t) or t <= last:
                raise SetupError(f"Video timestamps stop increasing at frame {i}. If the video has a "
                                 "constant frame rate, rerun with --assume-fps.")
            last = t
            yield i, t, img
            i += 1
    finally:
        cap.release()


def pick_ruler(path, at_s, assume_fps, distance_mm):
    """Click both ends of a known ruler length on a paused frame."""
    img = next((im for _, t, im in frames(path, assume_fps) if t >= at_s * 1000), None)
    if img is None:
        raise SetupError("--ruler-at is after the end of the video.")
    shown, f = fit(img)
    pts, win = [], f"Click two ruler marks {distance_mm:g} mm apart, then ENTER (R = redo, Q = quit)"
    cv2.namedWindow(win)
    cv2.setMouseCallback(win, lambda e, x, y, *_:
                         pts.append((x, y)) if e == cv2.EVENT_LBUTTONDOWN and len(pts) < 2 else None)
    while True:
        view = shown.copy()
        for p in pts:
            cv2.drawMarker(view, p, RED, cv2.MARKER_CROSS, 20, 1)
        cv2.imshow(win, view)
        k = cv2.waitKey(20) & 0xFF
        if k == ord("r"):
            pts.clear()
        elif k == ord("q"):
            raise SetupError("Ruler selection cancelled.")
        elif k in (10, 13) and len(pts) == 2:
            cv2.destroyWindow(win)
            real = [(x / f, y / f) for x, y in pts]
            return core.scale_from_points(*real, distance_mm), real


def fit(img, max_w=1280, max_h=760):
    f = min(1.0, max_w / img.shape[1], max_h / img.shape[0])
    return (cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else img.copy()), f


def draw(img, det, cfg, results, message, t_ms):
    view = img.copy()
    names = {i: n for n, i in {**cfg["references"], **cfg["targets"]}.items()}
    values = {m["id"]: m for m in results or []}
    k = max(0.6, img.shape[1] / 1600)

    def text(s, org, color, size=0.8):
        cv2.putText(view, s, org, FONT, size * k, (0, 0, 0), int(3 * k) + 1, cv2.LINE_AA)
        cv2.putText(view, s, org, FONT, size * k, color, max(1, int(2 * k)), cv2.LINE_AA)

    for i, d in det.items():
        if d["corners"] is None:
            continue
        color = GREEN if d["usable"] else AMBER
        cv2.polylines(view, [d["corners"].round().astype(np.int32)], True, color, max(2, int(2 * k)))
        label = f"ID {i} {names[i]}"
        m = values.get(i)
        if m and m.get("accel_valid"):
            label += f" a {m['ax_m_s2']:+.2f} m/s2"
        elif m and m["valid"]:
            label += f" x {m['x_mm']:+.1f} mm"
        x, y = d["corners"].min(axis=0)
        text(label, (int(x), int(y - 10 * k)), color, 0.65)
    y = int(40 * k)
    text(f"{message}   t = {t_ms / 1000:.2f} s", (int(15 * k), y), WHITE)
    rows = results or [{"name": n, "id": i, "valid": False,
                        "reason": "seen" if det[i]["usable"] else det[i]["reason"]}
                       for n, i in names_first(cfg)]
    for m in rows:
        y += int(34 * k)
        label = f"{m['name']} (ID {m['id']}): "
        if m["valid"]:
            if m.get("accel_valid"):
                acc, color = f"a {m['ax_m_s2']:+.3f} m/s2", GREEN
            elif m.get("accel_reason"):
                acc, color = f"a -- ({m['accel_reason']})", AMBER
            else:
                acc, color = "", GREEN
            text(f"{label}{acc}   x {m['x_mm']:+.2f} mm", (int(15 * k), y), color)
        else:
            text(label + m["reason"].upper(), (int(15 * k), y), GREEN if m["reason"] == "seen" else RED)
    return view


def names_first(cfg):
    return list({**cfg["references"], **cfg["targets"]}.items())


class TrialLog:  # F16, F17, F20
    def __init__(self, root, trial_id, cfg, meta, fps, publisher=None):
        self.publisher = publisher
        self.dir = Path(root) / trial_id
        try:
            self.dir.mkdir(parents=True)
        except FileExistsError:
            raise SetupError(f"{self.dir} already exists. Choose another --trial-id.")
        self.trial_id, self.cfg, self.t0, self.count = trial_id, cfg, None, 0
        self.stats = {n: {"valid": 0, "invalid": 0, "min_mm": None, "max_mm": None,
                          "invalid_reasons": {},
                          "accel": {"valid": 0, "invalid": 0, "min_m_s2": None, "max_m_s2": None,
                                    "peak_abs_m_s2": None, "rms_m_s2": None, "invalid_reasons": {}}}
                      for n in cfg["targets"]}
        self.sumsq = {n: 0.0 for n in cfg["targets"]}
        self.fps, self.t_ms, self.x_mm = fps, [], {n: [] for n in cfg["targets"]}
        self.write_json("metadata.json", meta)
        self.jsonl = open(self.dir / "measurements.jsonl", "w", encoding="utf-8")
        self.events = open(self.dir / "events.jsonl", "w", encoding="utf-8")
        self.csv_file = open(self.dir / "measurements.csv", "w", newline="", encoding="utf-8")
        self.csv = csv.writer(self.csv_file)
        head = ["frame_id", "video_frame", "t_ms", "source_t_ms", "status"]
        for n in cfg["targets"]:
            head += [f"{n}_ax_m_s2", f"{n}_accel_reason", f"{n}_vx_mm_s",
                     f"{n}_x_mm", f"{n}_valid", f"{n}_confidence", f"{n}_reason"]
        self.csv.writerow(head + ["events"])

    def write_json(self, name, data):
        (self.dir / name).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    def append(self, video_frame, source_t, timing, results, status, loss):
        if self.t0 is None:
            self.t0 = source_t
        t, frame_id = source_t - self.t0, self.count
        events = loss(frame_id, t)
        rec = core.build_record(self.cfg, trial_id=self.trial_id, frame_id=frame_id, video_frame=video_frame,
                                source_t_ms=source_t, t0_ms=self.t0, timing_basis=timing,
                                markers=results, events=events, status=status)
        results = rec["markers"]
        line = json.dumps(rec, allow_nan=False)
        self.jsonl.write(line + "\n")
        if self.publisher:                 # never waits: the local log above is always complete
            self.publisher.publish_line(line)
        row = [frame_id, video_frame, f"{t:.3f}", f"{source_t:.3f}", status]
        self.t_ms.append(t)
        for m in results:
            self.x_mm[m["name"]].append(m["x_mm"])
            # An invalid value is an EMPTY cell, so it can never be read as 0.
            cell = lambda v, f: "" if v is None else f % v
            row += [cell(m["ax_m_s2"], "%.5f"), m["accel_reason"], cell(m["vx_mm_s"], "%.3f"),
                    cell(m["x_mm"], "%.4f"), int(m["valid"]), f"{m['confidence']:.3f}", m["reason"]]
            s = self.stats[m["name"]]
            if m["valid"]:
                s["valid"] += 1
                s["min_mm"] = m["x_mm"] if s["min_mm"] is None else min(s["min_mm"], m["x_mm"])
                s["max_mm"] = m["x_mm"] if s["max_mm"] is None else max(s["max_mm"], m["x_mm"])
            else:
                s["invalid"] += 1
                s["invalid_reasons"][m["reason"]] = s["invalid_reasons"].get(m["reason"], 0) + 1
            a, sa = m["ax_m_s2"], s["accel"]
            if m["accel_valid"]:
                sa["valid"] += 1
                sa["min_m_s2"] = a if sa["min_m_s2"] is None else min(sa["min_m_s2"], a)
                sa["max_m_s2"] = a if sa["max_m_s2"] is None else max(sa["max_m_s2"], a)
                sa["peak_abs_m_s2"] = max(sa["peak_abs_m_s2"] or 0.0, abs(a))
                self.sumsq[m["name"]] += a * a
            else:
                sa["invalid"] += 1
                sa["invalid_reasons"][m["accel_reason"]] = sa["invalid_reasons"].get(m["accel_reason"], 0) + 1
        self.csv.writerow(row + [";".join(f"{e['type']}:{e['id']}" for e in events)])
        for e in events:
            self.events.write(json.dumps(e, allow_nan=False) + "\n")
        for f in (self.jsonl, self.events, self.csv_file):
            f.flush()
        self.count += 1

    def close(self, reason, publish_stats=None):
        for f in (self.jsonl, self.events, self.csv_file):
            f.close()
        warnings = []
        for n, s in self.stats.items():
            if s["accel"]["valid"]:
                s["accel"]["rms_m_s2"] = math.sqrt(self.sumsq[n] / s["accel"]["valid"])
            s["dominant_frequency"], w = core.motion_check(n, self.t_ms, self.x_mm[n], self.cfg, self.fps)
            if w:
                warnings.append(w)
        summary = {"stop_reason": reason, "frames_measured": self.count, "targets": self.stats,
                   "warnings": warnings}
        if publish_stats is not None:
            summary["publish"] = publish_stats
        self.write_json("summary.json", summary)
        return summary


def run(args):  # F21
    cfg = core.load_config(args.config)
    if args.ref_mm is not None:
        cfg["reference_distance_mm"] = args.ref_mm
    if args.no_window and args.zero_at is None:
        raise SetupError("--no-window needs --zero-at SECONDS.")
    if sum(v is not None for v in (args.ruler_mm, args.mm_per_px, args.ref_mm)) > 1:
        raise SetupError("Choose only one of --ref-mm, --ruler-mm, --mm-per-px.")
    if args.assume_fps is not None and args.assume_fps <= 0:
        raise SetupError("--assume-fps must be positive.")

    scale, scale_info = None, {"method": "reference_distance"}
    if args.mm_per_px is not None:
        if not (math.isfinite(args.mm_per_px) and args.mm_per_px > 0):
            raise SetupError("--mm-per-px must be positive.")
        scale, scale_info = args.mm_per_px, {"method": "given_mm_per_px"}
    elif args.ruler_mm is not None:
        if args.ruler_points:
            p = args.ruler_points
            pts = [(p[0], p[1]), (p[2], p[3])]
            scale = core.scale_from_points(*pts, args.ruler_mm)
        else:
            scale, pts = pick_ruler(args.video, args.ruler_at, args.assume_fps, args.ruler_mm)
        scale_info = {"method": "ruler", "distance_mm": args.ruler_mm, "points_px": pts}
    elif cfg["reference_distance_mm"] is None:
        raise SetupError("No scale: give --ref-mm (distance between reference marker centres), "
                         "--ruler-mm or --mm-per-px.")

    trial_id = args.trial_id or datetime.datetime.now().strftime("trial_%Y%m%d_%H%M%S")
    timing = "declared_constant_fps" if args.assume_fps else "video_timestamps"
    detector = core.make_detector(cfg)
    fps = args.assume_fps or nominal_fps(args.video)
    state, capture, zero, log, writer = "waiting", None, None, None, None
    losses, notice, reason, paused = core.LossTracker(cfg), "", "end_of_video", False
    accel, pending = core.AccelStream(cfg, cfg["targets"]), collections.deque()
    win = "Strata Module 3"
    server = start_publisher(args)

    def save_frame(view):
        nonlocal writer
        if not (args.save_video and log):
            return
        if writer is None:
            writer = cv2.VideoWriter(str(log.dir / "annotated.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), fps,
                                     (view.shape[1], view.shape[0]))
            if not writer.isOpened():
                print("WARNING: cannot save annotated video; measuring continues.")
        writer.write(view)

    def release(ready):
        """Frames whose acceleration is now known: write their record and annotated frame."""
        for _, acc in ready:
            p = pending.popleft()
            for m in p["results"]:
                m.update(acc[m["name"]])
            log.append(p["idx"], p["t"], timing, p["results"], p["status"],
                       lambda fid, ms, det=p["det"]: losses.update(det, fid, ms))
            if args.save_video:
                save_frame(draw(p["img"], p["det"], cfg, p["results"], p["message"], p["t"]))

    try:
        for idx, t, img in frames(args.video, args.assume_fps):
            det = core.detect(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), detector, cfg)
            results = None
            if state == "waiting" and args.zero_at is not None and t >= args.zero_at * 1000:
                state, capture = "zeroing", core.ZeroCapture(cfg)

            if state == "measuring":
                core.check_size(det, zero, cfg)
                results, status = core.displacements(det, zero, cfg)
                message = f"MEASURING ({status})"
                pending.append({"idx": idx, "t": t, "results": results, "status": status, "det": det,
                                "img": img if args.save_video else None, "message": message})
                release(accel.push(t, {m["name"]: m["x_mm"] for m in results}))
            elif state == "zeroing":
                message = f"ZEROING {len(capture.samples)}/{cfg['zero_samples']} - keep still"
                try:
                    if capture.add(det):
                        zero = capture.finish(scale)
                        warns = core.setup_warnings(zero, cfg) + core.accel_window_warnings(cfg, fps)
                        log = TrialLog(args.out, trial_id, cfg, {
                            "trial_id": trial_id, "video": str(Path(args.video).resolve()),
                            "image_size": [img.shape[1], img.shape[0]], "timing_basis": timing,
                            "scale": scale_info, "zero": zero, "warnings": warns, "config": cfg,
                            "acceleration": {
                                "method": "second derivative of a least-squares polynomial fitted to "
                                          "the displacement over +-accel_half_window_s around each frame",
                                "source": "camera displacement (not an accelerometer)",
                                "half_window_s": cfg["accel_half_window_s"],
                                "poly_order": cfg["accel_poly_order"],
                                "nominal_fps": fps,
                                **core.accel_response(cfg, fps, zero["noise_mm"])},
                            "lens_correction": "none", "validated": False,
                            "note": "Demonstration output. Accuracy has not been validated.",
                            "versions": {"python": platform.python_version(),
                                         "opencv": cv2.__version__, "numpy": np.__version__}}, fps,
                            server)
                        state = "measuring"
                        print(f"Zero taken. Scale {zero['mm_per_px']:.4f} mm/pixel.")
                        for w in warns:
                            print("WARNING:", w)
                except SetupError as e:
                    if args.zero_at is not None:
                        raise
                    state, notice = "waiting", " (last zero failed, see terminal)"
                    print(e)
            else:
                message = "Press Z while everything is still" + notice

            if args.save_video or not args.no_window:
                view = draw(img, det, cfg, results, message, t)
                if results is None:            # measured frames are saved later by release()
                    save_frame(view)
                if not args.no_window:
                    cv2.imshow(win, fit(view)[0])
                    while True:
                        key = cv2.waitKey(30 if paused else 1) & 0xFF
                        if key == ord(" "):
                            paused = not paused
                        elif key == ord("z") and state == "waiting":
                            state, capture, paused = "zeroing", core.ZeroCapture(cfg), False
                        elif key == ord("q"):
                            reason = "user_stop"
                        if not paused or reason == "user_stop":
                            break
                    if reason == "user_stop":
                        break
        if log is None:
            raise SetupError("The video ended (or you quit) before zero was taken. Nothing was measured.")
    except BaseException as e:
        reason = f"error: {e}" if not isinstance(e, KeyboardInterrupt) else "user_stop"
        raise
    finally:
        if log and not reason.startswith("error"):
            release(accel.finish())    # the last frames: their window runs past the end
        sent = server.close() if server else None
        summary = log.close(reason, sent) if log else None
        if writer:
            writer.release()
        if not args.no_window:
            cv2.destroyAllWindows()
    print(f"Saved to {log.dir}")
    print("Acceleration (from camera displacement):")
    for n, s in summary["targets"].items():
        a = s["accel"]
        span = ("no valid data" if a["valid"] == 0 else
                f"{a['min_m_s2']:+.3f} to {a['max_m_s2']:+.3f} m/s2, RMS {a['rms_m_s2']:.3f}")
        print(f"  {n}: {a['valid']} valid, {a['invalid']} invalid, {span}")
    print("Displacement:")
    for n, s in summary["targets"].items():
        span = "no valid data" if s["valid"] == 0 else f"{s['min_mm']:+.2f} to {s['max_mm']:+.2f} mm"
        d = s["dominant_frequency"]
        main = (f", main motion {d['hz']:.2f} Hz (acceleration filter keeps {d['accel_gain']:.0%})"
                if d["hz"] is not None else f", main motion: none ({d['reason']})")
        print(f"  {n}: {s['valid']} valid, {s['invalid']} invalid, {span}{main}")
    for w in summary["warnings"]:
        print("WARNING:", w)
    if sent:
        print_publish_stats(sent)


def start_publisher(args):
    """The TCP server, if --publish was given; with --wait-for-client, returns once a client is in."""
    if not args.publish:
        if args.wait_for_client:
            raise SetupError("--wait-for-client needs --publish HOST:PORT.")
        return None
    server = publish.RecordServer(*args.publish).start()
    print(f"Publishing records on {server.endpoint}")
    if args.wait_for_client:
        print("Waiting for a client to connect (Ctrl+C to stop) ...")
        try:
            server.wait_for_clients(1)
        except BaseException:
            server.close()
            raise
        print("Client connected.")
    return server


def print_publish_stats(s):
    print(f"TCP {s['endpoint']}: {s['published']} published, {s['sent']} sent (all clients), "
          f"{s['dropped']} dropped, {s['unsent_at_close']} unsent at close, {s['connections']} connection(s)")


def endpoint_arg(text):
    try:
        return publish.parse_endpoint(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def nominal_fps(path):
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    return fps if fps and math.isfinite(fps) and fps > 0 else 30.0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video")
    p.add_argument("--config", default=str(Path(__file__).with_name("config.json")))
    p.add_argument("--ref-mm", type=float, help="measured horizontal distance between reference marker centres")
    p.add_argument("--ruler-mm", type=float, help="known ruler length; you click both ends")
    p.add_argument("--ruler-at", type=float, default=0.0, help="video time (s) of the frame to click on")
    p.add_argument("--ruler-points", type=float, nargs=4, metavar=("X1", "Y1", "X2", "Y2"),
                   help="ruler ends in pixels instead of clicking")
    p.add_argument("--mm-per-px", type=float, help="use a scale you already know")
    p.add_argument("--zero-at", type=float, help="take zero automatically from this video time (s)")
    p.add_argument("--assume-fps", type=float, help="ignore video timestamps, use this constant rate")
    p.add_argument("--out", default="trials")
    p.add_argument("--trial-id")
    p.add_argument("--save-video", action="store_true", help="also save the annotated video")
    p.add_argument("--no-window", action="store_true")
    p.add_argument("--publish", type=endpoint_arg, metavar="HOST:PORT",
                   help="also send every record to Module 4 over TCP, e.g. 127.0.0.1:5003")
    p.add_argument("--wait-for-client", action="store_true",
                   help="with --publish: start measuring only once a client (Module 4) has connected")
    try:
        run(p.parse_args(argv))
    except SetupError as e:
        print("STOPPED:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
