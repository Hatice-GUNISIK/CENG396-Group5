"""Compare a Module 3 trial with something known: a crank's sine, an accelerometer, an encoder,
or the other targets on the same rigid card.

  python compare.py sine     trials/<id> [--target BASE] [--crank-hz 2 --crank-mm 9]
  python compare.py accel    trials/<id> phyphox.csv | m2_capture.ndjson [--target BASE] [--sensor BASE]
  python compare.py position trials/<id> encoder.csv [--target BASE]
  python compare.py rigid    trials/<id> [--video VIDEO | --across-mm BASE=106,FLOOR_1=34,...]

Each mode writes its section into <trial>/compare_report.json (other sections are kept) and a
plot compare_<mode>.png; --out puts both somewhere else. The arithmetic is in comparison.py.
The results are demonstration results: nothing here has been checked against an accelerometer
unless the accel mode was given one.
"""
import argparse
import csv
import io
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

import comparison as cmp
import core
import plot

HERE = Path(__file__).resolve().parent
NOTE = "Demonstration output. Accuracy has not been validated unless a reference says so."


class InputError(Exception):
    """A file or option compare.py cannot use; the message says why."""


# ---------------------------------------------------------------- reading

def load_trial(folder):
    """Records of a trial folder: times (s), {name: x}, {name: a} as NaN arrays, metadata."""
    folder = Path(folder)
    path = folder / "measurements.jsonl"
    if not path.is_file():
        raise InputError(f"No measurements.jsonl in {folder}.")
    recs = [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s.strip()]
    recs = [r for r in recs if r.get("type") == "measurement"]
    if not recs:
        raise InputError(f"{path} has no measurement records.")
    meta_path = folder / "metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    names = [m["name"] for m in recs[0]["markers"]]

    def series(key):
        return {n: cmp.as_array([r["markers"][i].get(key) for r in recs]) for i, n in enumerate(names)}

    trial = {"folder": folder, "records": recs, "meta": meta, "names": names,
             "t_s": np.array([r["t_ms"] for r in recs], float) / 1000,
             "x": series("x_mm"), "a": series("ax_m_s2"),
             "trial_id": recs[0].get("trial_id", folder.name)}
    if all("capture_unix_ms" in r for r in recs):
        trial["capture_s"] = np.array([r["capture_unix_ms"] for r in recs], float) / 1000
    if all(r.get("source_t_ms") is not None for r in recs):
        trial["source_s"] = np.array([r["source_t_ms"] for r in recs], float) / 1000
    return trial


def nominal_fps(trial):
    fps = (trial["meta"].get("acceleration") or {}).get("nominal_fps")
    if fps:
        return float(fps)
    return 1.0 / float(np.median(np.diff(trial["t_s"])))


def _split(line, delim):
    return next(csv.reader([line], delimiter=delim))


def _number(text, decimal_comma):
    s = text.strip().strip('"')
    if decimal_comma:
        s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return np.nan
    return v if math.isfinite(v) else np.nan


def read_table(path):
    """A CSV with a header row, as phyphox and spreadsheets write it: comma, semicolon or tab
    separated; with ; or tab a decimal comma is accepted. Returns (header, columns as float
    arrays with NaN for empty or non-numeric cells)."""
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = [s for s in text.splitlines() if s.strip()]
    if len(lines) < 2:
        raise InputError(f"{path}: needs a header row and data rows.")
    head = lines[0]
    delim = max([",", ";", "\t"], key=head.count)
    if head.count(delim) == 0:
        raise InputError(f"{path}: cannot tell the column separator from the header {head!r}.")
    header = [h.strip() for h in _split(head, delim)]
    decimal_comma = delim != ","
    rows = [_split(s, delim) for s in lines[1:]]
    cols = [np.array([_number(r[k], decimal_comma) if k < len(r) else np.nan for r in rows])
            for k in range(len(header))]
    return header, cols


def _time_column(header, path):
    for k, h in enumerate(header):
        low = h.lower()
        if "time" in low or low in ("t", "t_s", "t_ms"):
            return k, (0.001 if "ms" in low.replace("time", "") else 1.0)
    raise InputError(f"{path}: no time column (a header with 'time', 't_s' or 't_ms'); "
                     f"columns are {header}.")


def _pick_column(header, wanted, preferences, path):
    low = [h.lower() for h in header]
    if wanted:
        exact = [k for k, h in enumerate(low) if h == wanted.lower()]
        part = [k for k, h in enumerate(low) if wanted.lower() in h]
        hits = exact or part
        if len(hits) != 1:
            raise InputError(f"{path}: column {wanted!r} matches {len(hits)} columns of {header}.")
        return hits[0]
    for test in preferences:
        hits = [k for k, h in enumerate(low) if test(h)]
        if hits:
            return hits[0]
    raise InputError(f"{path}: cannot tell which column to use from {header}; name it with --column.")


def read_phyphox(path, column=None):
    """Acceleration from a phyphox CSV export (or any CSV with a time column and an acceleration
    column). Without --column: 'Linear Acceleration x', else 'Acceleration x', else the first
    column naming acceleration and x. Times in s unless the header says ms."""
    header, cols = read_table(path)
    tk, unit = _time_column(header, path)
    prefs = [lambda h: "linear acceleration x" in h,
             lambda h: "acceleration x" in h,
             lambda h: "acc" in h and ("x" in h.replace("acc", "", 1))]
    k = _pick_column(header, column, prefs, path)
    return cols[tk] * unit, cols[k], f"{Path(path).name}: {header[k]}"


def read_position_csv(path, column=None):
    """Position from a CSV with a time column and an x_mm column (or --column)."""
    header, cols = read_table(path)
    tk, unit = _time_column(header, path)
    k = _pick_column(header, column, [lambda h: h == "x_mm", lambda h: "x_mm" in h, lambda h: "mm" in h], path)
    return cols[tk] * unit, cols[k], f"{Path(path).name}: {header[k]}"


def read_m2(path, sensor):
    """Acceleration of one sensor from a Module 2 NDJSON capture (type: measurement, sensors[]
    with id, ax_m_s2, valid). Invalid samples are NaN. Times from t_ms."""
    t, a, seen = [], [], set()
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            raise InputError(f"{path}: line {n} is not JSON.")
        if r.get("type") != "measurement":
            continue
        for s in r.get("sensors", []):
            seen.add(s.get("id"))
            if s.get("id") == sensor:
                ok = s.get("valid") and s.get("ax_m_s2") is not None
                t.append(r["t_ms"] / 1000)
                a.append(float(s["ax_m_s2"]) if ok else np.nan)
    if not t:
        raise InputError(f"{path}: no sensor {sensor!r}; sensors are {sorted(x for x in seen if x)}.")
    return np.array(t, float), np.array(a, float), f"{Path(path).name}: {sensor} ax_m_s2"


def read_reference_accel(path, sensor, column):
    if Path(path).suffix.lower() in (".ndjson", ".jsonl"):
        return read_m2(path, sensor)
    return read_phyphox(path, column)


def parse_across(text, names):
    out = {}
    for part in text.split(","):
        name, _, value = part.partition("=")
        try:
            out[name.strip()] = float(value)
        except ValueError:
            raise InputError(f"--across-mm: {part!r} is not NAME=number.")
    missing = [n for n in names if n not in out]
    if missing:
        raise InputError(f"--across-mm: no value for {missing}.")
    return out


def find_video(trial, given):
    """The trial's video: --video, else the path in metadata.json, else a file of that name in
    videos/ next to this program (the recorded examples)."""
    if given:
        return Path(given)
    v = trial["meta"].get("video")
    if v:
        if Path(v).is_file():
            return Path(v)
        local = HERE / "videos" / Path(v.replace("\\", "/")).name
        if local.is_file():
            return local
    raise InputError("Cannot find the trial's video; give it with --video, or the positions with --across-mm.")


def measure_across(trial, video):
    """Targets' positions across the axis, from the frames the zero was taken on (the
    zero_samples frames just before the first measured frame), in the trial's own setup."""
    meta = trial["meta"]
    cfg, zero = meta.get("config"), meta.get("zero")
    if not cfg or not zero:
        raise InputError("metadata.json has no config/zero; give --across-mm.")
    zero = {**zero, "marker_edges_px": {int(k): v for k, v in zero["marker_edges_px"].items()}}
    first = trial["records"][0].get("video_frame")
    if first is None:
        raise InputError("The records have no video_frame; give --across-mm.")
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise InputError(f"Cannot open {video}.")
    try:
        start = max(0, int(first) - int(cfg["zero_samples"]))
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
        detector, dets = core.make_detector(cfg), []
        for _ in range(int(first) - start):
            ok, img = cap.read()
            if not ok:
                break
            dets.append(core.detect(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), detector, cfg))
    finally:
        cap.release()
    across = cmp.across_axis_mm(dets, cfg, zero)
    lost = [n for n, v in across.items() if v is None]
    if lost:
        raise InputError(f"{lost} not seen in the zero frames of {video}; give --across-mm.")
    return across, f"{Path(video).name}, frames {start}-{int(first) - 1}"


# ---------------------------------------------------------------- plots

COLORS = plot.COLORS + [(0, 0, 200), (120, 120, 120)]


def draw_panels(path, title, panels):
    """panels: [(label, [(name, t, y, color), ...])]; NaN breaks a line. One shared time axis."""
    W, PH, L, R, T = 1400, 230, 95, 30, 50
    img = np.full((T + PH * len(panels) + 50, W, 3), 255, np.uint8)
    ts = np.concatenate([np.asarray(s[1], float) for _, ss in panels for s in ss])
    t0, t1 = float(np.nanmin(ts)), float(np.nanmax(ts))
    tx = lambda s: int(L + (s - t0) / max(t1 - t0, 1e-9) * (W - L - R))
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, title, (L, 30), font, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    for k, (label, series) in enumerate(panels):
        top, bot = T + k * PH + 15, T + (k + 1) * PH - 25
        vals = np.concatenate([np.asarray(s[2], float) for s in series])
        vals = vals[np.isfinite(vals)]
        m = max(float(np.abs(vals).max()) if vals.size else 0.0, 1e-3)
        step = plot.nice_step(2 * m)
        hi = math.ceil(m / step) * step
        ty = lambda v: int(bot - (v + hi) / (2 * hi) * (bot - top))
        cv2.rectangle(img, (L, top), (W - R, bot), (0, 0, 0), 1)
        for v in np.arange(-hi, hi + step / 2, step):
            cv2.line(img, (L, ty(v)), (W - R, ty(v)), (150, 150, 150) if abs(v) < step / 2 else (225, 225, 225), 1)
            cv2.putText(img, "0" if abs(v) < step / 2 else "%+g" % v, (L - 60, ty(v) + 4), font, 0.4,
                        (90, 90, 90), 1, cv2.LINE_AA)
        tick = plot.nice_step(t1 - t0)
        for s in np.arange(math.ceil(t0 / tick) * tick, t1 + 1e-9, tick):
            cv2.line(img, (tx(s), bot), (tx(s), bot + 4), (0, 0, 0), 1)
            if k == len(panels) - 1:
                cv2.putText(img, "%g" % s, (tx(s) - 8, bot + 18), font, 0.4, (0, 0, 0), 1, cv2.LINE_AA)
        x_text = L + 8
        cv2.putText(img, label, (x_text, top + 18), font, 0.55, (0, 0, 0), 1, cv2.LINE_AA)
        for j, (name, t, y, color) in enumerate(series):
            t, y = np.asarray(t, float), np.asarray(y, float)
            for i in range(1, len(t)):
                if np.isfinite(y[i]) and np.isfinite(y[i - 1]):
                    cv2.line(img, (tx(t[i - 1]), ty(y[i - 1])), (tx(t[i]), ty(y[i])), color, 2, cv2.LINE_AA)
            cv2.putText(img, name, (x_text, top + 40 + 18 * j), font, 0.5, color, 2, cv2.LINE_AA)
    ok, png = cv2.imencode(".png", img)   # imwrite cannot write to non-ASCII paths on Windows
    if not ok:
        raise InputError(f"Cannot encode the plot {path}.")
    Path(path).write_bytes(png.tobytes())


# ---------------------------------------------------------------- modes

def mode_sine(trial, args):
    target = args.target
    t, x, a = trial["t_s"], trial["x"][target], trial["a"][target]
    cfg = trial["meta"].get("config")
    fps = nominal_fps(trial)
    gain = (lambda f: core.accel_gain(cfg, fps, f)) if cfg else None
    rep = cmp.sine_check(t, x, a, gain=gain, start_s=args.start, end_s=args.end,
                         nominal_hz=args.crank_hz, nominal_mm=args.crank_mm)
    rep = {"target": target, **rep}
    lines = [f"Sine check, {target}, segment {_seg(rep)}:"]
    if rep["reason"] != "ok":
        lines.append(f"  no result: {rep['reason']}")
        return rep, lines, None
    lines += [f"  position: {rep['amplitude_mm']:.3f} mm at {rep['hz']:.4f} Hz "
              f"(fit r2 {rep['position_fit']['r2']:.4f})",
              f"  expected acceleration A(2 pi f)^2: {rep['expected_accel_amplitude_m_s2']:.4f} m/s2",
              f"  camera acceleration (sine fit):    {rep['camera_accel_amplitude_m_s2']:.4f} m/s2"
              f"  -> ratio {rep['ratio']:.3f}, phase error {rep['phase_error_deg']:+.1f} deg"]
    if rep["filter_gain"] is not None:
        lines.append(f"  the window keeps {rep['filter_gain']:.3f} at this frequency; "
                     f"ratio after that {rep['ratio_after_filter_gain']:.3f}")
    if "nominal" in rep:
        n = rep["nominal"]
        lines.append(f"  crank as set: {n['amplitude_mm']:g} mm at {n['hz']:g} Hz -> "
                     f"{n['accel_amplitude_m_s2']:.4f} m/s2; camera / set {n['camera_over_nominal']:.3f}")

    def draw(path):
        s0, s1 = rep["segment_s"]
        inside = (t >= s0) & (t <= s1)
        pf, af = rep["position_fit"], rep["acceleration_fit"]
        w = 2 * math.pi * rep["hz"]
        tt = t[inside]
        xs = pf["amplitude"] * np.sin(w * tt + pf["phase_rad"]) + pf["offset"]
        as_ = af["amplitude"] * np.sin(w * tt + af["phase_rad"]) + af["offset"]
        draw_panels(path, f"{trial['trial_id']}: {target}, sine fit {rep['hz']:.3f} Hz "
                          f"(fitted segment only; offsets and drift left in the data)", [
            (f"position (mm), fit {rep['amplitude_mm']:.2f} mm",
             [("camera", t, x, COLORS[0]), ("sine fit", tt, xs, COLORS[4])]),
            (f"acceleration (m/s2): camera {rep['camera_accel_amplitude_m_s2']:.3f}, "
             f"expected {rep['expected_accel_amplitude_m_s2']:.3f}",
             [("camera", t, a, COLORS[1]), ("sine at the same f", tt, as_, COLORS[4])])])
    return rep, lines, draw


def _seg(rep):
    s = rep.get("segment_s")
    return "none" if not s else f"{s[0]:.2f}-{s[1]:.2f} s ({rep.get('segment', '')})"


def _m3_times(trial, args):
    if args.m3_time == "capture_unix_ms":
        if "capture_s" not in trial:
            raise InputError("This trial has no capture_unix_ms (only live trials do).")
        return trial["capture_s"]
    if args.m3_time == "source_t_ms":
        if "source_s" not in trial:
            raise InputError("This trial's records have no source_t_ms.")
        return trial["source_s"]
    return trial["t_s"]


def mode_reference(trial, args, kind):
    target = args.target
    t = _m3_times(trial, args)
    if kind == "accel":
        rt, rv, label = read_reference_accel(args.reference, args.sensor or target, args.column)
        m3, unit = trial["a"][target], "m/s2"
    else:
        rt, rv, label = read_position_csv(args.reference, args.column)
        m3, unit = trial["x"][target], "mm"
    order = np.argsort(rt)
    rt, rv = rt[order] + args.ref_offset_s, rv[order] * args.sign
    smoothing = None
    if kind == "accel" and not args.no_smooth:
        acc = trial["meta"].get("acceleration") or {}
        half, order_ = acc.get("half_window_s"), acc.get("poly_order")
        if half and order_:
            rv = cmp.smooth(rt, rv, half, order_)
            smoothing = {"half_window_s": half, "poly_order": order_}
    rep, ref_on_m3 = cmp.compare_series(t, m3, rt, rv, max_lag_s=args.max_lag_s)
    period = 1.0 / nominal_fps(trial)
    rep = {"target": target, "reference": label, "quantity": unit, "reference_sign": args.sign,
           "reference_offset_s": args.ref_offset_s, "camera_time": args.m3_time,
           "reference_smoothing": smoothing, **rep,
           "clock_map_suggestion": cmp.clock_map(rep["lag_s"], period)}
    if rep["lag_s"] is not None and abs(abs(rep["lag_s"]) - args.max_lag_s) < period:
        rep["warning_lag"] = ("The best shift is at the edge of the search; widen --max-lag-s or set "
                              "--ref-offset-s near the true offset.")
    lines = [f"{kind} comparison, {target} vs {label}:"]
    if rep["reason"] != "ok":
        lines.append(f"  no result: {rep['reason']}")
        return rep, lines, None
    lines += [f"  shift: the reference is {rep['lag_s'] * 1000:+.1f} ms later than the camera "
              f"(correlation {rep['correlation']:+.3f}, {rep['samples']} samples)",
              f"  gain (camera / reference): {rep['gain']:.3f}",
              f"  RMS error {rep['rms_error']:.4g} {unit}; after gain and offset {rep['rms_error_after_gain']:.4g} {unit}"
              f" (camera RMS {rep['camera_rms']:.4g}, reference RMS {rep['reference_rms']:.4g})",
              f"  clock map for Module 4: reference_t_ms = 1.0 * camera_t_ms + {rep['lag_s'] * 1000:.1f}"]
    for w in rep.get("warnings", []) + ([rep["warning_lag"]] if "warning_lag" in rep else []):
        lines.append("  WARNING: " + w)

    def draw(path):
        diff = m3 - ref_on_m3
        draw_panels(path, f"{trial['trial_id']}: {target} vs reference, shifted {rep['lag_s'] * 1000:+.1f} ms", [
            (f"{'acceleration' if kind == 'accel' else 'position'} ({unit})",
             [("camera", t, m3, COLORS[0]), ("reference (shifted)", t, ref_on_m3, COLORS[4])]),
            (f"camera - reference ({unit})", [("difference", t, diff, COLORS[2])])])
    return rep, lines, draw


def mode_rigid(trial, args):
    names = args.targets.split(",") if args.targets else trial["names"]
    unknown = [n for n in names if n not in trial["names"]]
    if unknown or len(names) < 2:
        raise InputError(f"--targets: need two or more of {trial['names']}.")
    if args.across_mm:
        across, source = parse_across(args.across_mm, names), "given with --across-mm"
    else:
        across, source = measure_across(trial, find_video(trial, args.video))
    X = np.column_stack([trial["x"][n] for n in names])
    A = np.column_stack([trial["a"][n] for n in names])
    rep = cmp.rigid_card(names, across, X, A)
    rep = {"across_mm": {n: across[n] for n in names}, "across_from": source, **rep,
           "meaning": ("Targets on one rigid card. Differences between them that a rigid card's "
                       "motion (shift plus turning) cannot make are measurement error; this is a lower "
                       "bound, because errors common to all targets cancel here.")}
    t = trial["t_s"]
    lines = [f"Rigid card check, {', '.join(names)} (across the axis from {source}):",
             "  pair                  apart (mm)  RMS diff  peak diff  corr   (m/s2)"]
    for p in rep["pairs"]:
        if p["rms_diff_m_s2"] is None:
            lines.append(f"  {p['pair'][0]:>8}-{p['pair'][1]:<10}  {p['distance_mm']:8.1f}   too few frames")
        else:
            lines.append(f"  {p['pair'][0]:>8}-{p['pair'][1]:<10}  {p['distance_mm']:8.1f}  {p['rms_diff_m_s2']:8.4f}"
                         f"  {p['peak_abs_diff_m_s2']:8.3f}  {p['correlation']:+.3f}")
    dv = rep["diff_vs_distance"]
    if dv:
        lines.append(f"  RMS difference grows {dv['rms_diff_per_100_mm_m_s2']:.4f} m/s2 per 100 mm apart "
                     f"(at 0 mm: {dv['rms_diff_at_0_mm_m_s2']:+.4f}; correlation {_fmt(dv['correlation'], '+.3f')})")
    rot = rep["rotation"]
    if rot and "residual_rms_all_m_s2" in rot:
        lines += [f"  peak |a|: " + ", ".join(f"{n} {_fmt(v, '.3f')}" for n, v in rep["peak_abs_m_s2"].items()),
                  f"  card turned {rot.get('angle_deg_min', float('nan')):+.2f} to "
                  f"{rot.get('angle_deg_max', float('nan')):+.2f} deg; peak angular acceleration "
                  f"{rot['angular_accel_peak_rad_s2']:.2f} rad/s2",
                  f"  turning explains {_fmt(rot['share_of_differences_explained'], '.1%')} of the differences "
                  "between targets",
                  f"  left after shift + turning (frames with all targets: {rot['frames']}): RMS "
                  f"{rot['residual_rms_all_m_s2']:.4f}, peak {rot['residual_peak_abs_m_s2']:.3f} m/s2; "
                  f"error estimate per target {rot['error_estimate_m_s2']:.4f} m/s2 (lower bound)",
                  f"  while moving (|a| > {cmp.MOVING_M_S2:g} m/s2, {rot['frames_moving']} frames): RMS "
                  f"{_fmt(rot['residual_rms_moving_m_s2'], '.4f')} m/s2"]
    else:
        lines.append(f"  no rotation fit: {rep['reason']}")

    def draw(path):
        centre, alpha, res = cmp.rigid_series(names, across, A)
        draw_panels(path, f"{trial['trial_id']}: targets on one card", [
            ("acceleration (m/s2)", [(n, t, A[:, k], COLORS[k % len(COLORS)]) for k, n in enumerate(names)]),
            ("card centre acceleration (m/s2)", [("centre", t, centre, COLORS[4])]),
            ("angular acceleration of the card (rad/s2)", [("turning", t, alpha, COLORS[5])]),
            ("left after shift + turning (m/s2)",
             [(n, t, res[:, k], COLORS[k % len(COLORS)]) for k, n in enumerate(names)])])
    return rep, lines, draw


def _fmt(v, f):
    return "n/a" if v is None else format(v, f)


def _clean(o):
    """JSON-ready: numpy numbers to float, NaN/inf to None."""
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return float(o) if math.isfinite(o) else None
    if isinstance(o, np.integer):
        return int(o)
    return o


def write_report(out_dir, trial, mode, rep):
    path = Path(out_dir) / "compare_report.json"
    data = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data.update(trial_id=trial["trial_id"], validated=False, note=NOTE)
    data[mode] = _clean(rep)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="")
    return path


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="mode", required=True)

    def common(sp, reference=False):
        sp.add_argument("trial", help="trial folder (with measurements.jsonl and metadata.json)")
        if reference:
            sp.add_argument("reference", help="reference file")
        sp.add_argument("--target", default="BASE", help="target to compare (default BASE)")
        sp.add_argument("--out", help="folder for compare_report.json and the plot (default: the trial folder)")
        sp.add_argument("--no-plot", action="store_true")

    s = sub.add_parser("sine", help="crank: fit a sine to the position, compare A(2 pi f)^2 with the acceleration")
    common(s)
    s.add_argument("--start", type=float, help="segment start (s, trial time); default: found from the motion")
    s.add_argument("--end", type=float, help="segment end (s, trial time)")
    s.add_argument("--crank-hz", type=float, help="crank frequency as set")
    s.add_argument("--crank-mm", type=float, help="crank amplitude as set (pin hole), mm")

    for name, what in (("accel", "acceleration: phyphox CSV or Module 2 NDJSON"),
                       ("position", "position: CSV with time and x_mm (e.g. the Module 1 encoder)")):
        r = sub.add_parser(name, help=f"compare with a reference {what}")
        common(r, reference=True)
        r.add_argument("--column", help="reference column (CSV), default chosen from the header")
        r.add_argument("--sign", type=float, default=1.0, choices=(1.0, -1.0),
                       help="-1 if the reference's X points the other way")
        r.add_argument("--ref-offset-s", type=float, default=0.0,
                       help="added to the reference's times before the search (rough clock offset)")
        r.add_argument("--max-lag-s", type=float, default=2.0, help="search the shift within +- this (s)")
        r.add_argument("--m3-time", choices=("t_ms", "source_t_ms", "capture_unix_ms"), default="t_ms",
                       help="camera time: t_ms (from the zero, default), source_t_ms (time in the video "
                            "or since the camera opened), capture_unix_ms (live trials, Unix time)")
        if name == "accel":
            r.add_argument("--sensor", help="Module 2 sensor id (default: the target's name)")
            r.add_argument("--no-smooth", action="store_true",
                           help="do not smooth the reference with the camera's window first")

    g = sub.add_parser("rigid", help="targets on one rigid card: how alike their accelerations are")
    g.add_argument("trial")
    g.add_argument("--targets", help="comma-separated, default all")
    g.add_argument("--video", help="the trial's video, to measure where the targets sit (default: from metadata)")
    g.add_argument("--across-mm", help="NAME=mm,... position across the axis instead of measuring it")
    g.add_argument("--out")
    g.add_argument("--no-plot", action="store_true")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        trial = load_trial(args.trial)
        if getattr(args, "target", None) and args.mode != "rigid" and args.target not in trial["names"]:
            raise InputError(f"--target {args.target}: not in this trial ({trial['names']}).")
        if args.mode == "sine":
            rep, lines, draw = mode_sine(trial, args)
        elif args.mode == "rigid":
            rep, lines, draw = mode_rigid(trial, args)
        else:
            rep, lines, draw = mode_reference(trial, args, args.mode)
    except InputError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else trial["folder"]
    out.mkdir(parents=True, exist_ok=True)
    print("\n".join(lines))
    path = write_report(out, trial, args.mode, rep)
    print(f"Saved {path}")
    if draw and not args.no_plot:
        png = out / f"compare_{args.mode}.png"
        draw(png)
        print(f"Saved {png}")
    print("Demonstration output: camera acceleration, not an accelerometer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
