"""Configuration (F01).

Validate before a trial starts rather than discovering a bad channel map in the
middle of one. Defaults are development defaults; none of them is a measured
performance claim.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

from .clockmap import ClockMap, ClockRegistry

# The M4-digital-twin folder. A relative replay path is looked up here too,
# so test-data/m3/Durgun.jsonl works wherever the server was started from.
MODULE_ROOT = Path(__file__).resolve().parent.parent
TEST_DATA_DIR = MODULE_ROOT / "test-data"
EXAMPLES_DIR = MODULE_ROOT / "examples"
REPLAY_SUFFIXES = (".jsonl", ".ndjson")


def resolve_replay_path(path) -> Path:
    """The replay file on disk: as given, or relative to the module folder."""
    given = Path(str(path)).expanduser()
    if given.is_absolute() or given.is_file():
        return given
    return MODULE_ROOT / given


def replay_files() -> list:
    """Files offered in the dashboard's Replay list, as paths relative to the
    module folder: other modules' test outputs first, then our own examples."""
    groups = (
        (TEST_DATA_DIR / "m3", "Module 3 · camera"),
        (TEST_DATA_DIR / "m2", "Module 2 · IMU"),
        (TEST_DATA_DIR, "Test data"),
        (EXAMPLES_DIR, "Examples"),
    )
    found = []
    for folder, group in groups:
        if not folder.is_dir():
            continue
        for item in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if item.is_file() and item.suffix in REPLAY_SUFFIXES:
                found.append({
                    "path": item.relative_to(MODULE_ROOT).as_posix(),
                    "name": item.stem.replace("_", " "),
                    "group": group,
                    "bytes": item.stat().st_size,
                })
    return found


class ConfigError(ValueError):
    pass


# Per-sensor accelerometer offsets for the "sensor errors" switch, in m/s2.
SENSOR_ERROR_BIAS = (("BASE", 0.012), ("STAGE", -0.008), ("FLOOR_2", 0.015), ("FLOOR_3", 0.02))

@dataclass
class ViewConfig:
    px_per_mm: float = 6.0
    exaggerated: bool = True
    floor_height_px: float = 54.0
    window_span_ms: float = 20000.0


@dataclass
class AcceptanceConfig:
    stale_after_ms: float = 750.0
    max_analysis_gap_ms: float = 250.0
    min_coverage: float = 0.6
    buffer_capacity: int = 4000
    ui_update_hz: float = 30.0          # browser updates per second (camera rate)
    near_zero_baseline_mm: float = 0.2


@dataclass
class AppConfig:
    # simulated: "mock simulation" - generated input, simulated stabilizer.
    # live:      real producers over their transports; nothing is generated.
    # replay:    a recorded file played back with its original provenance.
    source_mode: str = "simulated"
    replay_path: Optional[str] = None
    replay_speed: float = 1.0
    replay_recorded_origin: str = "synthetic"
    # Play only part of the replay file (ms from its first record); set when a
    # record is loaded so OFF and ON cover the same stretch of shaking.
    replay_start_ms: Optional[float] = None
    replay_end_ms: Optional[float] = None
    trial_root: str = "~/strata-trials"
    # OFF/ON record pairs. Empty means the records/ folder next to app/.
    records_root: str = ""
    # Live producers: {"m3": {"host": "...", "port": 5003, "enabled": true}, ...}
    # Ports are placeholders until the group agrees them.
    live_producers: dict = field(default_factory=lambda: {
        "m3": {"host": "127.0.0.1", "port": 5003, "enabled": True},
        "m1": {"host": "127.0.0.1", "port": 5001, "enabled": False},
        "m2": {"host": "127.0.0.1", "port": 5002, "enabled": False},
    })
    host: str = "127.0.0.1"
    port: int = 8765
    simulated_control_on: bool = True
    simulated_base_amplitude_mm: float = 10.0
    simulated_frequency_hz: float = 0.7
    simulated_waveform: str = "sine"
    # The mock stabilizer: what fraction of the base motion it cancels, and how
    # late. Illustrative settings for the simulation, not measured properties.
    mock_control_gain: float = 0.85
    mock_control_latency_ms: float = 40.0
    # The dashboard starts with the simulation or replay waiting for the
    # operator (Space or the play button). Library use and tests keep the old
    # behaviour of running at once.
    start_paused: bool = False
    # Live fault switches, for demonstrating the failure handling on screen.
    # A switched-on fault holds until it is switched off.
    fault_marker_loss: bool = False
    fault_reference_loss: bool = False
    fault_imu_dropout: bool = False
    fault_imu_saturation: bool = False
    fault_duplicates: bool = False
    fault_unmapped_imu_clock: bool = False
    fault_sensor_errors: bool = False
    view: ViewConfig = field(default_factory=ViewConfig)
    acceptance: AcceptanceConfig = field(default_factory=AcceptanceConfig)

    # Development clock maps. The generator owns every synthetic clock, so an
    # exact identity map is honest here. Real hardware needs an agreed,
    # measured mapping before any cross-source claim.
    clock_maps: tuple = (
        ("sim_identity", ("cv_sim", "imu_sim", "m1_sim"), 1.0, 0.0,
         "generator-controlled common synthetic time", 0.0),
    )

    def validate(self) -> "AppConfig":
        if self.source_mode not in ("simulated", "replay", "live"):
            raise ConfigError(f"unknown source_mode {self.source_mode!r}")
        if self.source_mode == "live":
            if not any(p.get("enabled", True) for p in self.live_producers.values()):
                raise ConfigError("live mode needs at least one enabled producer")
        for key, spec in self.live_producers.items():
            if key not in ("m1", "m2", "m3"):
                raise ConfigError(f"unknown live producer {key!r}; expected m1, m2 or m3")
            if not isinstance(spec, dict) or not spec.get("host"):
                raise ConfigError(f"live producer {key} needs a host")
            port = spec.get("port")
            if not isinstance(port, int) or not 1 <= port <= 65535:
                raise ConfigError(f"live producer {key} needs a port 1-65535")
        if self.source_mode == "replay":
            if not self.replay_path:
                raise ConfigError("replay mode needs replay_path")
            if not resolve_replay_path(self.replay_path).is_file():
                raise ConfigError(f"replay file not found: {self.replay_path}")
            if self.replay_recorded_origin not in ("live", "synthetic"):
                raise ConfigError("replay_recorded_origin must be live or synthetic")
        if self.replay_speed <= 0:
            raise ConfigError("replay_speed must be positive")
        if not 1 <= self.port <= 65535:
            raise ConfigError("port out of range")
        if self.view.px_per_mm <= 0:
            raise ConfigError("px_per_mm must be positive")
        if not 0.0 <= self.acceptance.min_coverage <= 1.0:
            raise ConfigError("min_coverage must be within 0..1")
        if self.acceptance.max_analysis_gap_ms <= 0:
            raise ConfigError("max_analysis_gap_ms must be positive")
        if self.acceptance.buffer_capacity < 10:
            raise ConfigError("buffer_capacity is too small to display anything")
        if not (math.isfinite(self.simulated_base_amplitude_mm)
                and 0.0 <= self.simulated_base_amplitude_mm <= 40.0):
            raise ConfigError("amplitude must be within 0..40 mm")
        if not (math.isfinite(self.simulated_frequency_hz)
                and 0.05 <= self.simulated_frequency_hz <= 5.0):
            raise ConfigError("frequency must be within 0.05..5 Hz")
        if not 0.0 <= self.mock_control_gain <= 1.5:
            raise ConfigError("mock_control_gain must be within 0..1.5")
        if not 0.0 <= self.mock_control_latency_ms <= 500.0:
            raise ConfigError("mock_control_latency_ms must be within 0..500")
        from .waveforms import names as waveform_names
        if self.simulated_waveform not in waveform_names():
            raise ConfigError(
                f"unknown waveform {self.simulated_waveform!r}; "
                f"available: {', '.join(waveform_names())}")
        return self

    def build_waveform(self):
        from . import waveforms
        overrides = {}
        if self.simulated_waveform not in ("zero", "constant", "noise"):
            overrides["amplitude_mm"] = self.simulated_base_amplitude_mm
        if self.simulated_waveform in ("sine", "square", "triangle", "sawtooth"):
            overrides["frequency_hz"] = self.simulated_frequency_hz
        return waveforms.get(self.simulated_waveform, **overrides)

    def build_faults(self):
        """Turn the live switches into a fault plan.

        A switched-on fault is continuous: it holds from the moment it is
        switched on until it is switched off, the way a real occlusion or a
        pulled cable does. Switching does not restart the generator, so the
        charts show the healthy signal, the fault, and the recovery on one
        timeline.
        """
        from .faults import NONE as NO_FAULTS, FaultPlan, UNTIL_CLEARED
        marker_loss = (("FLOOR_3", 0.0, UNTIL_CLEARED),) if self.fault_marker_loss else ()
        reference_loss = (0.0, UNTIL_CLEARED) if self.fault_reference_loss else None
        dropout = (("imu_sim", 0.0, UNTIL_CLEARED),) if self.fault_imu_dropout else ()
        unmapped = ("imu_sim",) if self.fault_unmapped_imu_clock else ()
        plan = FaultPlan(
            marker_loss=marker_loss, reference_loss=reference_loss,
            source_dropout=dropout,
            # Low on purpose: the generated roof acceleration is small, and a
            # switch that never trips demonstrates nothing.
            imu_saturation_limit=0.03 if self.fault_imu_saturation else None,
            duplicate_every=10 if self.fault_duplicates else None,
            unmapped_sources=unmapped,
            # Typical for a low-cost MEMS accelerometer and a sub-pixel marker
            # fit; the bias differs per sensor, as it does on real hardware.
            imu_bias_m_s2=(SENSOR_ERROR_BIAS if self.fault_sensor_errors else ()),
            imu_noise_m_s2=0.01 if self.fault_sensor_errors else 0.0,
            cv_noise_mm=0.05 if self.fault_sensor_errors else 0.0,
            notes="live demonstration switches",
        )
        has_any = (marker_loss or reference_loss or dropout or unmapped
                   or self.fault_imu_saturation or self.fault_duplicates
                   or self.fault_sensor_errors)
        return plan if has_any else NO_FAULTS

    def clock_sources(self) -> tuple:
        mapped = ["cv_sim", "m1_sim"]
        if not self.fault_unmapped_imu_clock:
            mapped.insert(1, "imu_sim")
        return tuple(mapped)

    def clock_registry(self) -> ClockRegistry:
        registry = ClockRegistry()
        mapped = self.clock_sources()
        for map_id, sources, scale, offset, method, uncertainty in self.clock_maps:
            kept = tuple(s for s in sources if s in mapped)
            if not kept:
                continue
            registry.register(
                ClockMap(map_id=map_id, sources=kept, scale=scale,
                         offset_ms=offset, method=method, uncertainty_ms=uncertainty)
            )
        return registry

    def producer_specs(self):
        from .adapters.live import ProducerSpec
        return [ProducerSpec(key=k, host=v["host"], port=int(v["port"]),
                             enabled=bool(v.get("enabled", True)))
                for k, v in sorted(self.live_producers.items(), key=lambda kv: kv[0], reverse=True)]

    def records_root_path(self) -> Path:
        if self.records_root:
            return Path(self.records_root).expanduser()
        return Path(__file__).resolve().parent.parent / "records"

    def trial_root_path(self) -> Path:
        return Path(self.trial_root).expanduser()

    def describe(self) -> dict:
        data = asdict(self)
        data.pop("clock_maps", None)
        return data

    @classmethod
    def load(cls, path) -> "AppConfig":
        path = Path(path).expanduser()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConfigError(f"{path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise ConfigError(f"{path}: configuration must be a JSON object")
        view = ViewConfig(**raw.pop("view", {}))
        acceptance = AcceptanceConfig(**raw.pop("acceptance", {}))
        unknown = set(raw) - {f for f in cls.__dataclass_fields__ if f not in ("view", "acceptance")}
        if unknown:
            raise ConfigError(f"{path}: unknown configuration keys: {sorted(unknown)}")
        return cls(view=view, acceptance=acceptance, **raw).validate()
