"""Strata Module 3 + Module 4: a live run without a camera, in one command.

Starts Module 3 on a recorded video played back in real time as if it were a camera
(track.py --simulate-live VIDEO --publish 127.0.0.1:5003 --wait-for-client) and Module 4's dashboard
in live mode, connected to it (python -m app --live). Both run with this Python, so the command is
the same on macOS and Windows. Open the printed address in a browser.

  python run_live_demo.py                                 videos/Bilinen_Hareket_Module3.MOV
  python run_live_demo.py videos/Kat_Kaybi_Module3.MOV    another video (--ref-mm, --zero-at as needed)

When the video ends, Module 4 is asked what it received from Module 3 (lines, contract, rejections);
the answer is printed and saved as m4_status.json in the trial folder. The dashboard then keeps
running until Ctrl+C, or stops at once with --stop-when-done. Ctrl+C stops both programs; Module 3
keeps the records measured so far.

Module 4 is run as it is, from ../M4-digital-twin (or --m4-dir); nothing in it is changed.
"""
import argparse
import datetime
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
M4_DIR = HERE.parent / "M4-digital-twin"
DEFAULT_VIDEO = HERE / "videos" / "Bilinen_Hareket_Module3.MOV"
HOST = "127.0.0.1"
READY_TEXT = "Waiting for a client"   # track.py prints this once its TCP server is open
START_TIMEOUT_S = 60                  # Module 3 opening the video and its server
STOP_WAIT_S = 15                      # a program asked to stop, before it is ended
STATUS_WAIT_S = 10                    # Module 4 catching up with the last records
_PRINT = threading.Lock()


class DemoError(Exception):
    pass


def say(text):
    """Print one line (from any thread), even where the terminal cannot show every character."""
    with _PRINT:
        try:
            print(text, flush=True)
        except UnicodeEncodeError:
            enc = getattr(sys.stdout, "encoding", None) or "ascii"
            print(text.encode(enc, "replace").decode(enc), flush=True)


def port_free(port, host=HOST):
    """True if a server could listen on the port now (bound the way track.py binds it)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


class Child:
    """A program run with this Python. Its output is shown line by line, tagged [M3] or [M4]."""

    def __init__(self, tag, argv, cwd, ready_text=None):
        self.tag, self.ready_text, self.ready = tag, ready_text, threading.Event()
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        self.proc = subprocess.Popen([sys.executable, "-u", *argv], cwd=str(cwd), env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.reader = threading.Thread(target=self._echo, name=f"demo-{tag}", daemon=True)
        self.reader.start()

    def _echo(self):
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if self.ready_text and self.ready_text in line:
                self.ready.set()
            say(f"[{self.tag}] {line}")

    def running(self):
        return self.proc.poll() is None

    def stop(self):
        """Ask it to stop as Ctrl+C would. Windows cannot send that to one program, so it is ended."""
        if self.running():
            if os.name == "nt":
                self.proc.terminate()
            else:
                self.proc.send_signal(signal.SIGINT)

    def wait(self, timeout_s):
        """Wait for it to end (ending it after timeout_s); returns its exit code."""
        deadline = time.monotonic() + timeout_s
        try:
            while self.running() and time.monotonic() < deadline:
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass
        if self.running():
            self.proc.kill()
        self.proc.wait(5)
        self.reader.join(2)
        return self.proc.returncode


def fetch_status(port):
    """Module 4's /api/status (http.client goes straight to the port, never through a proxy)."""
    conn = http.client.HTTPConnection(HOST, port, timeout=3)
    try:
        conn.request("GET", "/api/status")
        r = conn.getresponse()
        body = r.read()
        if r.status != 200:
            raise OSError(f"HTTP {r.status}")
        return json.loads(body.decode("utf-8"))
    finally:
        conn.close()


def m3_state(status):
    return next((p for p in (status or {}).get("producers") or [] if p.get("key") == "m3"), None)


def report(port, folder, m3_code):
    """Ask Module 4 what it got from Module 3, print it, save it in the trial folder. True if all is well."""
    path = folder / "measurements.jsonl"
    records = len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0
    status, error, deadline = None, None, time.monotonic() + STATUS_WAIT_S
    while True:
        try:
            status, error = fetch_status(port), None
        except (OSError, ValueError) as e:
            error = e
        state = m3_state(status)
        if (state and state.get("lines", 0) >= records) or time.monotonic() > deadline:
            break
        time.sleep(0.2)
    if m3_code != 0:
        say("Module 3 ended with an error (see its output above).")
    if status is None:
        say(f"Could not ask Module 4 for its status ({error}).")
        return False
    if folder.is_dir():
        (folder / "m4_status.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    state = m3_state(status) or {}
    got, contract, rejected = state.get("lines", 0), state.get("contract"), status.get("rejections") or []
    say(f"Module 4 received {got} of {records} records from Module 3; contract: {contract}; "
        f"rejections: {len(rejected)}.")
    for r in rejected[:5]:
        say(f"  rejected: {r}")
    if folder.is_dir():
        say(f"Saved Module 4's status to {folder / 'm4_status.json'}")
    return m3_code == 0 and records > 0 and got == records and contract == "ready" and not rejected


def check(args):
    """Everything that can be checked before anything starts. Returns (video, Module 4 folder, trial folder)."""
    video = Path(args.video).resolve() if args.video else DEFAULT_VIDEO
    if not video.is_file():
        raise DemoError(f"No video at {args.video or video}.")
    m4 = Path(args.m4_dir).resolve()
    if not (m4 / "app" / "__main__.py").is_file():
        raise DemoError(f"Module 4 is not in {m4}; give its folder with --m4-dir.")
    if args.m3_port == args.dashboard_port:
        raise DemoError("Module 3 and the dashboard need different ports.")
    for port, what in ((args.m3_port, "Module 3's TCP port (--m3-port)"),
                       (args.dashboard_port, "the dashboard's port (--dashboard-port)")):
        if not 1 <= port <= 65535:
            raise DemoError(f"{what} must be 1-65535.")
        if not port_free(port):
            raise DemoError(f"Port {port}, {what}, is busy: an earlier run may still be open. Close it or "
                            "choose another port.")
    trial_id = args.trial_id or datetime.datetime.now().strftime("demo_%Y%m%d_%H%M%S")
    folder = Path(args.out).resolve() / trial_id
    if folder.exists():
        raise DemoError(f"{folder} already exists. Choose another --trial-id.")
    return video, m4, folder


def run(args):
    video, m4_dir, folder = check(args)
    url = f"http://{HOST}:{args.dashboard_port}"
    m3_argv = [str(HERE / "track.py"), "--simulate-live", str(video), "--ref-mm", str(args.ref_mm),
               "--zero-at", str(args.zero_at), "--no-window", "--publish", f"{HOST}:{args.m3_port}",
               "--wait-for-client", "--out", str(folder.parent), "--trial-id", folder.name]
    if args.no_raw:
        m3_argv.append("--no-raw")
    m4_argv = ["-m", "app", "--live", "--m3", f"{HOST}:{args.m3_port}", "--host", HOST,
               "--port", str(args.dashboard_port)]
    m3 = m4 = None
    interrupted = False
    try:
        say(f"Starting Module 3 on {video.name}, played in real time as if it were a camera ...")
        m3 = Child("M3", m3_argv, Path.cwd(), READY_TEXT)
        deadline = time.monotonic() + START_TIMEOUT_S
        while not m3.ready.is_set() and m3.running() and time.monotonic() < deadline:
            time.sleep(0.1)
        if not m3.ready.is_set():
            raise DemoError("Module 3 did not start (see its output above).")
        say(f"Starting Module 4's dashboard in live mode, reading Module 3 at {HOST}:{args.m3_port} ...")
        m4 = Child("M4", m4_argv, m4_dir)
        say(f"Dashboard: {url}  (open it in a browser; Ctrl+C stops both programs)")
        while m3.running():
            if not m4.running():
                raise DemoError("Module 4 stopped (see its output above).")
            time.sleep(0.2)
        ok = report(args.dashboard_port, folder, m3.wait(STOP_WAIT_S))
        if not args.stop_when_done:
            say(f"Module 3 has finished. The dashboard is still at {url}; Ctrl+C stops it.")
            while m4.running():
                time.sleep(0.2)
        return 0 if ok else 1
    except KeyboardInterrupt:          # the terminal sent Ctrl+C to both programs as well
        interrupted = True
        say("Stopping ...")
        return 0
    finally:
        for child in (m3, m4):
            if child is not None and child.running():
                if not interrupted:
                    child.stop()
                child.wait(STOP_WAIT_S)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", nargs="?", help=f"recorded video (default: videos/{DEFAULT_VIDEO.name})")
    p.add_argument("--ref-mm", type=float, default=299.0,
                   help="distance between the reference marker centres in the video (default 299)")
    p.add_argument("--zero-at", type=float, default=1.0, help="take zero from this time, s (default 1)")
    p.add_argument("--m3-port", type=int, default=5003, help="Module 3's TCP port (default 5003)")
    p.add_argument("--dashboard-port", type=int, default=8765, help="Module 4's dashboard port (default 8765)")
    p.add_argument("--m4-dir", default=str(M4_DIR), help="Module 4's folder (default ../M4-digital-twin)")
    p.add_argument("--out", default="trials", help="where Module 3's trial folder goes (default trials)")
    p.add_argument("--trial-id", help="Module 3's trial folder name (default demo_<date>_<time>)")
    p.add_argument("--no-raw", action="store_true", help="do not keep the raw frames (raw.avi)")
    p.add_argument("--stop-when-done", action="store_true",
                   help="stop the dashboard as soon as the video has ended and the status is saved")
    args = p.parse_args(argv)
    try:
        return run(args)
    except DemoError as e:
        say(f"STOPPED: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
