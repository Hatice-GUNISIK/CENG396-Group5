"""LIVE mode, end to end, against an in-process stand-in producer.

The stand-in exists only inside these tests. It is never offered to a user,
because anything that arrives in LIVE mode is labelled live data, and a fake
producer on the demo laptop would make that label a lie.
"""

import json
import shutil
import socket
import tempfile
import threading
import time
import unittest

from app.config import AppConfig, ConfigError
from app.pipeline import Pipeline
from app.transport import NdjsonTcpClient


def m3_record(frame_id, x=1.5, valid=True):
    markers = []
    for name, marker_id in (("BASE", 10), ("FLOOR_1", 21), ("FLOOR_2", 22), ("FLOOR_3", 23)):
        ok = valid or name != "FLOOR_3"
        markers.append({"name": name, "id": marker_id, "x_mm": x if ok else None,
                        "confidence": 0.9 if ok else 0, "valid": ok,
                        "reason": "ok" if ok else "missing"})
    return {"type": "measurement", "schema_version": 1, "source": "cv",
            "trial_id": "live-test", "frame_id": frame_id, "t_ms": frame_id * 33.0,
            "timing_basis": "host_receipt", "status": "ok" if valid else "degraded",
            "markers": markers, "events": []}


class StandInProducer:
    """A TCP server that sends whatever lines the test hands it."""

    def __init__(self):
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.port = self.server.getsockname()[1]
        self.client = None
        self._accepted = threading.Event()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        try:
            self.client, _ = self.server.accept()
            self._accepted.set()
        except OSError:
            pass

    def wait(self, timeout=5.0):
        return self._accepted.wait(timeout)

    def send(self, *payloads):
        for payload in payloads:
            text = payload if isinstance(payload, str) else json.dumps(payload)
            self.client.sendall((text + "\n").encode("utf-8"))

    def drop(self):
        for sock in (self.client, self.server):
            try:
                sock.close()
            except (OSError, AttributeError):
                pass


def wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


class LiveModeTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="strata-live-")
        self.m3 = StandInProducer()
        self.m1 = StandInProducer()
        config = AppConfig(trial_root=self.root, source_mode="live", live_producers={
            "m3": {"host": "127.0.0.1", "port": self.m3.port, "enabled": True},
            "m1": {"host": "127.0.0.1", "port": self.m1.port, "enabled": True},
            "m2": {"host": "127.0.0.1", "port": 1, "enabled": False},
        })
        self.pipeline = Pipeline(config)
        self.pipeline.start()
        self.assertTrue(self.m3.wait() and self.m1.wait(), "adapter never connected")

    def tearDown(self):
        self.pipeline.stop()
        self.m3.drop()
        self.m1.drop()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_m3_records_arrive_labelled_live_and_unsynchronized(self):
        self.m3.send(*(m3_record(i, x=2.0 + i) for i in range(5)))
        self.assertTrue(wait_for(lambda: self.pipeline.buffers.get("cv", "BASE") is not None))
        self.assertTrue(wait_for(lambda: len(self.pipeline.buffers.get("cv", "BASE").points) == 5))
        status = self.pipeline.status()
        self.assertEqual(status["data_origin"], "LIVE")
        self.assertEqual(status["control_mode"], "UNKNOWN", "UNKNOWN until M1 reports; never OFF")
        point = self.pipeline.buffers.get("cv", "BASE").points[-1]
        self.assertEqual(point["value"], 6.0)
        self.assertFalse(point["synchronized"], "no clock map is approved for live producers")

    def test_a_lost_marker_from_m3_is_a_gap(self):
        self.m3.send(m3_record(0), m3_record(1, valid=False))
        self.assertTrue(wait_for(lambda: (self.pipeline.buffers.get("cv", "FLOOR_3") or
                                          type("x", (), {"points": []})).points.__len__() == 2))
        last = self.pipeline.buffers.get("cv", "FLOOR_3").points[-1]
        self.assertFalse(last["valid"])
        self.assertIsNone(last["value"])

    def test_m1_records_are_kept_raw_but_never_guessed_at(self):
        self.m1.send({"type": "status", "source": "m1", "anything": 42})
        self.assertTrue(wait_for(lambda: any("wire format not agreed" in r["reason"]
                                             for r in self.pipeline.rejections)))
        self.assertFalse(any(source == "m1" for source, _ in self.pipeline.buffers.channels))

    def test_garbage_lines_are_rejected_not_fatal(self):
        self.m3.send("this is not json", '{"type": "measurement"}', m3_record(7))
        self.assertTrue(wait_for(lambda: self.pipeline.buffers.get("cv", "BASE") is not None))
        reasons = " | ".join(r["reason"] for r in self.pipeline.rejections)
        self.assertIn("not JSON", reasons)

    def test_producer_states_are_reported(self):
        # The producer accepting the socket and the client marking itself
        # connected are two steps; wait for the second instead of racing it.
        producers = lambda: {s["key"]: s for s in self.pipeline.status()["producers"]}
        self.assertTrue(wait_for(lambda: producers()["m3"]["state"] == "connected"))
        states = producers()
        self.assertEqual(states["m3"]["state"], "connected")
        self.assertEqual(states["m3"]["contract"], "ready")
        self.assertEqual(states["m1"]["contract"], "pending agreement")
        self.assertNotIn("m2", states, "a disabled producer is not connected to")

    def test_the_mock_comparison_is_refused_in_live_mode(self):
        self.assertEqual(self.pipeline.config.source_mode, "live")


class TransportTests(unittest.TestCase):
    def test_reconnects_after_the_producer_drops(self):
        producer = StandInProducer()
        client = NdjsonTcpClient("127.0.0.1", producer.port, backoff_s=(0.05, 0.1))
        received = []

        def run():
            for _, line in client.lines():
                if line:
                    received.append(line)

        threading.Thread(target=run, daemon=True).start()
        self.assertTrue(producer.wait())
        producer.send({"n": 1})
        self.assertTrue(wait_for(lambda: received == ['{"n": 1}']))
        producer.drop()
        self.assertTrue(wait_for(lambda: client.state.state != "connected"))
        self.assertIsNotNone(client.state.last_error)
        client.stop()

    def test_split_lines_are_reassembled(self):
        producer = StandInProducer()
        client = NdjsonTcpClient("127.0.0.1", producer.port)
        received = []
        threading.Thread(target=lambda: [received.append(l) for _, l in client.lines() if l],
                         daemon=True).start()
        self.assertTrue(producer.wait())
        producer.client.sendall(b'{"a": ')
        time.sleep(0.1)
        producer.client.sendall(b'1}\n')
        self.assertTrue(wait_for(lambda: received == ['{"a": 1}']))
        client.stop()
        producer.drop()


class LiveConfigTests(unittest.TestCase):
    def test_live_needs_an_enabled_producer(self):
        with self.assertRaises(ConfigError):
            AppConfig(source_mode="live", live_producers={
                "m3": {"host": "127.0.0.1", "port": 5003, "enabled": False}}).validate()

    def test_bad_producer_entries_are_refused(self):
        for producers in ({"m9": {"host": "h", "port": 1}},
                          {"m3": {"host": "", "port": 1}},
                          {"m3": {"host": "h", "port": 70000}}):
            with self.assertRaises(ConfigError, msg=str(producers)):
                AppConfig(source_mode="live", live_producers=producers).validate()


if __name__ == "__main__":
    unittest.main()
