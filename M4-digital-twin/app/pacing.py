"""Pausable playback clock for the mock simulation and replay.

Pausing freezes the source's own time axis: while paused nothing is produced,
and on resume the source continues from the exact sample where it stopped -
no jump, no catch-up burst. The dashboard's health clock uses the same frozen
time, so a deliberate pause is never reported as a stale or dropped stream.

Live data cannot be paused: another module's sensor keeps moving whether or
not this dashboard is watching.
"""

from __future__ import annotations

import threading
import time


class PlaybackClock:
    def __init__(self, monotonic=time.monotonic):
        self._monotonic = monotonic
        self._cond = threading.Condition()
        self._origin = monotonic()
        self._paused_total = 0.0
        self._paused_at = None

    # -- control -----------------------------------------------------------
    @property
    def paused(self) -> bool:
        with self._cond:
            return self._paused_at is not None

    def pause(self) -> bool:
        """Freeze time. Returns False if it was already paused."""
        with self._cond:
            if self._paused_at is not None:
                return False
            self._paused_at = self._monotonic()
            self._cond.notify_all()
            return True

    def resume(self) -> bool:
        """Continue from where time was frozen. Returns False if not paused."""
        with self._cond:
            if self._paused_at is None:
                return False
            self._paused_total += self._monotonic() - self._paused_at
            self._paused_at = None
            self._cond.notify_all()
            return True

    # -- reading -----------------------------------------------------------
    def elapsed_s(self) -> float:
        """Seconds of playback so far; does not advance while paused."""
        with self._cond:
            now = self._paused_at if self._paused_at is not None else self._monotonic()
            return now - self._origin - self._paused_total

    def now_ms(self) -> float:
        """A monotonic millisecond clock that stands still while paused."""
        return self.elapsed_s() * 1000.0

    # -- waiting -----------------------------------------------------------
    def wait_until(self, due_s: float, should_stop=lambda: False) -> bool:
        """Block until playback time reaches due_s.

        Returns False if should_stop() became true first. Sleeps in short
        slices so a stop request or a pause is noticed promptly.
        """
        while True:
            if should_stop():
                return False
            with self._cond:
                if self._paused_at is not None:
                    self._cond.wait(timeout=0.1)
                    continue
                remaining = due_s - (self._monotonic() - self._origin - self._paused_total)
                if remaining <= 0:
                    return True
                # Woken early by pause(); otherwise sleep the remaining time.
                self._cond.wait(timeout=min(remaining, 0.1))
