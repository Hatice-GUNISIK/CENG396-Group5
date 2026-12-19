"""Strata Module 3: mock measurement records with a known answer (no camera, no video).

Every target moves as x = A sin(2 pi f t); its true acceleration is -A (2 pi f)^2 sin(2 pi f t).
The records have the same schema as track.py's (source "cv_mock") and are written to
<out>/<trial_id>/measurements.jsonl, ready for Module 4's replay.

Example: python mock_records.py --duration 20 --freq 2 --lose FLOOR_3:5:6 --lose REF_RIGHT:12:12.5
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

import core
from core import SetupError

DEFAULT_AMP_MM = {"BASE": 9.0, "FLOOR_1": 12.0, "FLOOR_2": 15.0, "FLOOR_3": 18.0}


def parse_amp(text):
    name, _, mm = text.partition("=")
    try:
        return name, float(mm)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected NAME=MM, got {text!r}")


def parse_loss(text):
    parts = text.split(":")
    try:
        if len(parts) != 3:
            raise ValueError
        return parts[0], float(parts[1]), float(parts[2])
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected NAME:START_S:END_S, got {text!r}")


def run(args):
    cfg = core.load_config(args.config)
    amp = {n: DEFAULT_AMP_MM.get(n, 10.0) for n in cfg["targets"]}
    for name, mm in args.amp:
        if name not in amp:
            raise SetupError(f"Unknown target {name!r} in --amp; use one of {list(amp)}.")
        amp[name] = mm
    trial_id = args.trial_id or datetime.datetime.now().strftime("mock_%Y%m%d_%H%M%S")
    # All records are made before the folder is, so bad settings leave nothing behind.
    records = list(core.make_mock_records(cfg, trial_id, args.duration, args.fps, amp, args.freq, args.lose))
    folder = Path(args.out) / trial_id
    try:
        folder.mkdir(parents=True)
    except FileExistsError:
        raise SetupError(f"{folder} already exists. Choose another --trial-id.")
    path = folder / "measurements.jsonl"
    with open(path, "w", encoding="utf-8", newline="") as f:
        for r in records:
            f.write(json.dumps(r, allow_nan=False) + "\n")
    print(f"{len(records)} mock records ({args.duration:g} s at {args.fps:g} fps, {args.freq:g} Hz) -> {path}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default=str(Path(__file__).with_name("config.json")))
    p.add_argument("--duration", type=float, default=20.0, help="seconds (default 20)")
    p.add_argument("--fps", type=float, default=30.0, help="records per second (default 30)")
    p.add_argument("--freq", type=float, default=2.0, help="motion frequency in Hz (default 2)")
    p.add_argument("--amp", type=parse_amp, action="append", default=[], metavar="NAME=MM",
                   help="amplitude of one target (defaults: " +
                        ", ".join(f"{n} {a:g}" for n, a in DEFAULT_AMP_MM.items()) + " mm)")
    p.add_argument("--lose", type=parse_loss, action="append", default=[], metavar="NAME:START_S:END_S",
                   help="marker unusable in this time window; a reference makes every target null")
    p.add_argument("--out", default="trials")
    p.add_argument("--trial-id")
    try:
        args = p.parse_args(argv)
        run(args)
    except SetupError as e:
        print("STOPPED:", e, file=sys.stderr)
        return 1
    except SystemExit as e:          # argparse: bad option, already explained on stderr
        return e.code if isinstance(e.code, int) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
