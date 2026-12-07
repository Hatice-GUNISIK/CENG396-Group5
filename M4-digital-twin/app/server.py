"""Local dashboard server (F19).

Python standard library only: no npm install, no pip install, no internet. The
demonstration laptop needs nothing but Python 3.10+.

Live updates are pushed over Server-Sent Events. The transport is deliberately
replaceable: a future WebSocket or TCP adapter can reuse the same normalized
payloads without touching the pipeline.

This server never issues a motor or safety command. The control badge shows the
state the configured source reports, read-only.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .ab import ab_comparison
from .compare import compare_trials
from .pipeline import Pipeline
from .recorder import RecorderError, export_trial
from .records import RecordError

WEB_ROOT = Path(__file__).resolve().parent / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
MAX_BODY_BYTES = 64 * 1024


def _trial_summaries(root: Path):
    summaries = []
    if not root.is_dir():
        return summaries
    for directory in sorted(root.iterdir()):
        summary_path = directory / "summary.json"
        if not summary_path.is_file():
            continue
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        summary["directory"] = str(directory)
        summaries.append(summary)
    return summaries


class Handler(BaseHTTPRequestHandler):
    server_version = "StrataM4/0.1"
    protocol_version = "HTTP/1.1"

    @property
    def pipeline(self) -> Pipeline:
        return self.server.pipeline

    def log_message(self, fmt, *args):
        if self.server.verbose:
            super().log_message(fmt, *args)

    # -- helpers -----------------------------------------------------------
    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, name, content_type):
        path = WEB_ROOT / name
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json({"error": f"missing asset {name}"}, status=404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = self.headers.get("Content-Length")
        if not length:
            return {}
        try:
            size = int(length)
        except ValueError:
            raise ValueError("bad Content-Length")
        if size < 0 or size > MAX_BODY_BYTES:
            raise ValueError("request body too large")
        raw = self.rfile.read(size)
        if not raw:
            return {}
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("request body must be a JSON object")
        return payload

    def _snapshot(self, cursor, ab_cursor=0):
        cursor, points = self.pipeline.points_since(cursor)
        ab_cursor, ab_points = self.pipeline.ab_since(ab_cursor)
        return cursor, ab_cursor, {
            "status": self.pipeline.status(),
            "state": self.pipeline.view_state(),
            "health": self.pipeline.health_snapshot(),
            "points": points,
            "ab_points": ab_points,
            "cursor": cursor,
            "server_ms": time.monotonic() * 1000.0,
        }

    # -- routes ------------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        route = parsed.path
        query = parse_qs(parsed.query)

        if route in STATIC:
            name, content_type = STATIC[route]
            self._send_static(name, content_type)
            return
        if route == "/api/status":
            self._send_json(self.pipeline.status())
            return
        if route == "/api/snapshot":
            cursor = int((query.get("cursor") or ["0"])[0] or 0)
            _, _, payload = self._snapshot(cursor)
            self._send_json(payload)
            return
        if route == "/api/metrics":
            quantity = (query.get("quantity") or [None])[0]
            self._send_json({"metrics": self.pipeline.metrics_snapshot(quantity=quantity)})
            return
        if route == "/api/trials":
            self._send_json({"trials": _trial_summaries(self.pipeline.config.trial_root_path())})
            return
        if route == "/api/ab":
            self._ab()
            return
        if route == "/api/replay-files":
            from .config import replay_files
            self._send_json({"files": replay_files()})
            return
        if route == "/api/records":
            self._send_json({"records": self.pipeline.records.list(),
                             "root": str(self.pipeline.records.root)})
            return
        if route == "/api/record/compare":
            record_id = (query.get("id") or [""])[0]
            try:
                acceptance = self.pipeline.config.acceptance
                self._send_json(self.pipeline.records.compare(
                    record_id, max_gap_ms=acceptance.max_analysis_gap_ms,
                    min_coverage=acceptance.min_coverage))
            except RecordError as exc:
                self._send_json({"error": str(exc)}, status=404)
            return
        if route == "/api/stream":
            self._stream()
            return
        self._send_json({"error": f"unknown route {route}"}, status=404)

    def do_POST(self):
        route = urlparse(self.path).path
        try:
            body = self._read_body()
        except (ValueError, UnicodeDecodeError) as exc:
            self._send_json({"error": str(exc)}, status=400)
            return
        try:
            if route.startswith("/api/record/"):
                self._record_action(route, body)
                return
            if route == "/api/trial/start":
                self._send_json(self.pipeline.start_trial(
                    trial_id=body.get("trial_id"), note=body.get("note")))
                return
            if route == "/api/trial/stop":
                self._send_json(self.pipeline.stop_trial(
                    stop_reason=body.get("reason") or "operator stop"))
                return
            if route == "/api/source":
                updates = {}
                if "source_mode" in body:
                    updates["source_mode"] = body["source_mode"]
                if "replay_path" in body:
                    updates["replay_path"] = body["replay_path"]
                if "replay_speed" in body:
                    updates["replay_speed"] = float(body["replay_speed"])
                if "simulated_control_on" in body:
                    updates["simulated_control_on"] = bool(body["simulated_control_on"])
                if "simulated_base_amplitude_mm" in body:
                    updates["simulated_base_amplitude_mm"] = float(body["simulated_base_amplitude_mm"])
                if "simulated_frequency_hz" in body:
                    updates["simulated_frequency_hz"] = float(body["simulated_frequency_hz"])
                if "mock_control_gain" in body:
                    updates["mock_control_gain"] = float(body["mock_control_gain"])
                if "mock_control_latency_ms" in body:
                    updates["mock_control_latency_ms"] = float(body["mock_control_latency_ms"])
                if "simulated_waveform" in body:
                    updates["simulated_waveform"] = str(body["simulated_waveform"])
                for switch in ("fault_marker_loss", "fault_reference_loss",
                               "fault_imu_dropout", "fault_imu_saturation",
                               "fault_duplicates", "fault_unmapped_imu_clock",
                               "fault_sensor_errors"):
                    if switch in body:
                        updates[switch] = bool(body[switch])
                if self.pipeline.recorder is not None:
                    self._send_json(
                        {"error": "stop the current trial before switching source"},
                        status=409)
                    return
                self.pipeline.restart(**updates)
                self._send_json(self.pipeline.status())
                return
            if route == "/api/reset":
                try:
                    self.pipeline.reset()
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=409)
                    return
                self._send_json(self.pipeline.status())
                return
            if route == "/api/playback":
                if "paused" not in body:
                    self._send_json({"error": "paused (true or false) is required"}, status=400)
                    return
                try:
                    state = self.pipeline.set_paused(bool(body["paused"]))
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=409)
                    return
                self._send_json(state)
                return
            if route == "/api/faults":
                switches = {k: v for k, v in body.items() if k.startswith("fault_")}
                result = self.pipeline.update_faults(**switches)
                result["faults"] = self.pipeline.config.build_faults().summary()
                self._send_json(result)
                return
            if route == "/api/export":
                directory = body.get("trial_directory")
                if not directory:
                    self._send_json({"error": "trial_directory is required"}, status=400)
                    return
                root = self.pipeline.config.trial_root_path().resolve()
                target = Path(directory).expanduser().resolve()
                if root not in target.parents and target != root:
                    self._send_json({"error": "trial_directory must be inside the trial root"},
                                    status=400)
                    return
                self._send_json(export_trial(target))
                return
            if route == "/api/compare":
                self._compare(body)
                return
        except RecorderError as exc:
            self._send_json({"error": str(exc)}, status=409)
            return
        except (ValueError, OSError) as exc:
            self._send_json({"error": str(exc)}, status=400)
            return
        self._send_json({"error": f"unknown route {route}"}, status=404)

    def _record_action(self, route, body):
        pipeline = self.pipeline
        try:
            if route == "/api/record/create":
                result = pipeline.create_record(name=body.get("name") or None)
            elif route == "/api/record/open":
                result = pipeline.open_record(str(body.get("id") or ""))
            elif route == "/api/record/run/start":
                result = pipeline.start_run(str(body.get("run") or ""))
            elif route == "/api/record/run/stop":
                result = pipeline.stop_run()
            elif route == "/api/record/close":
                pipeline.close_record()
                result = pipeline.records_state()
            elif route == "/api/record/load":
                result = pipeline.load_record(str(body.get("id") or ""), str(body.get("run") or "off"))
            elif route == "/api/record/unload":
                result = pipeline.unload_record()
            else:
                self._send_json({"error": f"unknown route {route}"}, status=404)
                return
        except (RecordError, RecorderError) as exc:
            self._send_json({"error": str(exc)}, status=409)
            return
        self._send_json(result)

    def _compare(self, body):
        root = self.pipeline.config.trial_root_path()
        summaries = {s["directory"]: s for s in _trial_summaries(root)}
        off_key, on_key = body.get("off_trial"), body.get("on_trial")
        if off_key not in summaries or on_key not in summaries:
            self._send_json({"error": "both off_trial and on_trial must be recorded trials"},
                            status=400)
            return
        comparison, context = compare_trials(
            summaries[off_key], summaries[on_key],
            channel=body.get("channel") or "FLOOR_3",
            metric_name=body.get("metric") or "peak_abs",
            near_zero=self.pipeline.config.acceptance.near_zero_baseline_mm,
        )
        self._send_json({"comparison": comparison.to_dict(), "base_context": context})

    def _ab(self):
        config = self.pipeline.config
        if config.source_mode != "simulated":
            self._send_json({"available": False,
                             "reason": "OFF/ON with identical input needs the mock simulation; "
                                       "a replayed or live trial cannot be re-run with the "
                                       "controller in the other state - record an OFF trial "
                                       "and an ON trial and compare them instead"})
            return
        key = (config.build_waveform().label, config.build_faults().summary(),
               config.mock_control_gain, config.mock_control_latency_ms,
               config.acceptance.max_analysis_gap_ms, config.acceptance.min_coverage)
        # Built first, then swapped in whole: two requests at once can never
        # see a key without its value.
        cached = self.server.ab_cache.get("entry")
        if cached is None or cached[0] != key:
            cached = (key, dict(ab_comparison(config), available=True))
            self.server.ab_cache["entry"] = cached
        self._send_json(cached[1])

    def _stream(self):
        interval = 1.0 / max(1.0, self.pipeline.config.acceptance.ui_update_hz)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        cursor = ab_cursor = 0
        run_id = self.pipeline.run_id
        try:
            while not self.server.shutting_down.is_set():
                if self.pipeline.run_id != run_id:
                    # A restart numbers everything from zero again.
                    run_id = self.pipeline.run_id
                    cursor = ab_cursor = 0
                cursor, ab_cursor, payload = self._snapshot(cursor, ab_cursor)
                chunk = "data: " + json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n\n"
                self.wfile.write(chunk.encode("utf-8"))
                self.wfile.flush()
                time.sleep(interval)
        except (BrokenPipeError, ConnectionResetError, OSError):
            # The browser closed the stream; acquisition is unaffected.
            return


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, config, verbose=False):
        self.pipeline = Pipeline(config)
        self.verbose = verbose
        self.shutting_down = threading.Event()
        self.ab_cache = {}
        super().__init__((config.host, config.port), Handler)

    def handle_error(self, request, client_address):
        # A browser that reloads or closes a tab drops its connection mid-
        # request. That is normal and says nothing about acquisition, so it is
        # not printed as a traceback; anything else still is.
        import sys
        error = sys.exc_info()[1]
        if isinstance(error, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)

    def serve(self):
        self.pipeline.start()
        try:
            self.serve_forever(poll_interval=0.2)
        finally:
            self.shutting_down.set()
            self.pipeline.stop()


def find_free_port(host="127.0.0.1"):
    with socket.socket() as probe:
        probe.bind((host, 0))
        return probe.getsockname()[1]
