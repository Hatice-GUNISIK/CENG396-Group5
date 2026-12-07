"""Ingestion pipeline (F19 orchestration).

One producer thread reads the active source and feeds validation, normalization,
clock mapping, health, bounded buffers and the recorder. Rendering is a separate
consumer that pulls snapshots, so a slow or stalled UI never blocks acquisition.
"""

from __future__ import annotations

import dataclasses
import threading
import time
from collections import deque
from itertools import islice
from typing import List, Optional

from .fusion import SOURCE as FUSION_SOURCE, FusionEngine
from .adapters import JsonlReplayAdapter, SyntheticAdapter
from .adapters.live import LiveAdapter
from .buffers import BufferStore
from .config import resolve_replay_path
from .health import StreamHealth
from .metrics import metrics_for_buffers
from .model import Event
from .pacing import PlaybackClock
from .recorder import TrialRecorder, RecorderError
from .records import RecordStore, RecordError

DISPLAY_CHANNEL_ORDER = ["BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3", "stage_relative_x"]


def _now_ms() -> float:
    return time.monotonic() * 1000.0


def _waveform_catalog() -> list:
    from . import waveforms
    return [
        {"id": name,
         "label": waveforms.get(name).display_name,
         "detail": waveforms.get(name).label,
         "uses_frequency": waveforms.get(name).uses_frequency,
         "uses_amplitude": waveforms.get(name).uses_amplitude,
         "description": waveforms.get(name).description}
        for name in waveforms.names()
    ]


def ingest_record(raw_record, *, buffers, health_for, events, rejections,
                  receipt_ms, recorder=None, on_sample=None):
    """Apply one source record to the buffers, health and recorder.

    The live server and the headless scenario runner both call this, so a
    scenario exercises exactly the code path a real producer will travel. The
    caller supplies `receipt_ms`: wall-clock monotonic time when live, generated
    time when replaying a scenario deterministically.
    """
    health = health_for(raw_record.source)
    for reason in raw_record.rejected:
        health.on_rejected(reason)
        rejections.append({"source": raw_record.source, "reason": reason,
                           "receipt_ms": receipt_ms})
        if recorder is not None:
            recorder.record_rejection(raw_record.source, reason, receipt_ms)
    if recorder is not None and raw_record.raw:
        recorder.record_raw(raw_record.source, raw_record.raw, receipt_ms)
    accepted = 0
    for sample in raw_record.samples:
        if not buffers.accept(sample):
            health.on_duplicate()
            continue
        health.on_accepted(receipt_ms, sample)
        accepted += 1
        if on_sample is not None:
            on_sample(sample)
        if recorder is not None:
            recorder.record_sample(sample)
    for event in raw_record.events:
        events.append(event.to_record())
        if event.kind == "source_state":
            health.module_status = str(event.detail.get("status", health.module_status))
        if recorder is not None:
            recorder.record_event(event)
    return accepted


class Pipeline:
    def __init__(self, config):
        self.config = config.validate()
        self.clocks = config.clock_registry()
        self.buffers = BufferStore(capacity=config.acceptance.buffer_capacity)
        self.health = {}
        self.events = deque(maxlen=200)
        self.rejections = deque(maxlen=100)
        self.recorder: Optional[TrialRecorder] = None
        self.recorder_error: Optional[str] = None
        # OFF/ON records: the one being filled, the run being recorded into
        # it, and the one loaded for playback (with the mode to go back to).
        self.records = RecordStore(config.records_root_path())
        self.active_record: Optional[str] = None
        self.recording_run: Optional[str] = None
        self.loaded_record: Optional[dict] = None
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._adapter = None
        self._append_counter = 0
        self._appended = deque(maxlen=20000)
        # Camera + IMU fusion: derived per-layer displacement, recomputed from
        # the accepted samples (never recorded as a measurement).
        self.fusion = FusionEngine()
        # OFF/ON pairs from the mock simulation, streamed with the live data.
        self._ab_counter = 0
        self._ab = deque(maxlen=4000)
        self._ab_last_t = None
        self.started_ms = _now_ms()
        # Health ages and receipt times run on this clock, so a deliberate
        # pause never shows up as a stale or dropped stream.
        self.playback = PlaybackClock()
        # Bumped on every (re)start, so every open page - not only the one that
        # asked - knows to drop its charts instead of blending two runs.
        self.run_id = 0
        # Differs on every server start, so a page that reconnects to a new
        # server never mistakes its run 1 for the run 1 it already showed.
        import secrets
        self.boot_id = secrets.token_hex(4)

    # -- source management -------------------------------------------------
    def _build_adapter(self):
        if self.config.source_mode == "live":
            return LiveAdapter(self.clocks, self.config.producer_specs())
        if self.config.source_mode == "replay":
            return JsonlReplayAdapter(
                self.clocks, str(resolve_replay_path(self.config.replay_path)),
                speed=self.config.replay_speed,
                recorded_origin=self.config.replay_recorded_origin,
                playback=self.playback,
                start_ms=self.config.replay_start_ms,
                end_ms=self.config.replay_end_ms,
            )
        return SyntheticAdapter(
            self.clocks,
            trial_id="sim",
            control_on=self.config.simulated_control_on,
            control_gain=self.config.mock_control_gain,
            control_latency_ms=self.config.mock_control_latency_ms,
            waveform=self.config.build_waveform(),
            faults=self.config.build_faults(),
            playback=self.playback,
        )

    @property
    def data_origin(self) -> str:
        if self.config.source_mode == "replay":
            return "REPLAY"
        if self.config.source_mode == "live":
            return "LIVE"
        return "SIMULATED"

    @property
    def recorded_origin(self) -> Optional[str]:
        if self.config.source_mode == "replay":
            return self.config.replay_recorded_origin
        return None

    def control_mode(self) -> str:
        if self.config.source_mode in ("replay", "live"):
            # Replayed files carry no asserted M1 mode, and live mode only knows
            # it once an agreed M1 status record arrives. UNKNOWN is not OFF.
            return "UNKNOWN"
        return "ON" if self.config.simulated_control_on else "OFF"

    def start(self, paused=None) -> None:
        """Start the source. `paused` holds a mock simulation or a replay at
        t = 0 until the operator starts it; by default only the very first
        start of a dashboard waits, if the configuration asks for it."""
        if self._thread is not None:
            return
        if paused is None:
            paused = self.config.start_paused and self.run_id == 0
        self.playback = PlaybackClock()
        if paused and self.pausable:
            self.playback.pause()
        self.run_id += 1
        self._adapter = self._build_adapter()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="m4-ingest", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._adapter is not None and hasattr(self._adapter, "stop"):
            self._adapter.stop()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=2.0)

    def reset(self) -> None:
        """Back to t = 0 with the same settings, waiting for the operator.

        Only the mock simulation and a replay can be reset; live data belongs
        to the other modules and has no beginning to go back to."""
        if not self.pausable:
            raise ValueError("live data cannot be reset; the other modules keep running")
        self._restart({}, paused=True)

    def restart(self, **config_updates) -> None:
        """Switch source, waveform or faults. Buffers are cleared so two
        different inputs never blend into one series.

        The new settings are checked before anything stops: a rejected value
        leaves the running source untouched instead of halting it."""
        if "source_mode" in config_updates or "replay_path" in config_updates:
            # Choosing a source by hand ends a loaded record and plays a
            # replay file whole.
            self.loaded_record = None
            config_updates.setdefault("replay_start_ms", None)
            config_updates.setdefault("replay_end_ms", None)
        self._restart(config_updates)

    def _restart(self, config_updates, paused=None) -> None:
        unknown = set(config_updates) - set(self.config.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown settings: {sorted(unknown)}")
        candidate = dataclasses.replace(self.config, **config_updates).validate()
        # A run that was waiting or paused stays so after a settings change;
        # a running one keeps running.
        was_paused = self.pausable and self.playback.paused
        if paused is not None:
            was_paused = paused
        self.stop()
        self.config = candidate
        self.clocks = self.config.clock_registry()
        with self._lock:
            self.buffers.clear()
            self.health.clear()
            self.events.clear()
            self.rejections.clear()
            self._appended.clear()
            self._append_counter = 0
            self.fusion.reset()
            self._ab.clear()
            self._ab_counter = 0
            self._ab_last_t = None
            self.started_ms = _now_ms()
        self.start(paused=was_paused)

    # -- pause / resume ----------------------------------------------------
    @property
    def pausable(self) -> bool:
        return self.config.source_mode in ("simulated", "replay")

    def set_paused(self, paused: bool) -> dict:
        """Freeze or continue the mock simulation or a replay.

        Nothing is cleared: on resume the source carries on from the sample
        where it stopped. Live data cannot be paused - the other modules keep
        moving whether or not this dashboard is watching.
        """
        if not self.pausable:
            raise ValueError("live data cannot be paused; the other modules keep running")
        changed = self.playback.pause() if paused else self.playback.resume()
        if changed:
            adapter = self._adapter
            position_s = self.playback.elapsed_s()
            event = Event(
                source="m4", trial_id=getattr(adapter, "trial_id", None) or "replay",
                kind="playback_paused" if paused else "playback_resumed",
                severity="info",
                reason=(f"{'paused' if paused else 'resumed'} by the operator "
                        f"at {position_s:.2f} s of playback"),
                detail={"position_s": round(position_s, 3), "deliberate": True},
            ).validate()
            with self._lock:
                self.events.append(event.to_record())
                if self.recorder is not None:
                    self.recorder.record_event(event)
        return self.playback_state()

    def playback_state(self) -> dict:
        return {
            "pausable": self.pausable,
            "paused": self.pausable and self.playback.paused,
            "position_s": round(self.playback.elapsed_s(), 3),
        }

    FAULT_SWITCHES = {
        "fault_marker_loss": "roof marker lost",
        "fault_reference_loss": "CV reference lost",
        "fault_imu_dropout": "IMU feed dropped",
        "fault_imu_saturation": "IMU saturates",
        "fault_duplicates": "duplicate camera frames",
        "fault_unmapped_imu_clock": "IMU clock unmapped",
        "fault_sensor_errors": "realistic sensor errors",
    }

    def update_faults(self, **switches) -> dict:
        """Switch faults on or off while the source keeps running.

        Nothing restarts and nothing is cleared, so the live charts show the
        healthy signal, the fault, and the recovery on one timeline. Each change
        is logged as an event, and recorded if a trial is running, so a
        recording always says when a fault was deliberately injected.
        """
        unknown = set(switches) - set(self.FAULT_SWITCHES)
        if unknown:
            raise ValueError(f"unknown fault switches: {sorted(unknown)}")
        changed = {k: bool(v) for k, v in switches.items()
                   if bool(v) != bool(getattr(self.config, k))}
        if not changed:
            return {"changed": [], "restarted": False}
        for key, value in changed.items():
            setattr(self.config, key, value)
        self.config.validate()

        adapter = self._adapter
        live = (self.config.source_mode == "simulated" and adapter is not None
                and hasattr(adapter, "set_faults") and self._thread is not None
                and self._thread.is_alive())
        if not live:
            self.restart()
            return {"changed": sorted(changed), "restarted": True}

        with self._lock:
            if "fault_unmapped_imu_clock" in changed:
                self.clocks = self.config.clock_registry()
                adapter.set_clocks(self.clocks)
            adapter.set_faults(self.config.build_faults())
            now = _now_ms()
            for key, on in changed.items():
                event = Event(
                    source="m4", trial_id=adapter.trial_id,
                    kind="fault_injected" if on else "fault_cleared",
                    severity="warning" if on else "info",
                    reason=f"{'injected' if on else 'cleared'}: {self.FAULT_SWITCHES[key]}",
                    detail={"switch": key, "deliberate": True,
                            "receipt_monotonic_ms": now},
                ).validate()
                self.events.append(event.to_record())
                if self.recorder is not None:
                    self.recorder.record_event(event)
        return {"changed": sorted(changed), "restarted": False}

    # -- producer loop -----------------------------------------------------
    def _health_for(self, source: str) -> StreamHealth:
        entry = self.health.get(source)
        if entry is None:
            entry = StreamHealth(source=source,
                                 stale_after_ms=self.config.acceptance.stale_after_ms)
            self.health[source] = entry
        return entry

    def _run(self) -> None:
        try:
            for raw_record in self._adapter.records():
                if self._stop.is_set():
                    break
                receipt_ms = self.playback.now_ms()
                with self._lock:
                    def _track(sample):
                        self._append_counter += 1
                        self._appended.append((self._append_counter, sample))
                        for derived in self.fusion.feed(sample):
                            if self.buffers.accept(derived):
                                self._append_counter += 1
                                self._appended.append((self._append_counter, derived))

                    ingest_record(
                        raw_record, buffers=self.buffers,
                        health_for=self._health_for, events=self.events,
                        rejections=self.rejections, receipt_ms=receipt_ms,
                        recorder=self.recorder, on_sample=_track,
                    )
                    pair = raw_record.ab
                    # A late or repeated frame is refused here just as the
                    # buffers refuse it: the pair timeline only moves forward.
                    if pair is not None and (self._ab_last_t is None
                                             or pair["t"] > self._ab_last_t):
                        self._ab_last_t = pair["t"]
                        self._ab_counter += 1
                        self._ab.append((self._ab_counter, pair))
        finally:
            with self._lock:
                for health in self.health.values():
                    health.on_disconnect("source ended")

    # -- consumer side -----------------------------------------------------
    def view_state(self) -> dict:
        now_ms = self.playback.now_ms()
        channels = []
        with self._lock:
            for (source, channel), buffer in self.buffers.channels.items():
                health = self.health.get(source)
                age = None
                if buffer.last_valid_t_ms is not None and health and health.last_receipt_ms:
                    age = max(0.0, now_ms - health.last_receipt_ms)
                channels.append(
                    {
                        "source": source,
                        "channel": channel,
                        "quantity": buffer.quantity,
                        "unit": buffer.unit,
                        "reference_frame": buffer.reference_frame,
                        "last_value": buffer.last_valid_value,
                        "last_valid": buffer.last_valid,
                        "last_reason": buffer.last_reason,
                        "last_confidence": buffer.last_confidence,
                        "last_t_ms": buffer.last_t_ms,
                        "last_valid_t_ms": buffer.last_valid_t_ms,
                        "age_ms": age,
                        "stale": bool(health and health.refresh(now_ms) != "live"),
                        "dropped": buffer.dropped,
                    }
                )
        order = {name: index for index, name in enumerate(DISPLAY_CHANNEL_ORDER)}
        channels.sort(key=lambda entry: (order.get(entry["channel"], 99), entry["channel"]))
        return {"channels": channels}

    def points_since(self, cursor: int, limit: int = 2000):
        """Incremental chart points so the browser never refetches the window."""
        with self._lock:
            latest = self._append_counter
            if cursor >= latest:
                return latest, []
            # Indices in _appended are contiguous, so start from the cursor
            # instead of rescanning the whole ring every poll.
            base = latest - len(self._appended) + 1
            start = max(0, int(cursor) - base + 1)
            payload = []
            for index, sample in islice(self._appended, start, start + limit):
                payload.append(
                    {
                        "i": index,
                        "source": sample.source,
                        "channel": sample.channel,
                        "quantity": sample.quantity,
                        "unit": sample.unit,
                        "t_ms": sample.trial_t_ms if sample.synchronized else sample.source_t_ms,
                        "value": sample.value,
                        "valid": sample.valid,
                        "synchronized": sample.synchronized,
                    }
                )
            return (payload[-1]["i"] if payload else latest), payload

    def ab_since(self, cursor: int, limit: int = 2000):
        """OFF/ON pairs after the cursor, same contract as points_since."""
        with self._lock:
            latest = self._ab_counter
            if cursor >= latest:
                return latest, []
            base = latest - len(self._ab) + 1
            start = max(0, int(cursor) - base + 1)
            chunk = list(islice(self._ab, start, start + limit))
            return (chunk[-1][0] if chunk else latest), [pair for _, pair in chunk]

    def ab_model(self):
        if self.config.source_mode != "simulated":
            return None
        from .ab import model_info
        return model_info(self.config)

    def health_snapshot(self) -> List[dict]:
        now_ms = self.playback.now_ms()
        with self._lock:
            snapshot = [h.snapshot(now_ms) for h in self.health.values()]
            for entry in snapshot:
                entry["clock_map"] = bool(self.clocks.for_source(entry["source"]))
        return snapshot

    def metrics_snapshot(self, quantity=None, interval_ms=None) -> List[dict]:
        with self._lock:
            # Measurements only: fused and integrated channels are derived.
            buffers = [b for b in self.buffers.channels.values() if b.source != FUSION_SOURCE]
            boundaries = list(self.recorder.boundaries_ms) if self.recorder else []
        if quantity:
            buffers = [b for b in buffers if b.quantity == quantity]
        return metrics_for_buffers(buffers, self.config.acceptance,
                                   interval_ms=interval_ms, boundaries_ms=boundaries)

    def status(self) -> dict:
        with self._lock:
            recorder = self.recorder
            recording = None
            if recorder is not None:
                recording = {
                    "trial_id": recorder.trial_id,
                    "directory": str(recorder.directory),
                    "sample_count": recorder.sample_count,
                    "event_count": recorder.event_count,
                    "complete": recorder.complete,
                    "failures": list(recorder.failures),
                    "duration_ms": recorder.duration_ms,
                    "elapsed_s": time.monotonic() - recorder.started_monotonic,
                }
            from . import __version__
            return {
                "server_version": __version__,
                "fusion": self.fusion.describe(),
                "data_origin": self.data_origin,
                "recorded_origin": self.recorded_origin,
                "control_mode": self.control_mode(),
                "control_mode_note": "reported by the configured source; this UI issues no motor command",
                "source_mode": self.config.source_mode,
                "replay_path": self.config.replay_path,
                "playback": self.playback_state(),
                "run_id": f"{self.boot_id}-{self.run_id}",
                "ab_model": self.ab_model(),
                "recording": recording,
                "records": self.records_state(),
                "recorder_error": self.recorder_error,
                "duplicates": self.buffers.duplicates,
                "late_samples": self.buffers.late_samples,
                "dropped_display_items": self.buffers.dropped_total(),
                "rejections": list(self.rejections)[-10:],
                "events": list(self.events)[-25:],
                "clock_maps": self.clocks.describe(),
                "simulation": {
                    "waveform": self.config.simulated_waveform,
                    "waveform_label": self.config.build_waveform().label,
                    "amplitude_mm": self.config.simulated_base_amplitude_mm,
                    "control_gain": self.config.mock_control_gain,
                    "control_latency_ms": self.config.mock_control_latency_ms,
                    "frequency_hz": self.config.simulated_frequency_hz,
                    "faults": self.config.build_faults().summary(),
                    "switches": {
                        "fault_marker_loss": self.config.fault_marker_loss,
                        "fault_reference_loss": self.config.fault_reference_loss,
                        "fault_imu_dropout": self.config.fault_imu_dropout,
                        "fault_imu_saturation": self.config.fault_imu_saturation,
                        "fault_duplicates": self.config.fault_duplicates,
                        "fault_unmapped_imu_clock": self.config.fault_unmapped_imu_clock,
                        "fault_sensor_errors": self.config.fault_sensor_errors,
                    },
                },
                "waveform_catalog": _waveform_catalog(),
                "producers": (self._adapter.producer_states()
                              if isinstance(self._adapter, LiveAdapter) else []),
                "view": {
                    "px_per_mm": self.config.view.px_per_mm,
                    "exaggerated": self.config.view.exaggerated,
                    "window_span_ms": self.config.view.window_span_ms,
                },
                "acceptance": {
                    "max_analysis_gap_ms": self.config.acceptance.max_analysis_gap_ms,
                    "min_coverage": self.config.acceptance.min_coverage,
                    "stale_after_ms": self.config.acceptance.stale_after_ms,
                },
            }

    # -- OFF/ON records ----------------------------------------------------
    def records_state(self) -> dict:
        active = None
        if self.active_record:
            try:
                active = self.records.read(self.active_record)
            except (OSError, ValueError, RecordError):
                active = None
        loaded = None
        if self.loaded_record:
            loaded = dict(self.loaded_record)
        return {"active": active, "recording_run": self.recording_run, "loaded": loaded,
                "can_create": self.config.source_mode == "live"}

    def create_record(self, name=None, note="") -> dict:
        if self.config.source_mode != "live":
            raise RecordError("records are made from live data; switch to Live first")
        if self.recorder is not None:
            raise RecordError("stop the current recording first")
        meta = self.records.create(name=name, origin="live", note=note)
        self.active_record = meta["id"]
        return self.records.read(meta["id"])

    def open_record(self, record_id) -> dict:
        """Continue filling an existing record (e.g. to record its ON run later)."""
        if self.recorder is not None:
            raise RecordError("stop the current recording first")
        meta = self.records.read(record_id)
        self.active_record = record_id
        return meta

    def start_run(self, run, allow_mock=False) -> dict:
        if not self.active_record:
            raise RecordError("create a record first")
        if self.config.source_mode != "live" and not allow_mock:
            raise RecordError("runs are recorded from live data")
        if self.recorder is not None:
            raise RecordError("a run is already recording")
        directory = self.records.prepare_run(self.active_record, run)
        self.records.set_input(self.active_record, run, self.input_wave())
        result = self.start_trial(
            trial_id=f"{self.active_record}-{run}", directory=directory,
            extra={"record": self.active_record, "run_label": run.upper()})
        self.recording_run = run
        return result

    def input_wave(self) -> dict:
        """What shakes the structure in this run. The mock knows its own wave;
        live shaking is made by Module 1, which does not report it yet."""
        if self.config.source_mode == "simulated":
            return {"source": "mock", "waveform": self.config.simulated_waveform,
                    "amplitude_mm": self.config.simulated_base_amplitude_mm,
                    "frequency_hz": self.config.simulated_frequency_hz}
        return {"source": "module1", "program": None}

    def stop_run(self) -> dict:
        if self.recording_run is None:
            raise RecordError("no run is recording")
        try:
            summary = self.stop_trial()
        finally:
            self.recording_run = None
        return summary

    def close_record(self) -> None:
        if self.recorder is not None:
            raise RecordError("stop the current recording first")
        self.active_record = None

    def load_record(self, record_id, run="off") -> dict:
        if self.recorder is not None:
            raise RecordError("stop the current recording first")
        path = self.records.measurements_file(record_id, run)
        meta = self.records.read(record_id)
        origin = (meta["runs"][run] or {}).get("origin")
        previous = (self.loaded_record or {}).get("previous_mode") or self.config.source_mode
        # Switching OFF <-> ON of a record that is playing keeps playing.
        keep_playing = bool(self.loaded_record) and not self.playback.paused
        window = self.records.window(record_id, run)
        self._restart({"source_mode": "replay", "replay_path": str(path),
                       "replay_recorded_origin": "live" if origin == "live" else "synthetic",
                       "replay_start_ms": window[0] if window else None,
                       "replay_end_ms": window[1] if window else None},
                      paused=not keep_playing)
        self.loaded_record = {"id": record_id, "name": meta.get("name") or record_id,
                              "run": run, "previous_mode": previous,
                              "window_ms": list(window) if window else None,
                              "runs": {r: bool((meta["runs"][r] or {}).get("has_data"))
                                       for r in ("off", "on")}}
        return self.records_state()

    def unload_record(self) -> dict:
        if not self.loaded_record:
            return self.records_state()
        previous = self.loaded_record.get("previous_mode") or "simulated"
        if previous == "replay":
            previous = "simulated"
        self.loaded_record = None
        self._restart({"source_mode": previous}, paused=True)
        return self.records_state()

    # -- trial lifecycle ---------------------------------------------------
    def start_trial(self, trial_id=None, note=None, directory=None, extra=None) -> dict:
        with self._lock:
            if self.recorder is not None:
                raise RecorderError("a trial is already recording")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        metadata = {
            "source_mode": self.config.source_mode,
            "replay_path": self.config.replay_path,
            "clock_maps": self.clocks.describe(),
            "acceptance": {
                "max_analysis_gap_ms": self.config.acceptance.max_analysis_gap_ms,
                "min_coverage": self.config.acceptance.min_coverage,
                "stale_after_ms": self.config.acceptance.stale_after_ms,
            },
            "note": note or "",
        }
        metadata.update(extra or {})
        recorder = TrialRecorder(
            root=self.config.trial_root_path(),
            trial_id=trial_id or f"{self.data_origin.lower()}-{stamp}",
            origin=self.data_origin.lower(),
            recorded_origin=self.recorded_origin,
            control_mode=self.control_mode(),
            metadata=metadata,
            directory=directory,
        )
        with self._lock:
            self.recorder = recorder
            self.recorder_error = None
            recorder.record_event(
                Event(source="m4", trial_id=recorder.trial_id, kind="trial_start",
                      severity="info", reason=f"trial started from {self.data_origin} source",
                      detail={"source_mode": self.config.source_mode}).validate()
            )
        return {"trial_id": recorder.trial_id, "directory": str(recorder.directory)}

    def stop_trial(self, stop_reason="operator stop") -> dict:
        with self._lock:
            recorder, self.recorder = self.recorder, None
        if recorder is None:
            raise RecorderError("no trial is recording")
        recorder.record_event(
            Event(source="m4", trial_id=recorder.trial_id, kind="trial_stop",
                  severity="info", reason=stop_reason, detail={}).validate()
        )
        metrics = self.metrics_snapshot()
        summary = recorder.close(metrics=metrics, health=self.health_snapshot(),
                                 stop_reason=stop_reason)
        if not summary.get("complete", True):
            self.recorder_error = "; ".join(summary.get("failures") or ["unknown failure"])
        return summary
