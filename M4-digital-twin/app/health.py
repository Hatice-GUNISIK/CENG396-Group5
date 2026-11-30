"""Stream health (F08).

Connection state and measurement validity are deliberately separate: a live
camera connection can keep delivering invalid values while a marker is occluded.
"""

from __future__ import annotations

from dataclasses import dataclass, field

WAITING = "waiting"
LIVE = "live"
STALE = "stale"
DISCONNECTED = "disconnected"


@dataclass
class StreamHealth:
    source: str
    stale_after_ms: float = 750.0
    state: str = WAITING
    last_receipt_ms: float = None
    accepted: int = 0
    rejected: int = 0
    duplicates: int = 0
    invalid_measurements: int = 0
    dropped_display_items: int = 0
    last_reason: str = "no record yet"
    synchronized: bool = False
    module_status: str = "unknown"
    channels: dict = field(default_factory=dict)

    def on_accepted(self, receipt_ms: float, sample) -> None:
        self.accepted += 1
        self.last_receipt_ms = receipt_ms
        self.state = LIVE
        self.synchronized = bool(sample.synchronized)
        self.last_reason = sample.reason
        if not sample.valid:
            self.invalid_measurements += 1
        channel = self.channels.setdefault(
            sample.channel, {"valid": 0, "invalid": 0, "last_reason": ""}
        )
        channel["valid" if sample.valid else "invalid"] += 1
        channel["last_reason"] = sample.reason

    def on_rejected(self, reason: str) -> None:
        self.rejected += 1
        self.last_reason = reason

    def on_duplicate(self) -> None:
        self.duplicates += 1

    def on_disconnect(self, reason: str = "source closed") -> None:
        self.state = DISCONNECTED
        self.last_reason = reason

    def refresh(self, now_ms: float) -> str:
        if self.state in (WAITING, DISCONNECTED):
            return self.state
        if self.last_receipt_ms is None:
            self.state = WAITING
        elif now_ms - self.last_receipt_ms > self.stale_after_ms:
            self.state = STALE
        else:
            self.state = LIVE
        return self.state

    def age_ms(self, now_ms: float):
        if self.last_receipt_ms is None:
            return None
        return max(0.0, now_ms - self.last_receipt_ms)

    def snapshot(self, now_ms: float) -> dict:
        return {
            "source": self.source,
            "state": self.refresh(now_ms),
            "age_ms": self.age_ms(now_ms),
            "accepted": self.accepted,
            "rejected": self.rejected,
            "duplicates": self.duplicates,
            "invalid_measurements": self.invalid_measurements,
            "dropped_display_items": self.dropped_display_items,
            "synchronized": self.synchronized,
            "module_status": self.module_status,
            "last_reason": self.last_reason,
        }
