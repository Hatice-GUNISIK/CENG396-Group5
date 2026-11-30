"""Common adapter interface (F03/F04).

Every source - synthetic, replay or a future live feed - produces the same
normalized types, so the dashboard never learns a source's wire format.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, List, Optional


@dataclass
class RawRecord:
    """One source record plus everything normalization derived from it."""

    source: str
    raw: dict
    samples: List = field(default_factory=list)
    events: List = field(default_factory=list)
    source_t_ms: float = 0.0
    rejected: List[str] = field(default_factory=list)
    # Mock simulation only: the same instant with the stabilizer OFF and ON.
    ab: Optional[dict] = None


class SourceAdapter:
    source_id = "unset"
    origin = "synthetic"
    module = None
    label = "unset"

    def describe(self) -> dict:
        return {
            "id": self.source_id,
            "origin": self.origin,
            "module": self.module,
            "label": self.label,
        }

    def records(self) -> Iterator[RawRecord]:
        raise NotImplementedError

    def close(self) -> None:
        return None
