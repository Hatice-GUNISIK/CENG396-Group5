#!/usr/bin/env python3
"""STRATA Module 2 tools for the NDJSON stream.

  python tools/m2_tools.py capture /dev/ttyUSB0 [--seconds 10] [--out file.ndjson]
      records, then prints the summary and saves the plot; everything goes to M2-sensing/tmp,
      named by date and time, and no file is ever overwritten
  python tools/m2_tools.py replay cycle_log.ndjson [--plot] [--save plot.png] [--metrics-out metrics.csv]
      --plot writes the plot to M2-sensing/tmp/<recording>_plot.png (no window); --save picks another path
  python tools/m2_tools.py serve  cycle_log.ndjson [--host 0.0.0.0] [--port 5002] [--speed 1]
  python tools/m2_tools.py live   /dev/ttyUSB0 [--host 0.0.0.0] [--port 5002] [--out file.ndjson]
      reads the board and streams every line to Module 4 over TCP (port 5002); a client gets the
      latest status first, slow clients lose the oldest lines (counted in dropped_lines), and
      every line is also saved to M2-sensing/tmp
"""
import argparse
import csv
import json
import math
import os
import socket
import statistics
import sys
import threading
import time
from collections import Counter, deque

IDS = ("BASE", "STAGE", "FLOOR_1", "FLOOR_3")
TMP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tmp")  # M2-sensing/tmp
REASONS = ("saturated", "read_error", "disconnected", "not_calibrated")


def free_path(path):
    """`path` if nothing is there yet, else path_1, path_2, ...: never overwrites a file."""
    root, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(path):
        path = f"{root}_{n}{ext}"
        n += 1
    return path


def tmp_path(name):
    os.makedirs(TMP_DIR, exist_ok=True)
    return free_path(os.path.join(TMP_DIR, name))


# ---------------------------------------------------------------- loading
def load(path):
    meas, events, statuses = [], [], []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                print(f"line {n}: invalid JSON, skipped", file=sys.stderr)
                continue
            kind = r.get("type")
            if kind == "measurement":
                for c in (r.get("samples") or [r]):     # supports batched lines too
                    c = dict(c)
                    c["by_id"] = {x.get("id"): x for x in c.get("sensors", [])}
                    meas.append(c)
            elif kind == "event":
                events.append(r)
            elif kind == "status":
                statuses.append(r)
    return meas, events, statuses


# ---------------------------------------------------------------- analysis
def never_connected(meas, sid):
    """True if the slot is 'disconnected' in every cycle: no IMU fitted there (e.g. the two-IMU setup)."""
    return all((c["by_id"].get(sid) or {}).get("reason", "absent") in ("disconnected", "absent")
               for c in meas)


def active_ids(meas):
    """Slots that had a sensor at some point; all slots if none did."""
    ids = [sid for sid in IDS if not never_connected(meas, sid)]
    return ids or list(IDS)


def timing(meas):
    seqs = [c["sequence"] for c in meas]
    ts = [c["t_ms"] for c in meas]
    missing = disorder = t_back = 0
    for i in range(1, len(meas)):
        d = seqs[i] - seqs[i - 1]
        if d > 1:
            missing += d - 1
        elif d <= 0:
            disorder += 1
        if ts[i] <= ts[i - 1]:
            t_back += 1
    steps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    period = statistics.median(steps) if steps else 0.0
    span = (ts[-1] - ts[0]) / 1000.0 if len(ts) > 1 else 0.0
    return {"cycles": len(meas), "missing": missing, "disorder": disorder,
            "t_back": t_back, "period_ms": period,
            "nominal_hz": 1000.0 / period if period else 0.0,
            "effective_hz": (len(ts) - 1) / span if span > 0 else 0.0,
            "span_s": span}


def invalid_runs(meas, sid, period):
    """(start_ms, end_ms, reason) for each stretch where the sensor is invalid for one reason."""
    runs, start, reason = [], None, None
    for c in meas:
        x = c["by_id"].get(sid)
        r = None if (x and x.get("valid")) else (x or {}).get("reason", "absent")
        if r != reason:
            if reason is not None:
                runs.append((start, c["t_ms"], reason))
            start, reason = c["t_ms"], r
    if reason is not None:
        runs.append((start, meas[-1]["t_ms"] + period, reason))
    return runs


def sensor_metrics(meas, sid, period, t0):
    xs = [c["by_id"].get(sid) for c in meas]
    vals = [x["ax_m_s2"] for x in xs
            if x and x.get("valid") and isinstance(x.get("ax_m_s2"), (int, float))]
    reasons = Counter((x or {}).get("reason", "absent") for x in xs)
    m = {"cycles": len(xs), "valid": len(vals),
         "valid_pct": 100.0 * len(vals) / len(xs) if xs else 0.0,
         "reasons": reasons}

    # Longest outage: consecutive invalid cycles, not counting the startup calibration.
    best, start, last = (0.0, 0.0), None, None
    for c, x in zip(meas, xs):
        bad = not (x and x.get("valid")) and (x or {}).get("reason") != "not_calibrated"
        if bad:
            if start is None:
                start = c["t_ms"]
            last = c["t_ms"]
        elif start is not None:
            best = max(best, (last - start + period, start), key=lambda b: b[0])
            start = None
    if start is not None:
        best = max(best, (last - start + period, start), key=lambda b: b[0])
    m["longest_outage_s"] = best[0] / 1000.0
    m["longest_outage_at_s"] = (best[1] - t0) / 1000.0 if best[0] > 0 else 0.0

    if len(vals) > 1:
        m["mean"] = statistics.fmean(vals)
        m["std"] = statistics.pstdev(vals)
        m["rms"] = math.sqrt(statistics.fmean(v * v for v in vals))
        m["peak"] = max(abs(v) for v in vals)
    return m


def valid_stretch(meas, sid):
    """Longest run of consecutive cycles (no sequence gap) in which the sensor is valid: [values]."""
    best, cur, last_seq = [], [], None
    for c in meas:
        x = c["by_id"].get(sid)
        ok = x and x.get("valid") and isinstance(x.get("ax_m_s2"), (int, float))
        if ok and last_seq is not None and c["sequence"] == last_seq + 1 and cur:
            cur.append(x["ax_m_s2"])
        elif ok:
            cur = [x["ax_m_s2"]]
        else:
            cur = []
        last_seq = c["sequence"]
        if len(cur) > len(best):
            best = cur
    return best


FFT_MIN_SAMPLES = 64


def spectrum(meas, sid, period_ms):
    """Amplitude spectrum of the sensor's longest valid stretch.

    Returns (freqs_hz, amps_m_s2, peak_hz, peak_amp, seconds_used) or None if there is too little data.
    Hann window, scaled so that a sine of amplitude A shows a peak of about A."""
    import numpy as np                                  # comes with matplotlib
    y = valid_stretch(meas, sid)
    if len(y) < FFT_MIN_SAMPLES or not period_ms:
        return None
    y = np.asarray(y, dtype=float)
    y -= y.mean()
    w = np.hanning(len(y))
    amps = 2.0 * np.abs(np.fft.rfft(y * w)) / w.sum()
    freqs = np.fft.rfftfreq(len(y), d=period_ms / 1000.0)
    usable = freqs >= 2 * freqs[1]                      # skip DC and the bins next to it
    k = int(np.argmax(np.where(usable, amps, 0.0)))
    return freqs, amps, float(freqs[k]), float(amps[k]), len(y) * period_ms / 1000.0


def report(meas, events, statuses):
    tm = timing(meas)
    t0 = meas[0]["t_ms"]
    print(f"{tm['cycles']} cycles over {tm['span_s']:.2f} s, nominal {tm['nominal_hz']:.1f} Hz, "
          f"effective {tm['effective_hz']:.1f} Hz")
    print(f"sequence: {tm['missing']} missing, {tm['disorder']} repeated/reordered; "
          f"t_ms not increasing: {tm['t_back']}")
    print(f"{len(statuses)} status records, {len(events)} events")
    for e in events:
        print(f"  t={e['t_ms']:10.3f} ms  {e.get('kind', '?'):<17} "
              f"{e.get('sensor_id', '-'):<8} {e.get('reason', '')}")

    metrics = {}
    print("\n--- per-sensor metrics (m/s2, valid cycles only) ---")
    for sid in IDS:
        m = sensor_metrics(meas, sid, tm["period_ms"], t0)
        metrics[sid] = m
        if never_connected(meas, sid):
            print(f"{sid}: not connected in this recording")
            continue
        why = {k: v for k, v in m["reasons"].items() if k != "ok"}
        print(f"{sid}: {m['valid']}/{m['cycles']} valid ({m['valid_pct']:.1f}%), "
              f"not valid because: {why or 'none'}")
        if m["longest_outage_s"] > 0:
            print(f"  longest outage {m['longest_outage_s']:.3f} s at {m['longest_outage_at_s']:.3f} s")
        if "mean" in m:
            print(f"  mean {m['mean']:+.4f}  std {m['std']:.4f}  rms {m['rms']:.4f}  peak {m['peak']:.4f}")
        else:
            print("  no valid data")
        try:
            sp = spectrum(meas, sid, tm["period_ms"])
        except ImportError:
            sp = None
        if sp:
            m["dominant_hz"], m["dominant_amp"] = sp[2], sp[3]
            print(f"  FFT: dominant {sp[2]:.2f} Hz, amplitude {sp[3]:.4f} m/s2 "
                  f"(longest valid stretch, {sp[4]:.2f} s, resolution {1 / sp[4]:.2f} Hz)")
    return metrics


def write_metrics(path, metrics):
    cols = (["sensor", "cycles", "valid", "valid_pct"] + list(REASONS) +
            ["longest_outage_s", "longest_outage_at_s", "mean", "std", "rms", "peak",
             "dominant_hz", "dominant_amp"])
    path = free_path(path)                              # never overwrite an earlier CSV
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for sid, m in metrics.items():
            row = [sid, m["cycles"], m["valid"], f"{m['valid_pct']:.2f}"]
            row += [m["reasons"].get(r, 0) for r in REASONS]
            row += [f"{m['longest_outage_s']:.3f}", f"{m['longest_outage_at_s']:.3f}"]
            row += [f"{m[k]:.5f}" if k in m else ""
                    for k in ("mean", "std", "rms", "peak", "dominant_hz", "dominant_amp")]
            w.writerow(row)
    print(f"\nmetrics written to {path}")


# ---------------------------------------------------------------- plot
def plot(meas, events, period, out):
    """Draws the recording into the PNG file `out`; never opens a window."""
    import matplotlib
    matplotlib.use("Agg")                               # file output only
    import matplotlib.pyplot as plt                     # pip install matplotlib
    from matplotlib.patches import Patch
    t0 = meas[0]["t_ms"]
    t = [(c["t_ms"] - t0) / 1000.0 for c in meas]
    colors = {"saturated": "tab:red", "read_error": "tab:orange",
              "disconnected": "tab:gray", "not_calibrated": "tab:blue"}

    ids = active_ids(meas)                              # leave out slots with no IMU fitted
    fig, axes = plt.subplots(len(ids), 2, figsize=(15, 2 + 1.8 * len(ids)), squeeze=False,
                             gridspec_kw={"width_ratios": [2.2, 1]})
    for i in range(1, len(ids)):                        # time panels share x
        axes[i, 0].sharex(axes[0, 0])
    for ax, fx, sid in zip(axes[:, 0], axes[:, 1], ids):
        y = []
        for c in meas:
            x = c["by_id"].get(sid)
            ok = x and x.get("valid") and isinstance(x.get("ax_m_s2"), (int, float))
            y.append(x["ax_m_s2"] if ok else math.nan)
        ax.plot(t, y, linewidth=0.8)
        for a, b, reason in invalid_runs(meas, sid, period):
            ax.axvspan((a - t0) / 1000.0, (b - t0) / 1000.0,
                       color=colors.get(reason, "tab:gray"), alpha=0.25, linewidth=0)
        for e in events:
            if e.get("sensor_id") == sid:
                ax.axvline((e["t_ms"] - t0) / 1000.0, color="k", linestyle="--", linewidth=0.8)
        if all(math.isnan(v) for v in y):
            ax.text(0.5, 0.5, "no valid data", transform=ax.transAxes, ha="center", va="center")
        ax.set_ylabel(f"{sid}\n(m/s²)")

        sp = spectrum(meas, sid, period)
        if sp:
            freqs, amps, pk_f, pk_a, secs = sp
            fx.plot(freqs, amps, linewidth=0.8, color="tab:purple")
            fx.plot([pk_f], [pk_a], "o", color="tab:red", markersize=4)
            fx.annotate(f"{pk_f:.2f} Hz", (pk_f, pk_a), textcoords="offset points", xytext=(6, -2),
                        fontsize=8, va="top")
            f_max = min(freqs[-1], max(20.0, 5 * pk_f))   # building motion is a few Hz: zoom in
            fx.set_xlim(0, f_max)
            fx.set_title(f"FFT of {secs:.1f} s valid stretch, 0-{f_max:.0f} Hz shown "
                         f"(up to {freqs[-1]:.0f} Hz measured)", fontsize=8, loc="right")
        else:
            fx.text(0.5, 0.5, "too little valid data for FFT", transform=fx.transAxes,
                    ha="center", va="center", fontsize=8)
        fx.set_ylabel("amplitude\n(m/s²)")
    axes[-1, 0].set_xlabel("time (s)")
    axes[-1, 1].set_xlabel("frequency (Hz)")
    fig.legend(handles=[Patch(color=c, alpha=0.25, label=r) for r, c in colors.items()],
               loc="upper left", ncol=4)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"plot saved to {out}")


def cmd_replay(args):
    meas, events, statuses = load(args.file)
    if not meas:
        print("no measurement records found")
        return
    metrics = report(meas, events, statuses)
    if args.metrics_out:
        write_metrics(args.metrics_out, metrics)
    if args.plot or args.save:
        out = free_path(args.save) if args.save else \
            tmp_path(os.path.splitext(os.path.basename(args.file))[0] + "_plot.png")
        plot(meas, events, timing(meas)["period_ms"], out)


# ---------------------------------------------------------------- serve
def first_t_ms(r):
    if "samples" in r and r["samples"]:
        return r["samples"][0].get("t_ms")
    return r.get("t_ms")


def handle(conn, addr, lines, speed):
    """Replay the recording to one client, paced by the recorded t_ms."""
    print(f"client {addr} connected")
    lock = threading.Lock()
    stop = threading.Event()
    start = time.monotonic()
    t_first = lines[0][0]

    def send(b):
        with lock:
            conn.sendall(b)

    def device_t_ms():
        return t_first + (time.monotonic() - start) * 1000.0 * speed

    def reader():                                       # answers time_request lines
        buf = b""
        try:
            while not stop.is_set():
                data = conn.recv(4096)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("type") == "time_request":
                        reply = {"type": "time_reply", "nonce": r.get("nonce"),
                                 "t_ms": round(device_t_ms(), 3)}
                        send((json.dumps(reply) + "\n").encode())
        except OSError:
            pass
        stop.set()

    threading.Thread(target=reader, daemon=True).start()
    try:
        for t, raw in lines:
            if t is not None:
                delay = start + (t - t_first) / 1000.0 / speed - time.monotonic()
                if delay > 0 and stop.wait(delay):
                    break
            send(raw)
        else:
            print(f"client {addr}: whole recording sent")
    except OSError:
        print(f"client {addr} dropped")
    finally:
        stop.set()
        conn.close()


def cmd_serve(args):
    lines = []
    with open(args.file, "rb") as fh:
        for raw in fh:
            raw = raw.strip()
            if raw:
                lines.append((first_t_ms(json.loads(raw)), raw + b"\n"))
    if not lines:
        print("empty recording")
        return
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.host, args.port))
    srv.listen()
    print(f"serving {len(lines)} lines from {args.file} on {args.host}:{args.port} "
          f"(each client gets the recording from the start; Ctrl+C to stop)")
    try:
        while True:
            conn, addr = srv.accept()
            threading.Thread(target=handle, args=(conn, addr, lines, args.speed),
                             daemon=True).start()
    except KeyboardInterrupt:
        print("\nstopped")

def cmd_capture(args):
    import serial  # python -m pip install pyserial
    n = skipped = 0
    stamp = time.strftime("%Y%m%d_%H%M%S")
    args.out = free_path(args.out) if args.out else tmp_path(f"kayit_{stamp}.ndjson")
    t_end = time.monotonic() + args.seconds if args.seconds else None
    print(f"capturing from {args.port} at {args.baud} baud to {args.out} (Ctrl+C to stop)")
    try:
        with serial.Serial(args.port, args.baud, timeout=1) as ser, \
             open(args.out, "w", encoding="utf-8", newline="\n") as out:
            while t_end is None or time.monotonic() < t_end:
                raw = ser.readline()
                if not raw:
                    continue
                text = raw.decode("utf-8", errors="replace").strip()
                if text.startswith("#"):
                    print(text)                       # notes from the firmware
                elif text.startswith("{") and text.endswith("}"):
                    try:
                        json.loads(text)
                    except ValueError:
                        skipped += 1
                        continue
                    out.write(text + "\n")
                    out.flush()
                    n += 1
                else:
                    skipped += 1                      # boot noise, partial lines
    except KeyboardInterrupt:
        pass
    print(f"\nsaved {n} lines to {args.out} ({skipped} skipped)")

    # Recording done: summary and plot straight away, plot next to the recording.
    meas, events, statuses = load(args.out)
    if not meas:
        print("no measurement records: is the measuring firmware (env esp32dev) on the board?")
        return
    print()
    report(meas, events, statuses)
    png = free_path(os.path.splitext(args.out)[0] + "_plot.png")
    plot(meas, events, timing(meas)["period_ms"], png)


# ---------------------------------------------------------------- live
class LiveClient:
    """One connected Module 4 client. Lines wait in a bounded queue; if the client reads too
    slowly the oldest unsent lines are dropped and counted, so the serial reader never waits."""

    def __init__(self, conn, addr, hub, max_queue):
        self.conn, self.addr, self.hub = conn, addr, hub
        self.queue = deque()
        self.max_queue = max_queue
        self.dropped = 0
        self.cond = threading.Condition()
        self.send_lock = threading.Lock()
        self.closed = False

    def push(self, raw, is_status=False):
        with self.cond:
            if self.closed:
                return
            if len(self.queue) >= self.max_queue:
                self.queue.popleft()
                self.dropped += 1
            self.queue.append((raw, is_status))
            self.cond.notify()

    def _with_drops(self, raw):
        """Status line with this client's dropped lines added to the firmware's count."""
        try:
            r = json.loads(raw)
        except ValueError:
            return raw
        r["dropped_lines"] = int(r.get("dropped_lines") or 0) + self.dropped
        return (json.dumps(r, separators=(",", ":")) + "\n").encode()

    def _send(self, raw):
        with self.send_lock:
            self.conn.sendall(raw)

    def sender(self):
        try:
            while True:
                with self.cond:
                    while not self.queue and not self.closed:
                        self.cond.wait()
                    if self.closed:
                        return
                    raw, is_status = self.queue.popleft()
                self._send(self._with_drops(raw) if is_status else raw)
        except OSError:
            pass
        finally:
            self.close()

    def reader(self):
        """Answers {"type":"time_request","nonce":...} with the current device t_ms."""
        buf = b""
        try:
            while True:
                data = self.conn.recv(4096)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and r.get("type") == "time_request":
                        t = self.hub.device_t_ms()
                        reply = {"type": "time_reply", "nonce": r.get("nonce"),
                                 "t_ms": round(t, 3) if t is not None else None}
                        self._send((json.dumps(reply) + "\n").encode())
        except OSError:
            pass
        finally:
            self.close()

    def close(self):
        with self.cond:
            if self.closed:
                return
            self.closed = True
            self.cond.notify()
        try:
            self.conn.close()
        except OSError:
            pass
        self.hub.remove(self)


class LiveHub:
    """Shares the serial stream with every connected client."""

    def __init__(self, max_queue):
        self.lock = threading.Lock()
        self.clients = []
        self.max_queue = max_queue
        self.last_status = None
        self.last_t_ms = None            # device t_ms of the newest measurement
        self.last_rx = None              # host monotonic time it arrived

    def device_t_ms(self):
        """Current device t_ms: newest measurement time plus the time passed since it arrived."""
        with self.lock:
            if self.last_t_ms is None:
                return None
            return self.last_t_ms + (time.monotonic() - self.last_rx) * 1000.0

    def add(self, conn, addr):
        c = LiveClient(conn, addr, self, self.max_queue)
        with self.lock:
            self.clients.append(c)
            status = self.last_status
        if status is not None:
            c.push(status, is_status=True)   # a client gets the latest status first
        threading.Thread(target=c.sender, daemon=True).start()
        threading.Thread(target=c.reader, daemon=True).start()
        print(f"client {addr} connected")

    def remove(self, c):
        with self.lock:
            if c in self.clients:
                self.clients.remove(c)
                print(f"client {c.addr} disconnected ({c.dropped} lines dropped for it)")

    def publish(self, raw, record):
        kind = record.get("type")
        with self.lock:
            if kind == "status":
                self.last_status = raw
            elif kind == "measurement":
                c = (record.get("samples") or [record])[-1]
                if isinstance(c.get("t_ms"), (int, float)):
                    self.last_t_ms, self.last_rx = c["t_ms"], time.monotonic()
            clients = list(self.clients)
        for c in clients:
            c.push(raw, is_status=(kind == "status"))


def cmd_live(args):
    import serial  # python -m pip install pyserial
    hub = LiveHub(args.max_queue)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out_path = free_path(args.out) if args.out else tmp_path(f"kayit_live_{stamp}.ndjson")

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.host, args.port))
    srv.listen()

    def accept_loop():
        while True:
            try:
                conn, addr = srv.accept()
            except OSError:
                return
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            hub.add(conn, addr)

    threading.Thread(target=accept_loop, daemon=True).start()
    print(f"live: {args.port_name} at {args.baud} baud -> TCP {args.host}:{args.port}, "
          f"also saved to {out_path} (Ctrl+C to stop)")

    n = 0
    last_seq = None
    try:
        with open(out_path, "w", encoding="utf-8", newline="\n") as out:
            while True:
                try:
                    with serial.Serial(args.port_name, args.baud, timeout=1) as ser:
                        print(f"serial port {args.port_name} open")
                        while True:
                            raw = ser.readline()
                            if not raw:
                                continue
                            text = raw.decode("utf-8", errors="replace").strip()
                            if text.startswith("#"):
                                print(text)                       # notes from the firmware
                                continue
                            if not (text.startswith("{") and text.endswith("}")):
                                continue                          # boot noise, partial lines
                            try:
                                record = json.loads(text)
                            except ValueError:
                                continue
                            if not isinstance(record, dict):
                                continue

                            lines = []
                            if record.get("type") == "measurement":
                                seq = (record.get("samples") or [record])[0].get("sequence")
                                if isinstance(seq, int) and last_seq is not None and seq < last_seq:
                                    # The board restarted: sequence and t_ms began again from 0.
                                    reset = {"type": "event", "schema_version": 1,
                                             "source": record.get("source", "m2_imu"),
                                             "t_ms": (record.get("samples") or [record])[0].get("t_ms"),
                                             "kind": "clock_reset", "sensor_id": None,
                                             "reason": "board restarted; sequence and t_ms start again"}
                                    lines.append((json.dumps(reset, separators=(",", ":")), reset))
                                    print("board restarted: clock_reset event sent")
                                if isinstance(seq, int):
                                    last_seq = (record.get("samples") or [record])[-1].get("sequence", seq)
                            lines.append((text, record))

                            for line, rec in lines:
                                out.write(line + "\n")
                                hub.publish((line + "\n").encode(), rec)
                                n += 1
                            if n % 1000 < len(lines):
                                out.flush()
                except serial.SerialException as e:
                    print(f"serial port {args.port_name}: {e}; trying again in 1 s")
                    out.flush()
                    time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        srv.close()
    print(f"\nstopped; {n} lines saved to {out_path}")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    rp = sub.add_parser("replay", help="summary, metrics and plot of a recording")
    rp.add_argument("file")
    rp.add_argument("--plot", action="store_true",
                    help="save a plot as PNG in M2-sensing/tmp/<recording>_plot.png")
    rp.add_argument("--save", help="save the plot to this PNG file instead of M2-sensing/tmp")
    rp.add_argument("--metrics-out", help="write per-sensor metrics to this CSV file")
    rp.set_defaults(func=cmd_replay)

    sv = sub.add_parser("serve", help="stream a recording over TCP")
    sv.add_argument("file")
    sv.add_argument("--host", default="0.0.0.0")
    sv.add_argument("--port", type=int, default=5002)
    sv.add_argument("--speed", type=float, default=1.0, help="1 = real time")
    sv.set_defaults(func=cmd_serve)

    cp = sub.add_parser("capture", help="record the serial output, then print the summary and save a plot")
    cp.add_argument("port", help="e.g. COM5")
    cp.add_argument("--baud", type=int, default=921600)
    cp.add_argument("--out", help="recording file (default M2-sensing/tmp/kayit_<date>_<time>.ndjson); "
                                  "an existing file is never overwritten")
    cp.add_argument("--seconds", type=float, default=10, help="stop after this long (0 = until Ctrl+C)")
    cp.set_defaults(func=cmd_capture)

    lv = sub.add_parser("live", help="read the board and stream it to Module 4 over TCP")
    lv.add_argument("port_name", metavar="port", help="serial port, e.g. COM5 or /dev/ttyUSB0")
    lv.add_argument("--baud", type=int, default=921600)
    lv.add_argument("--host", default="0.0.0.0")
    lv.add_argument("--port", type=int, default=5002, help="TCP port Module 4 connects to")
    lv.add_argument("--out", help="local copy of every line (default M2-sensing/tmp/kayit_live_<date>_<time>.ndjson)")
    lv.add_argument("--max-queue", type=int, default=500,
                    help="unsent lines kept per client before the oldest are dropped (500 = 5 s at 100 Hz)")
    lv.set_defaults(func=cmd_live)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()