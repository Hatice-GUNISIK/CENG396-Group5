"""Strata Module 3: process a whole recording session in one command.

    python session.py session.json                 every trial in the manifest
    python session.py session.json --only crank_2hz,still
    python session.py session.json --dry-run       check the manifest and show the steps, run nothing

The manifest (see session_template.json) lists the session's trials: the video (or a live trial's raw
recording), what kind of test it was, the reference distance D, the crank's frequency and amplitude, and
any reference files (phyphox, Module 2, an encoder). For every trial it runs, in this order:

    check_video.py  ->  track.py  ->  plot.py  ->  compare.py (sine / reference / rigid, as asked)

and writes one session_report.md (plus session_results.json) with a table of the valid share, peak and
RMS acceleration, main frequency, comparison results and warnings. A trial that fails does not stop the
others. A capture check that says "not suitable" is reported but does not stop the trial.

Everything goes to --out (default trials/<session>_<date-time>/): one trial folder per trial, logs/ with
each trial's full output and capture check, and the two report files. Paths in the manifest are relative
to the manifest's own folder. Keys starting with "_" are comments and are ignored.
Demonstration output: the acceleration is calculated from the camera, it is not an accelerometer.
"""
import argparse
import contextlib
import datetime
import io
import json
import math
import platform
import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np

import check_video
import compare
import plot
import track
from core import SetupError

HERE = Path(__file__).resolve().parent
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
TOP_KEYS = {"session", "defaults", "trials"}
TRIAL_KEYS = {"id", "video", "live_trial", "timestamps", "assume_fps", "test", "ref_mm", "mm_per_px", "zero_at",
              "config", "calibration", "check", "save_video", "target", "crank_hz", "crank_mm", "sine", "rigid",
              "across_mm", "references", "notes"}
DEFAULT_KEYS = TRIAL_KEYS - {"id", "video", "live_trial", "timestamps", "references", "notes"}
REFERENCE_KEYS = {"kind", "file", "column", "sign", "sensor", "max_lag_s", "ref_offset_s", "m3_time", "target",
                  "no_smooth"}
M3_TIMES = ("t_ms", "source_t_ms", "capture_unix_ms")
NOTE = ("Demonstration output: acceleration calculated from the camera, not an accelerometer. "
        "Nothing here has been validated against a reference unless a comparison says so.")


class ManifestError(SetupError):
    pass


# ---------------------------------------------------------------- manifest

def _keys(d, allowed, where):
    if not isinstance(d, dict):
        raise ManifestError(f"{where}: must be an object {{...}}.")
    clean = {k: v for k, v in d.items() if not str(k).startswith("_")}
    unknown = sorted(set(clean) - allowed)
    if unknown:
        raise ManifestError(f"{where}: unknown key(s) {', '.join(unknown)}. Allowed: {', '.join(sorted(allowed))}.")
    return clean


def _number(v, where, positive=True, allow_zero=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ManifestError(f"{where}: must be a number, got {v!r}.")
    if positive and (v < 0 or (v == 0 and not allow_zero)):
        raise ManifestError(f"{where}: must be {'zero or more' if allow_zero else 'positive'}, got {v!r}.")
    return float(v)


def _bool(v, where):
    if not isinstance(v, bool):
        raise ManifestError(f"{where}: must be true or false, got {v!r}.")
    return v


def _text(v, where):
    if not isinstance(v, str) or not v.strip():
        raise ManifestError(f"{where}: must be a non-empty text, got {v!r}.")
    return v


def _path(v, base, where):
    p = Path(_text(v, where))
    return p if p.is_absolute() else base / p


def _across(v, where):
    """across_mm as compare.py's --across-mm text, from "NAME=mm,..." or {"NAME": mm}."""
    if isinstance(v, dict):
        return ",".join(f"{k}={_number(x, f'{where}.{k}', positive=False):g}" for k, x in v.items())
    return _text(v, where)


def _reference(r, base, where):
    r = _keys(r, REFERENCE_KEYS, where)
    kind = r.get("kind")
    if kind not in ("accel", "position"):
        raise ManifestError(f'{where}.kind: "accel" (phyphox CSV or Module 2 NDJSON) or "position" '
                            f"(time + x_mm CSV), got {kind!r}.")
    if "file" not in r:
        raise ManifestError(f"{where}: give the reference file.")
    out = {"kind": kind, "file": _path(r["file"], base, f"{where}.file"), "column": None, "sign": 1.0,
           "sensor": None, "max_lag_s": 2.0, "ref_offset_s": 0.0, "m3_time": "t_ms", "target": None,
           "no_smooth": False}
    if "column" in r:
        out["column"] = _text(r["column"], f"{where}.column")
    if "sign" in r:
        if r["sign"] not in (1, -1) or isinstance(r["sign"], bool):
            raise ManifestError(f"{where}.sign: 1 or -1, got {r['sign']!r}.")
        out["sign"] = float(r["sign"])
    if "max_lag_s" in r:
        out["max_lag_s"] = _number(r["max_lag_s"], f"{where}.max_lag_s")
    if "ref_offset_s" in r:
        out["ref_offset_s"] = _number(r["ref_offset_s"], f"{where}.ref_offset_s", positive=False)
    if "m3_time" in r:
        if r["m3_time"] not in M3_TIMES:
            raise ManifestError(f"{where}.m3_time: one of {', '.join(M3_TIMES)}, got {r['m3_time']!r}.")
        out["m3_time"] = r["m3_time"]
    if "target" in r:
        out["target"] = _text(r["target"], f"{where}.target")
    for key in ("sensor", "no_smooth"):
        if key in r and kind != "accel":
            raise ManifestError(f"{where}.{key}: only for an accel reference.")
    if "sensor" in r:
        out["sensor"] = _text(r["sensor"], f"{where}.sensor")
    if "no_smooth" in r:
        out["no_smooth"] = _bool(r["no_smooth"], f"{where}.no_smooth")
    return out


def _trial(raw, defaults, base, k):
    where = f"trials[{k}]"
    raw = _keys(raw, TRIAL_KEYS, where)
    tid = raw.get("id")
    if not isinstance(tid, str) or not ID_PATTERN.match(tid):
        raise ManifestError(f"{where}.id: letters, digits, '_', '-' and '.' only (it becomes a folder name), "
                            f"got {tid!r}.")
    where = f"trial {tid}"
    t = {**defaults, **raw}
    out = {"id": tid, "test": "", "video": None, "timestamps": None, "assume_fps": None, "ref_mm": None,
           "mm_per_px": None, "zero_at": None, "config": None, "calibration": None, "check": True,
           "save_video": False, "target": "BASE", "crank_hz": None, "crank_mm": None, "sine": False,
           "rigid": False, "across_mm": None, "references": [], "notes": ""}
    if ("video" in raw) == ("live_trial" in raw):
        raise ManifestError(f'{where}: give "video" (a recording) or "live_trial" (a live trial folder '
                            "with raw.avi and raw_timestamps.csv), one of them.")
    if "video" in raw:
        out["video"] = _path(raw["video"], base, f"{where}.video")
        if "timestamps" in raw:
            out["timestamps"] = _path(raw["timestamps"], base, f"{where}.timestamps")
    else:
        if "timestamps" in raw:
            raise ManifestError(f'{where}: "live_trial" already gives the timestamps.')
        folder = _path(raw["live_trial"], base, f"{where}.live_trial")
        out["video"], out["timestamps"] = folder / "raw.avi", folder / "raw_timestamps.csv"
    for key in ("test", "notes"):
        if key in t:
            if not isinstance(t[key], str):
                raise ManifestError(f"{where}.{key}: must be text, got {t[key]!r}.")
            out[key] = t[key]
    for key in ("assume_fps", "ref_mm", "mm_per_px", "crank_hz", "crank_mm"):
        if t.get(key) is not None:
            out[key] = _number(t[key], f"{where}.{key}")
    if out["assume_fps"] is not None and out["timestamps"] is not None:
        raise ManifestError(f"{where}: assume_fps and timestamps cannot both be used.")
    if (out["ref_mm"] is None) == (out["mm_per_px"] is None):
        raise ManifestError(f"{where}: give the scale, ref_mm (the measured distance D between the reference "
                            "marker centres) or mm_per_px, one of them (in the trial or in defaults).")
    if t.get("zero_at") is None:
        raise ManifestError(f"{where}: give zero_at, the time (s) of a still moment to take the zero from.")
    out["zero_at"] = _number(t["zero_at"], f"{where}.zero_at", allow_zero=True)
    for key in ("config", "calibration"):
        if t.get(key) is not None:
            out[key] = _path(t[key], base, f"{where}.{key}")
    for key in ("check", "save_video", "sine", "rigid"):
        if key in t:
            out[key] = _bool(t[key], f"{where}.{key}")
    if "target" in t:
        out["target"] = _text(t["target"], f"{where}.target")
    if t.get("across_mm") is not None:
        out["across_mm"] = _across(t["across_mm"], f"{where}.across_mm")
    refs = raw.get("references", [])
    if not isinstance(refs, list):
        raise ManifestError(f"{where}.references: must be a list [...].")
    out["references"] = [_reference(r, base, f"{where}.references[{i}]") for i, r in enumerate(refs)]
    return out


def load_manifest(path):
    """Read and check a session manifest. Raises ManifestError with what is wrong and where."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ManifestError(f"{path}: not found.")
    except ValueError as e:
        raise ManifestError(f"{path}: not valid JSON ({e}).")
    data = _keys(data, TOP_KEYS, path.name)
    base = path.resolve().parent
    defaults = _keys(data.get("defaults", {}), DEFAULT_KEYS, "defaults")
    trials = data.get("trials")
    if not isinstance(trials, list) or not trials:
        raise ManifestError(f'{path.name}: "trials" must be a non-empty list.')
    out = [_trial(r, defaults, base, k) for k, r in enumerate(trials)]
    seen = set()
    for t in out:
        if t["id"].lower() in seen:     # folder names: case does not separate them on macOS/Windows
            raise ManifestError(f"trial {t['id']}: the same id is used twice.")
        seen.add(t["id"].lower())
    name = data.get("session", path.stem)
    if not isinstance(name, str) or not ID_PATTERN.match(name):
        raise ManifestError(f'session: letters, digits, "_", "-" and "." only, got {name!r}.')
    return {"session": name, "manifest": path.resolve(), "trials": out}


# ---------------------------------------------------------------- steps

def steps_for(trial, out_dir):
    """The commands for one trial, in order: [{"name", "tool", "argv", ...}]."""
    out_dir = Path(out_dir)
    folder = out_dir / trial["id"]
    steps = []
    if trial["check"]:
        argv = [str(trial["video"]), "--json", str(out_dir / "logs" / f"{trial['id']}_check.json")]
        if trial["config"]:
            argv += ["--config", str(trial["config"])]
        if trial["assume_fps"]:
            argv += ["--assume-fps", f"{trial['assume_fps']:g}"]
        steps.append({"name": "check", "tool": "check_video", "argv": argv})
    argv = [str(trial["video"]), "--zero-at", f"{trial['zero_at']:g}", "--no-window",
            "--out", str(out_dir), "--trial-id", trial["id"]]
    argv += ["--ref-mm", f"{trial['ref_mm']:g}"] if trial["ref_mm"] else ["--mm-per-px", f"{trial['mm_per_px']:g}"]
    for key, flag in (("timestamps", "--timestamps"), ("config", "--config"), ("calibration", "--calibration")):
        if trial[key]:
            argv += [flag, str(trial[key])]
    if trial["assume_fps"]:
        argv += ["--assume-fps", f"{trial['assume_fps']:g}"]
    if trial["save_video"]:
        argv.append("--save-video")
    steps.append({"name": "track", "tool": "track", "argv": argv})
    steps.append({"name": "plot", "tool": "plot", "argv": [str(folder)]})
    if trial["sine"] or trial["crank_hz"] is not None:
        argv = ["sine", str(folder), "--target", trial["target"]]
        if trial["crank_hz"] is not None:
            argv += ["--crank-hz", f"{trial['crank_hz']:g}"]
        if trial["crank_mm"] is not None:
            argv += ["--crank-mm", f"{trial['crank_mm']:g}"]
        steps.append({"name": "compare sine", "tool": "compare", "argv": argv,
                      "report": folder / "compare_report.json", "section": "sine"})
    for k, r in enumerate(trial["references"], 1):
        where = folder / f"reference_{k}"   # one folder each, so two references of a kind keep both results
        argv = [r["kind"], str(folder), str(r["file"]), "--target", r["target"] or trial["target"],
                "--out", str(where), "--sign", f"{r['sign']:g}", "--max-lag-s", f"{r['max_lag_s']:g}",
                "--ref-offset-s", f"{r['ref_offset_s']:g}", "--m3-time", r["m3_time"]]
        if r["column"]:
            argv += ["--column", r["column"]]
        if r["sensor"]:
            argv += ["--sensor", r["sensor"]]
        if r["no_smooth"]:
            argv.append("--no-smooth")
        steps.append({"name": f"compare {r['kind']} ({r['file'].name})", "tool": "compare", "argv": argv,
                      "report": where / "compare_report.json", "section": r["kind"]})
    if trial["rigid"]:
        argv = ["rigid", str(folder)]
        if trial["across_mm"]:
            argv += ["--across-mm", trial["across_mm"]]
        steps.append({"name": "compare rigid", "tool": "compare", "argv": argv,
                      "report": folder / "compare_report.json", "section": "rigid"})
    return steps


TOOLS = {"check_video": check_video.main, "track": track.main, "plot": plot.main, "compare": compare.main}


def _problem_lines(text):
    return [ln.strip() for ln in text.splitlines() if ln.strip().startswith(("STOPPED:", "ERROR:"))]


def run_step(step, log):
    """Run one step in this process; its output goes to log. Returns (ok, seconds, error or None)."""
    buf = io.StringIO()
    start = time.monotonic()
    error = None
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = TOOLS[step["tool"]](step["argv"])
        # check_video: 0 suitable, 2 not suitable (both are a result), 1 could not check
        ok = code in (None, 0) or (step["tool"] == "check_video" and code == 2)
        if not ok:
            error = (_problem_lines(buf.getvalue()) or [f"exit code {code}"])[-1]
    except KeyboardInterrupt:
        raise
    except SystemExit as e:              # argparse refuses an option
        ok, error = False, (_problem_lines(buf.getvalue()) or [f"stopped (exit code {e.code})"])[-1]
    except Exception as e:               # one bad trial must not stop the session
        ok, error = False, f"{type(e).__name__}: {e}"
    seconds = time.monotonic() - start
    log.write(f"$ {step['tool']} {' '.join(step['argv'])}\n{buf.getvalue()}")
    log.write(f"-> {'ok' if ok else 'FAILED: ' + error} ({seconds:.1f} s)\n\n")
    log.flush()
    return ok, seconds, error


def run_trial(trial, out_dir, say=print):
    """Every step of one trial. A failed check, track or plot skips the steps that need its output."""
    out_dir = Path(out_dir)
    steps = steps_for(trial, out_dir)
    result = {"id": trial["id"], "steps": [], "folder": out_dir / trial["id"]}
    with open(out_dir / "logs" / f"{trial['id']}.log", "w", encoding="utf-8", newline="") as log:
        missing = [str(p) for p in (trial["video"], trial["timestamps"]) if p is not None and not p.is_file()]
        if missing:
            error = f"file not found: {', '.join(missing)}"
            log.write(error + "\n")
            say(f"  FAILED: {error}")
            result["steps"] = [{"name": s["name"], "ok": False, "seconds": 0.0,
                                "error": error if k == 0 else "not run"} for k, s in enumerate(steps)]
            return result
        blocked = None
        for step in steps:
            if blocked and step["name"] != "check":
                result["steps"].append({"name": step["name"], "ok": False, "seconds": 0.0,
                                        "error": f"not run ({blocked} failed)"})
                continue
            say(f"  {step['name']} ...", end="", flush=True)
            ok, seconds, error = run_step(step, log)
            say(f" {'ok' if ok else 'FAILED: ' + error} ({seconds:.1f} s)")
            entry = {"name": step["name"], "ok": ok, "seconds": round(seconds, 1), "error": error}
            if "report" in step:
                entry.update(report=str(step["report"]), section=step["section"])
            result["steps"].append(entry)
            if not ok and step["name"] == "track":     # plot and compare need the trial folder
                blocked = "track"
    return result


# ---------------------------------------------------------------- results

def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _share(valid, invalid):
    n = (valid or 0) + (invalid or 0)
    return valid / n if n else None


def collect(trial, result, out_dir):
    """What the report shows for one trial, from the files the tools wrote (missing pieces are None)."""
    out_dir = Path(out_dir)
    folder = result["folder"]
    row = {"id": trial["id"], "test": trial["test"], "video": str(trial["video"]), "notes": trial["notes"],
           "ref_mm": trial["ref_mm"], "mm_per_px": trial["mm_per_px"], "crank_hz": trial["crank_hz"],
           "crank_mm": trial["crank_mm"], "target": trial["target"],
           "calibration": str(trial["calibration"]) if trial["calibration"] else None,
           "steps": result["steps"], "ok": all(s["ok"] for s in result["steps"]),
           "check": None, "frames": None, "stop_reason": None, "targets": {}, "comparisons": [], "warnings": [],
           "files": {}}
    check = _read_json(out_dir / "logs" / f"{trial['id']}_check.json") if trial["check"] else None
    if check:
        row["check"] = {"suitable": check.get("suitable"), "problems": check.get("problems", []),
                        "acceleration_usable": {n: s.get("acceleration_usable")
                                                for n, s in check.get("targets", {}).items()}}
    summary, meta = _read_json(folder / "summary.json"), _read_json(folder / "metadata.json")
    if summary:
        row["frames"], row["stop_reason"] = summary.get("frames_measured"), summary.get("stop_reason")
        for name, s in summary.get("targets", {}).items():
            a, d = s.get("accel", {}), s.get("dominant_frequency") or {}
            row["targets"][name] = {
                "position_valid": _share(s.get("valid"), s.get("invalid")),
                "accel_valid": _share(a.get("valid"), a.get("invalid")),
                "peak_abs_m_s2": a.get("peak_abs_m_s2"), "rms_m_s2": a.get("rms_m_s2"),
                "range_mm": (None if s.get("min_mm") is None or s.get("max_mm") is None
                             else s["max_mm"] - s["min_mm"]),
                "main_hz": d.get("hz"), "main_amplitude_mm": d.get("amplitude_mm"),
                "main_reason": d.get("reason")}
    warnings = list((meta or {}).get("warnings", [])) + list((summary or {}).get("warnings", []))
    for s in result["steps"]:
        if "report" not in s:
            continue
        rep = (_read_json(s["report"]) or {}).get(s["section"])
        png = Path(s["report"]).parent / f"compare_{s['section']}.png"
        entry = {"mode": s["section"], "step": s["name"], "ok": s["ok"], "result": rep,
                 "report": _rel(s["report"], out_dir), "plot": _rel(png, out_dir) if png.is_file() else None}
        row["comparisons"].append(entry)
        if rep:
            warnings += list(rep.get("warnings", []))
            if rep.get("warning_lag"):
                warnings.append(rep["warning_lag"])
    row["warnings"] = list(dict.fromkeys(warnings))
    for f in ("plot.png", "plot_displacement.png", "summary.json", "measurements.csv", "annotated.mp4"):
        if (folder / f).is_file():
            row["files"][f] = _rel(folder / f, out_dir)
    return row


def _rel(path, out_dir):
    try:
        return Path(path).resolve().relative_to(Path(out_dir).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


# ---------------------------------------------------------------- report

def fmt(v, spec, suffix=""):
    """A number for the report; a missing (None) value is "n/a", never 0."""
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "n/a"
    return format(v, spec) + suffix


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def compare_text(c):
    """One line for a comparison result."""
    r = c["result"]
    if not c["ok"] or r is None:
        return f"{c['mode']}: failed"
    if r.get("reason") not in (None, "ok"):
        return f"{c['mode']}: no result ({r['reason']})"
    if c["mode"] == "sine":
        text = (f"sine {fmt(r.get('hz'), '.3f')} Hz, {fmt(r.get('amplitude_mm'), '.2f')} mm: ratio "
                f"{fmt(r.get('ratio'), '.3f')}")
        if r.get("ratio_after_filter_gain") is not None:
            text += f" (after window gain {fmt(r['ratio_after_filter_gain'], '.3f')})"
        text += f", phase {fmt(r.get('phase_error_deg'), '+.1f')} deg"
        if r.get("nominal"):
            text += f", camera / crank as set {fmt(r['nominal'].get('camera_over_nominal'), '.3f')}"
        return text
    if c["mode"] in ("accel", "position"):
        unit = "m/s2" if c["mode"] == "accel" else "mm"
        lag = r.get("lag_s")
        return (f"{c['mode']} vs {r.get('reference', 'reference')}: shift "
                f"{fmt(None if lag is None else lag * 1000, '+.1f')} ms, gain {fmt(r.get('gain'), '.3f')}, "
                f"r {fmt(r.get('correlation'), '+.3f')}, RMS error {fmt(r.get('rms_error'), '.4g')} {unit} "
                f"({fmt(r.get('rms_error_after_gain'), '.4g')} after gain)")
    if c["mode"] == "rigid":
        rot = r.get("rotation") or {}
        return (f"rigid card: left after shift + turning {fmt(rot.get('residual_rms_all_m_s2'), '.4f')} m/s2 RMS "
                f"(moving {fmt(rot.get('residual_rms_moving_m_s2'), '.4f')}), turning explains "
                f"{fmt(rot.get('share_of_differences_explained'), '.1%')}")
    return c["mode"]


def _status(row):
    failed = [s for s in row["steps"] if not s["ok"] and not str(s["error"]).startswith("not run")]
    if not failed:
        return "ok"
    return "; ".join(f"{s['name']} failed" for s in failed)


def _check_text(row):
    c = row["check"]
    if c is None:
        return "not checked" if not any(s["name"] == "check" for s in row["steps"]) else "n/a"
    return "suitable" if c["suitable"] else "NOT suitable"


def render_report(session, rows, started, seconds):
    ok = sum(r["ok"] for r in rows)
    lines = [f"# Module 3 session report: {session['session']}", "",
             f"- Manifest: `{session['manifest']}`",
             f"- Processed: {started:%Y-%m-%d %H:%M} on {platform.system()} {platform.release()}, Python "
             f"{platform.python_version()}, OpenCV {cv2.__version__}, {seconds:.0f} s",
             f"- Trials: {len(rows)}, {ok} without a failed step, {len(rows) - ok} with one",
             f"- {NOTE}", "",
             "## Summary", "",
             "Valid = share of measured frames with a valid value (invalid values are null, never 0). "
             "Peak and RMS are over the valid acceleration values. Main frequency = the target's dominant "
             "motion frequency over its longest valid stretch.", "",
             "| Trial | Test | D (mm) | Crank | Capture check | Target | Position valid | Acceleration valid "
             "| Peak \\|a\\| (m/s²) | RMS (m/s²) | Main freq. (Hz) | Comparisons | Warnings | Status |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        t = r["targets"].get(r["target"], {})
        crank = "—" if r["crank_hz"] is None else f"{r['crank_hz']:g} Hz" + (
            "" if r["crank_mm"] is None else f", ±{r['crank_mm']:g} mm")
        scale = fmt(r["ref_mm"], "g") if r["ref_mm"] is not None else f"{r['mm_per_px']:g} mm/px"
        comps = "<br>".join(_cell(compare_text(c)) for c in r["comparisons"]) or "—"
        lines.append("| " + " | ".join(_cell(x) for x in (
            r["id"], r["test"] or "—", scale, crank, _check_text(r), r["target"],
            fmt(t.get("position_valid"), ".1%"), fmt(t.get("accel_valid"), ".1%"),
            fmt(t.get("peak_abs_m_s2"), ".3f"), fmt(t.get("rms_m_s2"), ".3f"), fmt(t.get("main_hz"), ".3f"))) +
            f" | {comps} | {len(r['warnings'])} | {_cell(_status(r))} |")
    for r in rows:
        lines += ["", f"## {r['id']}", ""]
        info = [f"Test: {r['test'] or '—'}", f"video: `{r['video']}`"]
        if r["calibration"]:
            info.append(f"lens calibration: `{r['calibration']}`")
        if r["frames"] is not None:
            info.append(f"{r['frames']} frames measured, stop: {r['stop_reason']}")
        lines.append("; ".join(info) + ".")
        if r["notes"]:
            lines += ["", f"Notes: {r['notes']}"]
        lines += ["", "Steps: " + ", ".join(
            f"{s['name']} " + ("ok" if s["ok"] else f"**{s['error']}**") + (f" ({s['seconds']:g} s)"
                                                                            if s["seconds"] else "")
            for s in r["steps"]) + "."]
        if r["check"] is not None:
            c = r["check"]
            usable = ", ".join(f"{n} {fmt(v, '.0%')}" for n, v in c["acceleration_usable"].items())
            lines += ["", f"Capture check: **{_check_text(r)}**; acceleration possible: {usable}."]
            lines += [f"- {p}" for p in c["problems"]]
        if r["targets"]:
            lines += ["", "| Target | Position valid | Range (mm) | Acceleration valid | Peak \\|a\\| (m/s²) "
                          "| RMS (m/s²) | Main freq. (Hz) | Amplitude (mm) |",
                      "|---|---|---|---|---|---|---|---|"]
            for n, t in r["targets"].items():
                hz = fmt(t["main_hz"], ".3f") if t["main_hz"] is not None else f"n/a ({t['main_reason']})"
                lines.append(f"| {n} | {fmt(t['position_valid'], '.1%')} | {fmt(t['range_mm'], '.2f')} | "
                             f"{fmt(t['accel_valid'], '.1%')} | {fmt(t['peak_abs_m_s2'], '.3f')} | "
                             f"{fmt(t['rms_m_s2'], '.3f')} | {_cell(hz)} | {fmt(t['main_amplitude_mm'], '.2f')} |")
        if r["comparisons"]:
            lines += [""] + [f"- {compare_text(c)} (`{c['report']}`" + (f", [plot]({c['plot']})" if c.get("plot")
                                                                       else "") + ")" for c in r["comparisons"]]
        if r["warnings"]:
            lines += ["", "Warnings:"] + [f"- {w}" for w in r["warnings"]]
        if r["files"]:
            lines += ["", "Files: " + ", ".join(f"[{n}]({p})" for n, p in r["files"].items())
                      + f", [log](logs/{r['id']}.log)"]
    return "\n".join(lines) + "\n"


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, Path):
        return str(o)
    if isinstance(o, (np.floating, float)):
        return float(o) if math.isfinite(o) else None
    if isinstance(o, np.integer):
        return int(o)
    return o


# ---------------------------------------------------------------- command

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("manifest", help="session manifest (JSON), see session_template.json")
    p.add_argument("--out", help="output folder (default: trials/<session>_<date-time>)")
    p.add_argument("--stamp", default=None, help='suffix for the default output folder (default: date-time; "" for none)')
    p.add_argument("--only", help="comma-separated trial ids to run (default: all)")
    p.add_argument("--no-check", action="store_true", help="skip the capture check of every trial (faster)")
    p.add_argument("--dry-run", action="store_true", help="check the manifest and print the steps; run nothing")
    args = p.parse_args(argv)
    try:
        session = load_manifest(args.manifest)
        trials = session["trials"]
        if args.only:
            wanted = [w.strip() for w in args.only.split(",") if w.strip()]
            unknown = [w for w in wanted if w not in {t["id"] for t in trials}]
            if unknown or not wanted:
                raise ManifestError(f"--only: no trial called {', '.join(unknown) or '(nothing given)'}.")
            trials = [t for t in trials if t["id"] in wanted]
        if args.no_check:
            trials = [{**t, "check": False} for t in trials]
        started = datetime.datetime.now()
        stamp = started.strftime("%Y%m%d_%H%M%S") if args.stamp is None else args.stamp
        out = Path(args.out) if args.out else Path("trials") / (f"{session['session']}_{stamp}" if stamp
                                                                else session["session"])
        if args.dry_run:
            return dry_run(trials, out)
        clash = [t["id"] for t in trials if (out / t["id"]).exists()]
        if clash:
            raise ManifestError(f"{out} already has trial folders {', '.join(clash)}; give another --out.")
        (out / "logs").mkdir(parents=True, exist_ok=True)
    except SetupError as e:
        print("STOPPED:", e, file=sys.stderr)
        return 1

    print(f"Session {session['session']}: {len(trials)} trial(s) -> {out}")
    results, start, stopped = [], time.monotonic(), False
    for k, t in enumerate(trials, 1):
        print(f"\n=== [{k}/{len(trials)}] {t['id']}  ({t['test'] or 'no test type'}; {t['video']})")
        try:
            results.append((t, run_trial(t, out)))
        except KeyboardInterrupt:
            print("\nStopped with Ctrl+C; the report covers the trials finished so far.")
            stopped = True
            break
    rows = [collect(t, r, out) for t, r in results]
    for t in trials[len(results):]:
        rows.append(collect(t, {"id": t["id"], "folder": out / t["id"],
                                "steps": [{"name": "session", "ok": False, "seconds": 0.0,
                                           "error": "stopped before this trial (Ctrl+C)"}]}, out))
    seconds = time.monotonic() - start
    report = out / "session_report.md"
    report.write_text(render_report(session, rows, started, seconds), encoding="utf-8", newline="")
    results = _clean({"session": session["session"], "manifest": session["manifest"],
                      "processed": started.isoformat(timespec="seconds"), "note": NOTE, "trials": rows})
    text = json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    (out / "session_results.json").write_text(text, encoding="utf-8", newline="")
    bad = [r["id"] for r in rows if not r["ok"]]
    print(f"\nFinished in {seconds:.0f} s: {len(rows) - len(bad)} trial(s) without a failed step"
          + (f", {len(bad)} with one: {', '.join(bad)}" if bad else "") + ".")
    print(f"  {report}")
    print(f"  {out / 'session_results.json'}")
    return 1 if bad or stopped else 0


def dry_run(trials, out):
    """Print what would run; 1 if a video, timestamps or reference file is missing."""
    missing = 0
    print(f"Manifest is valid: {len(trials)} trial(s). Would write to {out}.")
    for t in trials:
        print(f"\n{t['id']} ({t['test'] or 'no test type'})")
        files = [t["video"], t["timestamps"], t["config"], t["calibration"]] + [r["file"] for r in t["references"]]
        for f in files:
            if f is not None and not f.is_file():
                print(f"  MISSING: {f}")
                missing += 1
        for s in steps_for(t, out):
            print(f"  {s['name']}: {s['tool']}.py {' '.join(s['argv'])}")
    print(f"\n{missing} file(s) missing." if missing else "\nAll files found.")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
