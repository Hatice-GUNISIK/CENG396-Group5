#!/usr/bin/env python3
"""STRATA Module 2: logger and replay.

  python tools/strata_log.py log --input mock_log.csv --out captured.csv
  python tools/strata_log.py log --serial COM5 --out captured.csv --max 2000
  python tools/strata_log.py replay captured.csv [--speed 1] [--verbose] [--plot]
"""
import argparse
import math
import statistics
import sys
import time
from collections import defaultdict

FLAG_NAMES = {1: "SATURATED", 2: "GAP", 4: "BACKWARDS", 8: "SILENT"}


def flag_str(f):
    names = [n for bit, n in FLAG_NAMES.items() if f & bit]
    return "|".join(names) if names else "OK"


def file_source(path):
    with open(path) as fh:
        for line in fh:
            yield line.strip()


def serial_source(port, baud):
    import serial  # pip install pyserial
    with serial.Serial(port, baud, timeout=1) as ser:
        while True:
            line = ser.readline().decode(errors="replace").strip()
            if line:
                yield line


def parse(lines):
    """Yield one dict per data row; skip header and malformed lines."""
    for line in lines:
        if not line or line.startswith("seq"):
            continue
        p = line.split(",")
        if len(p) != 7:
            print(f"skipping malformed line: {line!r}", file=sys.stderr)
            continue
        try:
            yield dict(seq=int(p[0]), sensor=int(p[1]), ts=int(p[2]),
                       ax=float(p[3]), ay=float(p[4]), az=float(p[5]),
                       flags=int(p[6]))
        except ValueError:
            print(f"skipping unparsable line: {line!r}", file=sys.stderr)


def cmd_log(args):
    if args.serial:
        src = serial_source(args.serial, args.baud)
    else:
        src = file_source(args.input)
    n = 0
    with open(args.out, "w") as out:
        for line in src:
            out.write(line + "\n")
            out.flush()
            n += 1
            if args.max and n >= args.max:
                break
    print(f"logged {n} lines to {args.out}")


def cmd_replay(args):
    rows = list(parse(file_source(args.file)))
    if not rows:
        print("no data rows found")
        return

    stats = defaultdict(lambda: {"n": 0, "flags": defaultdict(int),
                                 "ax": [], "ay": [], "az": []})
    last_ts = None
    for r in rows:
        if args.speed > 0 and last_ts is not None:
            dt = (r["ts"] - last_ts) & 0xFFFFFFFF
            if 0 < dt < 0x80000000:
                time.sleep(dt / 1e6 / args.speed)
        last_ts = r["ts"]

        s = stats[r["sensor"]]
        s["n"] += 1
        for bit, name in FLAG_NAMES.items():
            if r["flags"] & bit:
                s["flags"][name] += 1
        if r["flags"] == 0:
            for k in ("ax", "ay", "az"):
                s[k].append(r[k])

        if args.verbose or r["flags"]:
            print(f"t={r['ts'] / 1e6:9.4f}s  sensor {r['sensor']}  "
                  f"ax={r['ax']:+.3f} ay={r['ay']:+.3f} az={r['az']:+.3f}  "
                  f"{flag_str(r['flags'])}")

    print("\n--- summary ---")
    for sid in sorted(stats):
        s = stats[sid]
        print(f"sensor {sid}: {s['n']} rows, flags: {dict(s['flags']) or 'none'}")
        for k in ("ax", "ay", "az"):
            v = s[k]
            if len(v) > 1:
                print(f"  {k}: mean {statistics.fmean(v):+.4f} g, "
                      f"std {statistics.pstdev(v):.4f} g (valid rows only)")

    if args.plot:
        plot(rows)


def plot(rows):
    import matplotlib.pyplot as plt  # pip install matplotlib
    t0 = rows[0]["ts"]
    sensors = sorted({r["sensor"] for r in rows})
    fig, axes = plt.subplots(len(sensors), 1, sharex=True, squeeze=False)
    for ax, sid in zip(axes[:, 0], sensors):
        sr = [r for r in rows if r["sensor"] == sid]
        t = [((r["ts"] - t0) & 0xFFFFFFFF) / 1e6 for r in sr]
        for k in ("ax", "ay", "az"):
            ax.plot(t, [r[k] for r in sr], label=k)
        bad = [(tt, r["ax"]) for tt, r in zip(t, sr)
               if r["flags"] and not math.isnan(r["ax"])]
        if bad:
            ax.scatter(*zip(*bad), color="red", marker="x", zorder=3, label="flagged")
        for tt, r in zip(t, sr):
            if r["flags"] & 8:
                ax.axvline(tt, color="gray", linestyle="--")
        ax.set_ylabel(f"sensor {sid} (g)")
        ax.legend(loc="upper right")
    axes[-1, 0].set_xlabel("time (s)")
    plt.show()


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    lg = sub.add_parser("log", help="capture lines into a file")
    lg.add_argument("--input", help="CSV file to read from")
    lg.add_argument("--serial", help="serial port, e.g. COM5 or /dev/ttyUSB0")
    lg.add_argument("--baud", type=int, default=115200)
    lg.add_argument("--out", default="captured.csv")
    lg.add_argument("--max", type=int, default=0, help="stop after N lines")
    lg.set_defaults(func=cmd_log)

    rp = sub.add_parser("replay", help="replay and summarise a log")
    rp.add_argument("file")
    rp.add_argument("--speed", type=float, default=0,
                    help="1 = real time, 0 = as fast as possible")
    rp.add_argument("--verbose", action="store_true", help="print every row")
    rp.add_argument("--plot", action="store_true")
    rp.set_defaults(func=cmd_replay)

    args = ap.parse_args()
    if args.cmd == "log" and not (args.input or args.serial):
        ap.error("log needs --input or --serial")
    args.func(args)


if __name__ == "__main__":
    main()