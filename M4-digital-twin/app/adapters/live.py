"""LIVE source: real producers, real measurements. Nothing here is generated.

Each producer (M1 control, M2 IMU, M3 camera) gets its own connection and its
own normalizer. Records from all of them are merged into the one ingestion path
the mock simulation already uses, so everything downstream - health, buffers,
recording, metrics, the views - is the code that has already been tested.

Status of each producer's wire format, as of 30 November 2026:

    M3 camera   record shape proposed in M3's design document; normalizer ready
    M1 control  no wire format agreed; records are kept raw and not interpreted
    M2 IMU      no wire format agreed; records are kept raw and not interpreted

A record from a producer whose contract is pending is never guessed at. It is
logged verbatim (so nothing is lost) and reported as rejected with the reason,
which the dashboard shows. Writing M1 and M2 normalizers is the integration
work that follows agreement - see INTEGRATION.md.

No clock map is assumed for live producers. Until one is approved, every live
stream is unsynchronized and stays out of cross-source analysis.
"""

from __future__ import annotations

import json
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, Iterator, Optional

from ..model import RecordRejected
from ..transport import NdjsonTcpClient
from .base import RawRecord, SourceAdapter
from .cv import CvRecordAdapter

PRODUCERS = {
    "m3": "Module 3 · computer vision",
    "m1": "Module 1 · stage control",
    "m2": "Module 2 · inertial sensing",
}


@dataclass
class ProducerSpec:
    key: str
    host: str
    port: int
    enabled: bool = True

    @property
    def label(self) -> str:
        return PRODUCERS.get(self.key, self.key)


class PendingContract:
    """Stands in for a normalizer that cannot be written yet."""

    def __init__(self, key: str):
        self.key = key

    def normalize(self, record: dict) -> RawRecord:
        source = record.get("source") if isinstance(record, dict) else None
        return RawRecord(
            source=str(source or self.key), raw=record if isinstance(record, dict) else {},
            rejected=[f"{PRODUCERS.get(self.key, self.key)}: wire format not agreed yet; "
                      "record kept raw, not interpreted"],
        )


class LiveAdapter(SourceAdapter):
    origin = "live"
    label = "LIVE"

    def __init__(self, clocks, producers, client_factory: Optional[Callable] = None):
        self.clocks = clocks
        self.source_id = "live"
        self.trial_id = "live"
        self.producers = [p for p in producers if p.enabled]
        self._factory = client_factory or (lambda spec: NdjsonTcpClient(spec.host, spec.port))
        self._clients: Dict[str, NdjsonTcpClient] = {}
        self._normalizers = {
            "m3": CvRecordAdapter(clocks, origin="live"),
            "m1": PendingContract("m1"),
            "m2": PendingContract("m2"),
        }
        self._queue: "queue.Queue" = queue.Queue(maxsize=10000)
        self._stop = threading.Event()
        self._threads = []
        self.queue_overflows = 0

    # -- per-producer reader ---------------------------------------------------
    def _normalize(self, key: str, text: str) -> RawRecord:
        try:
            record = json.loads(text)
        except ValueError as exc:
            return RawRecord(source=key, raw={}, rejected=[f"{key}: not JSON ({exc})"])
        normalizer = self._normalizers.get(key)
        if normalizer is None:
            return RawRecord(source=key, raw=record if isinstance(record, dict) else {},
                             rejected=[f"no normalizer for producer {key}"])
        try:
            return normalizer.normalize(record)
        except RecordRejected as exc:
            return RawRecord(source=str(record.get("source") if isinstance(record, dict) else key),
                             raw=record if isinstance(record, dict) else {},
                             rejected=[f"{key}: {exc}"])

    def _reader(self, spec: ProducerSpec, client) -> None:
        for receipt_ms, text in client.lines():
            if self._stop.is_set():
                return
            if text is None or not text.strip():
                continue
            raw_record = self._normalize(spec.key, text)
            raw_record.source_t_ms = raw_record.source_t_ms or 0.0
            try:
                self._queue.put_nowait(raw_record)
            except queue.Full:
                self.queue_overflows += 1   # visible counter, never a silent loss

    # -- SourceAdapter -----------------------------------------------------------
    def records(self) -> Iterator[RawRecord]:
        for spec in self.producers:
            client = self._factory(spec)
            self._clients[spec.key] = client
            thread = threading.Thread(target=self._reader, args=(spec, client),
                                      name=f"m4-live-{spec.key}", daemon=True)
            thread.start()
            self._threads.append(thread)
        while not self._stop.is_set():
            try:
                yield self._queue.get(timeout=0.25)
            except queue.Empty:
                continue

    def stop(self) -> None:
        self._stop.set()
        for client in self._clients.values():
            client.stop()

    def producer_states(self) -> list:
        states = []
        for spec in self.producers:
            client = self._clients.get(spec.key)
            snapshot = client.state.snapshot() if client else {
                "endpoint": f"tcp://{spec.host}:{spec.port}", "state": "not started"}
            snapshot.update({
                "key": spec.key, "label": spec.label,
                "contract": "ready" if spec.key == "m3" else "pending agreement",
            })
            states.append(snapshot)
        return states
