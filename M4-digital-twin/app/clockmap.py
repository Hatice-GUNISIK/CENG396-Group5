"""Clock mapping (F07): source time -> trial time.

trial_t_ms = scale * source_t_ms + offset_ms

A stream with no approved mapping stays unsynchronized. It may be displayed on
its own labelled local timeline, but it never enters cross-source analysis.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional


@dataclass(frozen=True)
class ClockMap:
    map_id: str
    sources: tuple
    scale: float = 1.0
    offset_ms: float = 0.0
    method: str = "unspecified"
    uncertainty_ms: Optional[float] = None

    def validate(self) -> "ClockMap":
        if not self.map_id:
            raise ValueError("clock map needs an id")
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("clock map scale must be positive and finite")
        if not math.isfinite(self.offset_ms):
            raise ValueError("clock map offset must be finite")
        return self

    def apply(self, source_t_ms: float) -> float:
        return self.scale * source_t_ms + self.offset_ms


class ClockRegistry:
    """Holds the approved maps. Unknown sources are reported, never guessed."""

    def __init__(self, maps=()):
        self._by_source: Dict[str, ClockMap] = {}
        self._maps: Dict[str, ClockMap] = {}
        for clock_map in maps:
            self.register(clock_map)

    def register(self, clock_map: ClockMap) -> None:
        clock_map.validate()
        self._maps[clock_map.map_id] = clock_map
        for source in clock_map.sources:
            self._by_source[source] = clock_map

    def for_source(self, source: str) -> Optional[ClockMap]:
        return self._by_source.get(source)

    def map_time(self, source: str, source_t_ms: float):
        """Return (trial_t_ms, clock_map_id, synchronized)."""
        clock_map = self._by_source.get(source)
        if clock_map is None:
            return None, None, False
        mapped = clock_map.apply(source_t_ms)
        if not math.isfinite(mapped) or mapped < 0:
            return None, None, False
        return mapped, clock_map.map_id, True

    def describe(self) -> list:
        return [
            {
                "id": m.map_id,
                "sources": list(m.sources),
                "scale": m.scale,
                "offset_ms": m.offset_ms,
                "method": m.method,
                "uncertainty_ms": m.uncertainty_ms,
            }
            for m in self._maps.values()
        ]
