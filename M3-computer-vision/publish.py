"""Strata Module 3: measurement records over TCP for Module 4 (F19).

Module 3 is the server and Module 4 connects to it as a client (default 127.0.0.1:5003). Each
record goes out as one line of UTF-8 JSON ending in "\\n" (NDJSON), the same text that is written
to measurements.jsonl.

Publishing never slows or stops the measurement:
  - publish() only puts the line in each connected client's own queue and returns;
    a separate thread per client does the sending.
  - Each queue is bounded (QUEUE_RECORDS). When a client cannot keep up, its oldest queued line
    is dropped and counted ("dropped"); other clients are not affected.
  - With no client connected, lines are simply not sent. The local log is written either way.
  - Clients may connect, leave and come back at any time; a new client receives the records
    published from then on.
"""
import collections
import json
import select
import socket
import threading
import time

from core import SetupError

QUEUE_RECORDS = 1000     # per client; about 33 s of records at 30 fps
CLOSE_FLUSH_S = 2.0      # on close, how long queued lines may take to go out


def parse_endpoint(text):
    """'HOST:PORT' -> (host, port). Port 0 means any free port (the chosen one is printed)."""
    host, _, port = str(text).rpartition(":")
    if not host or not port.isdigit() or not 0 <= int(port) <= 65535:
        raise ValueError(f"expected HOST:PORT such as 127.0.0.1:5003, got {text!r}")
    return host, int(port)


class _Client:
    """One connected client: its bounded queue and the thread that sends from it."""

    def __init__(self, sock, address, queue_size):
        self.sock, self.address, self.size = sock, address, queue_size
        self.queue = collections.deque()
        self.cond = threading.Condition()
        self.closed = self.busy = False
        self.sent = self.dropped = self.unsent = 0

    def offer(self, data):
        with self.cond:
            if self.closed:
                return
            if len(self.queue) >= self.size:
                self.queue.popleft()
                self.dropped += 1
            self.queue.append(data)
            self.cond.notify_all()

    def _write(self, data):
        self.sock.sendall(data)

    def _peer_left(self):
        """True if the client closed its side. Anything it sends us is read and ignored."""
        readable, _, _ = select.select([self.sock], [], [], 0)
        return bool(readable) and self.sock.recv(4096) == b""

    def run(self):
        try:
            while True:
                with self.cond:
                    while not self.queue and not self.closed:
                        self.cond.wait(0.25)
                        if not self.queue and not self.closed and self._peer_left():
                            return
                    if not self.queue:
                        return
                    data, self.busy = self.queue.popleft(), True
                ok = False
                try:
                    self._write(data)
                    ok = True
                finally:
                    with self.cond:
                        self.busy = False
                        if ok:
                            self.sent += 1
                        else:              # popped but not delivered
                            self.unsent += 1
                        self.cond.notify_all()
        except (OSError, ValueError):     # client gone, or socket closed by close()
            pass
        finally:
            with self.cond:
                self.closed = True
                self.unsent += len(self.queue)
                self.queue.clear()
                self.cond.notify_all()
            self._hang_up()

    def drain(self, deadline):
        """Wait (until deadline, a time.monotonic() value) for the queue to empty."""
        with self.cond:
            while (self.queue or self.busy) and not self.closed:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)

    def stop(self):
        with self.cond:
            self.closed = True
            self.unsent += len(self.queue)
            self.queue.clear()
            self.cond.notify_all()
        self._hang_up()     # also wakes a sender blocked on a client that stopped reading

    def _hang_up(self):
        for step in (lambda: self.sock.shutdown(socket.SHUT_RDWR), self.sock.close):
            try:
                step()
            except OSError:
                pass


class RecordServer:
    """NDJSON TCP server. start() it, publish() records, close() it (returns the counters).

    Counters: published (records offered), sent (lines written, summed over clients), dropped
    (oldest lines discarded because a client's queue was full), unsent_at_close (still queued
    when the server closed), clients (connected now), connections (accepted since start).
    """

    def __init__(self, host="127.0.0.1", port=5003, queue_size=None):
        self.host, self.port = host, int(port)
        self.queue_size = int(queue_size or QUEUE_RECORDS)
        self._lock = threading.Condition()
        self._clients, self._threads = [], []
        self._stop = threading.Event()
        self._listener = self._accepter = None
        self.published = self.connections = 0
        self._done = {"sent": 0, "dropped": 0, "unsent": 0}   # from clients that have left
        self._final = None

    @property
    def endpoint(self):
        return f"tcp://{self.host}:{self.port}"

    def start(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Windows: refuse to share the port with another server. Elsewhere: allow a quick restart.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((self.host, self.port))
            listener.listen(8)
        except OSError as e:
            listener.close()
            raise SetupError(f"Cannot publish on {self.host}:{self.port} ({e}). Another program, or an "
                             "earlier run that is still open, may be using the port; close it or choose "
                             "another with --publish HOST:PORT.")
        listener.settimeout(0.2)
        self._listener, self.port = listener, listener.getsockname()[1]
        self._accepter = threading.Thread(target=self._accept_loop, name="m3-publish-accept", daemon=True)
        self._accepter.start()
        return self

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                sock, address = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                time.sleep(0.05)
                continue
            sock.setblocking(True)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            client = _Client(sock, address, self.queue_size)
            thread = threading.Thread(target=self._serve, args=(client,), name="m3-publish-send", daemon=True)
            with self._lock:
                if self._stop.is_set():
                    client.stop()
                    return
                self._clients.append(client)
                self._threads.append(thread)
                self.connections += 1
                self._lock.notify_all()
            thread.start()

    def _serve(self, client):
        client.run()
        with self._lock:
            if client in self._clients:
                self._clients.remove(client)
                self._done["sent"] += client.sent
                self._done["dropped"] += client.dropped
                self._done["unsent"] += client.unsent
            self._lock.notify_all()

    def publish(self, record):
        self.publish_line(json.dumps(record, allow_nan=False))

    def publish_line(self, line):
        """Queue one JSON line (without its newline) for every connected client. Never blocks."""
        data = (line + "\n").encode("utf-8")
        with self._lock:
            self.published += 1
            for client in self._clients:
                client.offer(data)

    def wait_for_clients(self, n=1, timeout=None):
        """Block until at least n clients are connected; False if timeout (seconds) runs out.
        Waits in short steps so Ctrl+C works on every platform."""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._lock:
            while len(self._clients) < n:
                step = 0.25
                if deadline is not None:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return False
                    step = min(step, left)
                self._lock.wait(step)
            return True

    def stats(self):
        if self._final is not None:
            return dict(self._final)
        with self._lock:
            live = list(self._clients)
            return {"endpoint": self.endpoint, "published": self.published,
                    "sent": self._done["sent"] + sum(c.sent for c in live),
                    "dropped": self._done["dropped"] + sum(c.dropped for c in live),
                    "unsent_at_close": self._done["unsent"] + sum(c.unsent for c in live),
                    "clients": len(live), "connections": self.connections,
                    "queue_size": self.queue_size}

    def close(self):
        """Stop accepting, give queued lines up to CLOSE_FLUSH_S to go out, hang up, return stats.
        "clients" in the result is the number still connected when close() was called."""
        if self._final is not None:
            return dict(self._final)
        self._stop.set()
        if self._accepter is not None:
            self._accepter.join(2)
        if self._listener is not None:
            self._listener.close()
        with self._lock:
            clients, threads = list(self._clients), list(self._threads)
        connected = len(clients)
        deadline = time.monotonic() + CLOSE_FLUSH_S
        for c in clients:
            c.drain(deadline)
        for c in clients:
            c.stop()
        for t in threads:
            t.join(max(0.1, deadline - time.monotonic()))
        stats = self.stats()       # a sender still stuck in a write is counted through its client
        stats["clients"] = connected
        self._final = stats
        return dict(stats)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.close()
