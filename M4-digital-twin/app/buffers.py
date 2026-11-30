"""Bounded per-channel buffers with deduplication (F09).

Buffers are capped. Overflow drops the oldest display item and increments a
visible counter; it never silently rewrites history.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ChannelBuffer:
    channel: str
    quantity: str
    unit: str
    reference_frame: str
    source: str
    capacity: int = 4000
    points: deque = field(default_factory=deque)
    dropped: int = 0
    last_valid_value: Optional[float] = None
    last_valid_t_ms: Optional[float] = None
    last_t_ms: Optional[float] = None
    last_valid: bool = True
    last_reason: str = ""
    last_confidence: Optional[float] = None

    def append(self, sample) -> None:
        if len(self.points) >= self.capacity:
            self.points.popleft()
            self.dropped += 1
        display_t = sample.trial_t_ms if sample.synchronized else sample.source_t_ms
        self.points.append(
            {
                "t_ms": display_t,
                "value": sample.value,
                "valid": sample.valid,
                "synchronized": sample.synchronized,
                "confidence": sample.confidence,
                "reason": sample.reason,
                "sequence": sample.sequence,
            }
        )
        self.last_t_ms = display_t
        self.last_valid = sample.valid
        self.last_reason = sample.reason
        self.last_confidence = sample.confidence
        if sample.valid:
            self.last_valid_value = sample.value
            self.last_valid_t_ms = display_t

    def window(self, span_ms: Optional[float] = None) -> List[dict]:
        if span_ms is None or self.last_t_ms is None:
            return list(self.points)
        cutoff = self.last_t_ms - span_ms
        return [p for p in self.points if p["t_ms"] is not None and p["t_ms"] >= cutoff]


class BufferStore:
    """All channels, keyed by (source, channel)."""

    def __init__(self, capacity: int = 4000, dedup_capacity: int = 20000):
        self.capacity = capacity
        self.channels: Dict[tuple, ChannelBuffer] = {}
        self._seen = set()
        self._seen_order = deque()
        self._dedup_capacity = dedup_capacity
        self.duplicates = 0
        self.late_samples = 0

    def accept(self, sample) -> bool:
        """Store a sample. Returns False if it is a duplicate."""
        key = sample.dedup_key
        if key in self._seen:
            self.duplicates += 1
            return False
        self._seen.add(key)
        self._seen_order.append(key)
        if len(self._seen_order) > self._dedup_capacity:
            self._seen.discard(self._seen_order.popleft())

        channel_key = (sample.source, sample.channel)
        buffer = self.channels.get(channel_key)
        if buffer is None:
            buffer = ChannelBuffer(
                channel=sample.channel,
                quantity=sample.quantity,
                unit=sample.unit,
                reference_frame=sample.reference_frame,
                source=sample.source,
                capacity=self.capacity,
            )
            self.channels[channel_key] = buffer
        display_t = sample.trial_t_ms if sample.synchronized else sample.source_t_ms
        if buffer.last_t_ms is not None and display_t is not None and display_t < buffer.last_t_ms:
            # A late record is kept in the raw log by the recorder, but the live
            # view is never rewound.
            self.late_samples += 1
            return False
        buffer.append(sample)
        return True

    def by_quantity(self, quantity: str) -> List[ChannelBuffer]:
        return [b for b in self.channels.values() if b.quantity == quantity]

    def get(self, source: str, channel: str) -> Optional[ChannelBuffer]:
        return self.channels.get((source, channel))

    def dropped_total(self) -> int:
        return sum(b.dropped for b in self.channels.values())

    def clear(self) -> None:
        self.channels.clear()
        self._seen.clear()
        self._seen_order.clear()
        self.duplicates = 0
        self.late_samples = 0
