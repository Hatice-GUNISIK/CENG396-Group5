"""Process several videos in one go: data, plots and (by default) the annotated video for each.

  python batch.py                       every *_Module3.MOV in videos/ (else in ~/Downloads)
  python batch.py path/to/X.MOV ...     only the videos you name

Each video goes to <out>/<video name>_<date-time>/ so nothing is overwritten. A video that fails
does not stop the others. Works the same on macOS and Windows; nothing is opened at the end, the
output paths are printed instead.
"""
import argparse
import contextlib
import datetime
import io
import sys
from pathlib import Path

import plot
import track

HERE = Path(__file__).resolve().parent
PATTERN = "*_Module3.MOV"


def find_videos(given, videos_dir, fallback_dir):
    """Videos named on the command line, else the pattern in videos_dir, else in fallback_dir."""
    if given:
        return [Path(v) for v in given]
    for folder in (Path(videos_dir), Path(fallback_dir)):
        found = sorted(p for p in folder.glob(PATTERN) if p.is_file())
        if found:
            return found
    return []


def process(video, trial_id, args):
    """Track one video, then plot it. Returns the trial folder, or None if it failed."""
    argv = [str(video), "--ref-mm", str(args.ref_mm), "--zero-at", str(args.zero_at),
            "--no-window", "--out", args.out, "--trial-id", trial_id]
    if args.config:
        argv += ["--config", args.config]
    if args.calibration:
        argv += ["--calibration", args.calibration]
    if not args.no_video:
        argv.append("--save-video")
    try:
        if track.main(argv) != 0:
            return None
        trial = Path(args.out) / trial_id
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            plot.main([str(trial)])
        print(out.getvalue().splitlines()[0])
        return trial
    except Exception as e:  # one bad video must not stop the batch
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("videos", nargs="*", help="video files (default: videos/*_Module3.MOV)")
    p.add_argument("--ref-mm", type=float, default=299.0,
                   help="distance between reference marker centres (default 299)")
    p.add_argument("--zero-at", type=float, default=1.0, help="take zero from this video time, s (default 1)")
    p.add_argument("--out", default="trials", help="output folder (default trials)")
    p.add_argument("--stamp", default=None,
                   help='suffix for the trial folders (default: date-time; "" for none)')
    p.add_argument("--config", help="config file (default: config.json next to track.py)")
    p.add_argument("--calibration", help="lens calibration from calibrate.py, used for every video")
    p.add_argument("--no-video", action="store_true", help="skip the annotated video (faster)")
    args = p.parse_args(argv)

    videos = find_videos(args.videos, HERE / "videos", Path.home() / "Downloads")
    if not videos:
        print("No videos found. Give a path: python batch.py path/to/IMG_1234.MOV")
        return 1
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S") if args.stamp is None else args.stamp
    done, failed = [], 0
    for v in videos:
        if not v.is_file():
            print(f"Skipped (not found): {v}")
            failed += 1
            continue
        trial_id = f"{v.stem}_{stamp}" if stamp else v.stem
        print(f"\n=== {v}  ->  {Path(args.out) / trial_id}")
        trial = process(v, trial_id, args)
        if trial is None:
            print(f"FAILED: {v} (see the message above)")
            failed += 1
        else:
            done.append(trial)

    print(f"\nFinished: {len(done)} done, {failed} failed or skipped.")
    for d in done:
        print(f"  {d / 'summary.json'}")
        if not args.no_video:
            print(f"  {d / 'annotated.mp4'}")
        print(f"  {d / 'plot.png'}")
    return 0 if done and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
