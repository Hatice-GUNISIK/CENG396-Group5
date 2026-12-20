"""Strata Module 3: mock measurement records with a known answer (no camera, no video).

Every target moves as x = A sin(2 pi f t); its true acceleration is -A (2 pi f)^2 sin(2 pi f t).
The records have the same schema as track.py's (source "cv_mock") and are written to
<out>/<trial_id>/measurements.jsonl, ready for Module 4's replay.

With --publish HOST:PORT the records are also sent over TCP in real time (one every 1/fps s), as
track.py does, so Module 4's live mode can show them; the counters go to summary.json.

Example: python mock_records.py --duration 20 --freq 2 --lose FLOOR_3:5:6 --lose REF_RIGHT:12:12.5
Live:    python mock_records.py --duration 300 --publish 127.0.0.1:5003 --wait-for-client
"""
import argparse
import datetime
import json
import sys
import time
from pathlib import Path

import core
import track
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
    if args.wait_for_client and not args.publish:
        raise SetupError("--wait-for-client needs --publish HOST:PORT.")
    cfg = core.load_config(args.config)
    amp = {n: DEFAULT_AMP_MM.get(n, 10.0) for n in cfg["targets"]}
    for name, mm in args.amp:
        if name not in amp:
            raise SetupError(f"Unknown target {name!r} in --amp; use one of {list(amp)}.")
        amp[name] = mm
    trial_id = args.trial_id or datetime.datetime.now().strftime("mock_%Y%m%d_%H%M%S")
    # Records and the TCP server are made before the folder is, so bad settings or a busy port
    # leave nothing behind.
    records = list(core.make_mock_records(cfg, trial_id, args.duration, args.fps, amp, args.freq, args.lose))
    folder = Path(args.out) / trial_id
    if folder.exists():
        raise SetupError(f"{folder} already exists. Choose another --trial-id.")
    server = track.start_publisher(args)
    try:
        folder.mkdir(parents=True)
    except BaseException:
        if server:
            server.close()
        raise
    path = folder / "measurements.jsonl"
    if server:
        stream(args, records, folder, server)
        return
    with open(path, "w", encoding="utf-8", newline="") as f:
        for r in records:
            f.write(json.dumps(r, allow_nan=False) + "\n")
    print(f"{len(records)} mock records ({args.duration:g} s at {args.fps:g} fps, {args.freq:g} Hz) -> {path}")


def stream(args, records, folder, server):
    """Send each record when its t_ms is due (counted from the first), writing it to the local log
    first. Ctrl+C stops early; what was sent so far stays in the log and summary.json says why."""
    reason, written = "end", 0
    print(f"Streaming {len(records)} mock records ({args.duration:g} s at {args.fps:g} fps, "
          f"{args.freq:g} Hz). Ctrl+C to stop.")
    try:
        with open(folder / "measurements.jsonl", "w", encoding="utf-8", newline="") as f:
            start = time.monotonic()
            for r in records:
                wait = start + r["t_ms"] / 1000 - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                line = json.dumps(r, allow_nan=False)
                f.write(line + "\n")
                f.flush()
                server.publish_line(line)
                written += 1
    except KeyboardInterrupt:
        reason = "user_stop"
    finally:
        sent = server.close()
        summary = {"stop_reason": reason, "records": written, "publish": sent}
        (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"{written} mock records -> {folder / 'measurements.jsonl'} ({reason})")
    track.print_publish_stats(sent)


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
    p.add_argument("--publish", type=track.endpoint_arg, metavar="HOST:PORT",
                   help="also send the records over TCP in real time, e.g. 127.0.0.1:5003")
    p.add_argument("--wait-for-client", action="store_true",
                   help="with --publish: start the stream only once a client (Module 4) has connected")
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
