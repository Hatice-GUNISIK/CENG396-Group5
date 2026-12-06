#!/usr/bin/env python3
"""STRATA Module 2: ruler test, does the sensor read acceleration correctly?

  python tools/m2_move_test.py /dev/ttyUSB0 --cm 20 --sensor 0

Hold the sensor still against the ruler. When the tool says it is ready, slide it quickly along
its X axis by --cm and stop. The tool records from the moment the acceleration leaves 0 until it
has been back at 0 for a short while, integrates it twice and compares the distance with --cm.
  --sensor 0 = BASE, 1 = FLOOR_3
The recorded segment and an acceleration / velocity / distance plot go to M2-sensing/tmp
(never overwriting a file).
"""
import argparse
import json
import math
import os
import sys
import time
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from m2_tools import tmp_path  # noqa: E402

SENSORS = {0: "BASE", 1: "FLOOR_3"}
TOLERANCE = 0.15         # PASS if the distance is within 15 %
REST_THR = 0.25          # m/s2: |a| below this counts as "at 0"
START_THR = 0.5          # m/s2: |a| above this starts the recording
READY_S = 0.5            # still this long before the tool is ready
END_QUIET_S = 0.3        # back at 0 this long = the movement is over
PRE_S = 0.2              # kept from before the trigger, so the start of the push is not lost
MAX_MOVE_S = 10.0        # give up if the movement never ends
BIAS_WINDOW_S = 0.5      # rest samples just before the start, averaged and removed


def samples(port, baud, sid):
    """Yields (t_s, a_m_s2 or None, reason, line) for the chosen sensor, straight from the serial port."""
    import serial  # python -m pip install pyserial
    with serial.Serial(port, baud, timeout=1) as ser:
        while True:
            raw = ser.readline()
            if not raw:
                continue
            text = raw.decode("utf-8", errors="replace").strip()
            if text.startswith("#"):
                print(text)
                continue
            if not (text.startswith("{") and text.endswith("}")):
                continue
            try:
                r = json.loads(text)
            except ValueError:
                continue
            if r.get("type") != "measurement":
                continue
            for c in (r.get("samples") or [r]):
                x = next((s for s in c.get("sensors", []) if s.get("id") == sid), None)
                if x is None:
                    continue
                ok = x.get("valid") and isinstance(x.get("ax_m_s2"), (int, float))
                yield c["t_ms"] / 1000.0, (x["ax_m_s2"] if ok else None), x.get("reason", "?"), text


def record(port, baud, sid):
    """Waits for rest, then returns (bias, segment) where segment = [(t, a, reason, line), ...]."""
    period = None
    last_t = None
    hist = deque()                     # recent samples while waiting
    state = "settle"
    still_since = None
    seg, quiet_since, t_start = [], None, None

    print(f"waiting for {sid} to be still and calibrated ...")
    for t, a, reason, line in samples(port, baud, sid):
        if last_t is not None and t > last_t:
            period = t - last_t if period is None else min(period, t - last_t)
        last_t = t

        if state in ("settle", "ready"):
            hist.append((t, a, reason, line))
            while hist and hist[0][0] < t - max(PRE_S, BIAS_WINDOW_S) - 0.05:
                hist.popleft()
            if a is None:
                if state == "ready":
                    print(f"  {sid} not valid ({reason}), waiting again")
                state, still_since = "settle", None
                continue
            if state == "settle":
                if abs(a) < REST_THR:
                    still_since = t if still_since is None else still_since
                    if t - still_since >= READY_S:
                        state = "ready"
                        print(f"READY: slide {sid} along the ruler now")
                else:
                    still_since = None
                continue
            # ready: wait for the push
            if abs(a) > START_THR:
                rest = [h for h in hist if h[0] < t - PRE_S and h[1] is not None]
                bias = sum(h[1] for h in rest) / len(rest) if rest else 0.0
                seg = [h for h in hist if h[0] >= t - PRE_S]
                t_start = t
                state = "moving"
                print("movement detected, recording ...")
            continue

        # moving
        seg.append((t, a, reason, line))
        if a is not None and abs(a - bias) < REST_THR:
            quiet_since = t if quiet_since is None else quiet_since
            if t - quiet_since >= END_QUIET_S:
                return bias, seg
        else:
            quiet_since = None
        if t - t_start > MAX_MOVE_S:
            print(f"movement did not end within {MAX_MOVE_S:.0f} s, evaluating what was recorded")
            return bias, seg


def integrate(seg, bias):
    """Trapezoid integration. Returns t, a, v, x (raw) and x with the end velocity forced to 0."""
    t = [s[0] - seg[0][0] for s in seg]
    a = [s[1] - bias for s in seg]
    v, x = [0.0], [0.0]
    for i in range(1, len(t)):
        dt = t[i] - t[i - 1]
        v.append(v[-1] + 0.5 * (a[i] + a[i - 1]) * dt)
        x.append(x[-1] + 0.5 * (v[i] + v[i - 1]) * dt)
    # The sensor is at rest at both ends, so the true end velocity is 0. Whatever is left is a
    # constant acceleration error; remove it (a linear ramp in v, a parabola in x).
    T = t[-1] if t[-1] > 0 else 1.0
    v_end = v[-1]
    vc = [vi - v_end * ti / T for vi, ti in zip(v, t)]
    xc = [xi - 0.5 * v_end * ti * ti / T for xi, ti in zip(x, t)]
    return t, a, v, x, vc, xc, v_end


def plot(t, a, v, vc, x, xc, cm, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(3, 1, sharex=True, figsize=(9, 7))
    ax[0].plot(t, a, linewidth=0.9)
    ax[0].axhline(0, color="k", linewidth=0.5)
    ax[0].set_ylabel("a (m/s²)")
    ax[1].plot(t, v, linewidth=0.9, label="raw")
    ax[1].plot(t, vc, linewidth=0.9, label="end velocity forced to 0")
    ax[1].set_ylabel("v (m/s)")
    ax[1].legend(loc="upper right")
    ax[2].plot(t, [100 * q for q in x], linewidth=0.9, label="raw")
    ax[2].plot(t, [100 * q for q in xc], linewidth=0.9, label="corrected")
    for s in (1, -1):
        ax[2].axhline(s * cm, color="k", linestyle="--", linewidth=0.7)
        ax[2].axhspan(s * cm * (1 - TOLERANCE), s * cm * (1 + TOLERANCE), color="tab:green", alpha=0.1)
    ax[2].set_ylabel("distance (cm)")
    ax[2].set_xlabel("time (s)")
    ax[2].legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", help="e.g. /dev/ttyUSB0")
    ap.add_argument("--cm", type=float, required=True, help="distance you slide the sensor, in cm")
    ap.add_argument("--sensor", type=int, choices=sorted(SENSORS), required=True,
                    help="0 = BASE, 1 = FLOOR_3")
    ap.add_argument("--baud", type=int, default=921600)
    args = ap.parse_args()
    if args.cm <= 0:
        ap.error("--cm must be positive")
    sid = SENSORS[args.sensor]

    try:
        bias, seg = record(args.port, args.baud, sid)
    except KeyboardInterrupt:
        print("\nstopped before a movement was recorded")
        return 1

    stamp = time.strftime("%Y%m%d_%H%M%S")
    seg_path = tmp_path(f"move_{sid}_{args.cm:g}cm_{stamp}.ndjson")
    with open(seg_path, "w", encoding="utf-8", newline="\n") as fh:
        for s in seg:
            fh.write(s[3] + "\n")

    bad = sorted({s[2] for s in seg if s[1] is None})
    if bad:
        print(f"FAIL: {sid} was not valid during the movement ({', '.join(bad)})"
              + (": push less hard, the reading hit full scale" if "saturated" in bad else ""))
        print(f"segment saved to {seg_path}")
        return 1

    t, a, v, x, vc, xc, v_end = integrate(seg, bias)
    peak_a = max(abs(q) for q in a)
    meas_cm = 100 * xc[-1]
    err = (abs(meas_cm) - args.cm) / args.cm
    ok = abs(err) <= TOLERANCE

    png = tmp_path(f"move_{sid}_{args.cm:g}cm_{stamp}_plot.png")
    plot(t, a, v, vc, x, xc, args.cm, png)

    print()
    print(f"sensor       {sid}")
    print(f"duration     {t[-1]:.2f} s ({len(seg)} samples), peak |a| {peak_a:.2f} m/s2")
    print(f"rest bias    {bias:+.4f} m/s2 (removed)")
    print(f"end velocity {v_end:+.4f} m/s before correction (0 = acceleration integrates cleanly)")
    print(f"distance     raw {100 * x[-1]:+.2f} cm, corrected {meas_cm:+.2f} cm "
          f"({'+X' if meas_cm >= 0 else '-X'} direction)")
    print(f"expected     {args.cm:.2f} cm, error {100 * err:+.1f} % (limit +/-{100 * TOLERANCE:.0f} %)")
    print("PASS" if ok else "FAIL")
    print(f"segment saved to {seg_path}")
    print(f"plot saved to {png}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
