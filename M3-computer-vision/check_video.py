"""Strata Module 3: check a recording, or a camera, before measuring with it.

    python check_video.py VIDEO
    python check_video.py --camera N [--seconds 20] [--width 1920 --height 1080 --fps 60]

It looks at every frame as track.py would and tells whether the capture is good enough to measure
acceleration ("suitable" or "not suitable", and why): the real frame rate and how even the frame times
are, for each marker how often it is found and usable and how sharp it is, for each target how often its
acceleration could be calculated, and the five worst moments. Nothing is measured; no zero or scale is
needed. Move the model during a camera check as it will move in the trial.

Exit code: 0 suitable, 2 not suitable, 1 could not check. With --json FILE the full report is also saved.
See quality.py for the limits and README.md > Capture guide for how to record.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import cv2

import core
import quality
import sources
from core import SetupError


def check_source(source, cfg, seconds=None, progress=None):
    """Run the check over a source (sources.VideoFileSource or CameraSource); returns the report."""
    detector = core.make_detector(cfg)
    check = quality.CaptureCheck(cfg, source.nominal_fps)
    timer = core.FrameTimer(source.nominal_fps) if source.live else None
    number, start, dropped = None, time.monotonic(), 0
    try:
        for frame in source:
            if timer:
                number = frame.video_frame
                timer.add(number, frame.t_ms)
                dropped = source.dropped   # up to this frame (frames dropped after the check ends do not count)
            else:
                number = core.file_frame_number(frame.t_ms, source.nominal_fps, number)
            gray = cv2.cvtColor(frame.image, cv2.COLOR_BGR2GRAY)
            check.add(number, frame.t_ms, gray, core.detect(gray, detector, cfg))
            if progress and len(check.numbers) % 150 == 0:
                progress(len(check.numbers))
            if seconds is not None and time.monotonic() - start >= seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        source.close()
    live = {**timer.stats(), "frames_dropped": dropped} if timer else None
    report = check.report(live)
    report["source"] = {"name": source.name, **({"camera": source.info()} if source.live else {})}
    return report


def print_report(r):
    print("SUITABLE for measuring." if r["suitable"] else "NOT SUITABLE for measuring.")
    for p in r["problems"]:
        print("  PROBLEM:", p)
    for n in r["notes"]:
        print("  NOTE:", n)
    if "timing" not in r:
        return
    t = r["timing"]
    line = f"Frames: {r['frames']} in {r['duration_s']:.1f} s, {t['fps']:.2f} fps"
    if t["basis"] == "video_timestamps":
        line += (f"; frame step {t['step_ms']['min']:.2f}-{t['step_ms']['max']:.2f} ms, "
                 f"{t['irregular_steps']} irregular, {t['frames_missing']} missing")
    else:
        late = t["stamp_lateness_ms"] or {}
        line += (f"; {t['frames_missing']} missing from the camera, {t['frames_dropped']} dropped here"
                 + (f"; host stamps late by {late['p50']:.1f} ms (median), {late['p95']:.1f} ms (95th percentile)"
                    if late else ""))
    print(line)
    print("Markers (found / usable / soft frames / median sharpness / median side):")
    for name, m in r["markers"].items():
        soft = "-" if m["soft"] is None else f"{m['soft']:.0%}"
        sharp = "-" if m["sharpness_p50"] is None else f"{m['sharpness_p50']:.0f}"
        side = "-" if m["side_px_p50"] is None else f"{m['side_px_p50']:.0f} px"
        print(f"  {name:10s} {m['found']:6.1%} {m['usable']:6.1%} {soft:>5s} {sharp:>7s} {side:>8s}")
    print(f"Targets (position / acceleration possible, at least {r['limits']['min_acceleration_usable']:.0%} needed):")
    for name, s in r["targets"].items():
        why = ", ".join(f"{c} {k}" for c, k in s["lost_frames"].items()) or "none lost"
        print(f"  {name:10s} {s['position_usable']:6.1%} {s['acceleration_usable']:6.1%}   lost frames: {why}")
    if r["worst_moments"]:
        print("Worst moments:")
        for w in r["worst_moments"]:
            who = ", ".join(f"{n} {c}" for n, c in w["markers"].items())
            print(f"  {w['start_s']:7.2f}-{w['end_s']:.2f} s (frames {w['frames'][0]}-{w['frames'][1]}): "
                  f"{w['lost_target_frames']} target frames lost; {who}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", nargs="?", help="recorded video (or give --camera instead)")
    p.add_argument("--camera", type=int, metavar="N", help="check live camera N (see track.py --list-cameras)")
    p.add_argument("--seconds", type=float, default=20.0, help="camera: how long to check (default 20)")
    p.add_argument("--backend", choices=sorted(sources.BACKENDS),
                   help=f"camera backend (default on this system: {sources.default_backend()})")
    p.add_argument("--width", type=int, help="camera: ask for this image width")
    p.add_argument("--height", type=int, help="camera: ask for this image height")
    p.add_argument("--fps", type=float, help="camera: ask for this frame rate")
    p.add_argument("--assume-fps", type=float, help="video: ignore its timestamps, use this constant rate")
    p.add_argument("--config", default=str(Path(__file__).with_name("config.json")))
    p.add_argument("--json", metavar="FILE", help="also save the full report as JSON")
    args = p.parse_args(argv)
    try:
        if (args.video is None) == (args.camera is None):
            raise SetupError("Give a video file or --camera N.")
        if args.camera is None and any(v is not None for v in (args.width, args.height, args.fps, args.backend)):
            raise SetupError("--width, --height, --fps and --backend are for --camera.")
        if args.camera is not None and args.assume_fps is not None:
            raise SetupError("--assume-fps is for a video file.")
        if not (math.isfinite(args.seconds) and args.seconds > 0):
            raise SetupError("--seconds must be positive.")
        cfg = core.load_config(args.config)
        if args.camera is not None:
            source = sources.CameraSource(args.camera, args.backend, args.width, args.height, args.fps)
            for w in source.warnings:
                print("WARNING:", w)
            print(f"Checking camera {args.camera} for {args.seconds:g} s "
                  f"({source.actual['width']}x{source.actual['height']}); move the model as in the trial. "
                  "Ctrl+C stops early.")
            report = check_source(source, cfg, args.seconds)
        else:
            source = sources.VideoFileSource(args.video, args.assume_fps)
            print(f"Checking {args.video} ...")
            report = check_source(source, cfg)
    except SetupError as e:
        print("STOPPED:", e, file=sys.stderr)
        return 1
    print_report(report)
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Report saved to {args.json}")
    return 0 if report["suitable"] else 2


if __name__ == "__main__":
    sys.exit(main())
