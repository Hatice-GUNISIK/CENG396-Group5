"""Deterministic test waveforms for independent module testing.

Every waveform here is invented software test input. None of it models the
physical STRATA structure, and none of it is a measurement.

The point of several waveforms is independence: Digital Twin and Analytics can be tested on its
own, with no camera, no IMU and no actuator, against inputs whose correct peak
and RMS are known in closed form. A metric that disagrees with the closed-form
value is a bug in Digital Twin and Analytics, not a property of the hardware.

Closed-form values over an integer number of cycles, zero mean:

    constant c      peak |c|            RMS |c|
    zero            peak 0              RMS 0
    sine A          peak A              RMS A / sqrt(2)
    square +/-A     peak A              RMS A
    triangle A      peak A              RMS A / sqrt(3)
    sawtooth A      peak A              RMS A / sqrt(3)
    multitone Ai    peak <= sum(Ai)     RMS sqrt(sum(Ai^2) / 2)   (distinct frequencies)

chirp, step, impulse and noise have no simple closed-form RMS over an arbitrary
window, so they report `rms_expected = None` and are checked on their other
properties instead.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

TWO_PI = 2.0 * math.pi


@dataclass(frozen=True)
class Waveform:
    """One deterministic displacement signal, in millimetres against time."""

    name: str
    amplitude_mm: float = 10.0
    frequency_hz: float = 0.7
    description: str = ""
    # multitone
    components: tuple = ()
    # chirp
    frequency_end_hz: Optional[float] = None
    sweep_seconds: float = 20.0
    # step / impulse
    event_time_s: float = 5.0
    pulse_width_s: float = 0.1
    # constant
    level_mm: float = 0.0
    # noise
    seed: int = 1

    # -- the signal ------------------------------------------------------
    def value_mm(self, t_s: float) -> float:
        kind = self.name
        a = self.amplitude_mm
        w = TWO_PI * self.frequency_hz

        if kind == "zero":
            return 0.0
        if kind == "constant":
            return self.level_mm
        if kind == "sine":
            return a * math.sin(w * t_s)
        if kind == "square":
            return a if math.sin(w * t_s) >= 0 else -a
        if kind == "triangle":
            phase = (self.frequency_hz * t_s) % 1.0
            return a * (4.0 * abs(phase - 0.5) - 1.0) * -1.0
        if kind == "sawtooth":
            phase = (self.frequency_hz * t_s) % 1.0
            return a * (2.0 * phase - 1.0)
        if kind == "multitone":
            return sum(amp * math.sin(TWO_PI * freq * t_s) for amp, freq in self.components)
        if kind == "chirp":
            # Linear frequency sweep; instantaneous phase is the integral of f(t).
            f0 = self.frequency_hz
            f1 = self.frequency_end_hz if self.frequency_end_hz is not None else f0 * 4.0
            span = max(self.sweep_seconds, 1e-9)
            progress = min(max(t_s / span, 0.0), 1.0)
            rate = (f1 - f0) / span
            phase = TWO_PI * (f0 * t_s + 0.5 * rate * min(t_s, span) ** 2)
            if t_s > span:
                phase += TWO_PI * f1 * (t_s - span)
            del progress
            return a * math.sin(phase)
        if kind == "step":
            return a if t_s >= self.event_time_s else 0.0
        if kind == "impulse":
            return a if self.event_time_s <= t_s < self.event_time_s + self.pulse_width_s else 0.0
        if kind == "noise":
            return a * _band_limited_noise(self.seed, t_s)
        if kind in REAL_RECORDS:
            rec = _record(kind)
            return a * _record_at(rec, "disp_mm", t_s) / rec["peak_mm"]
        raise ValueError(f"unknown waveform {kind!r}")

    def acceleration_m_s2(self, t_s: float) -> float:
        """Second derivative of this generated signal, in m/s2.

        Analytic for the smooth waveforms, central difference otherwise. This is
        the generator differentiating its own closed-form signal; it is NOT an
        integration or differentiation of measured data, which the design
        explicitly forbids.
        """
        if self.name in ("zero", "constant"):
            return 0.0
        if self.name == "sine":
            w = TWO_PI * self.frequency_hz
            return -(self.amplitude_mm / 1000.0) * w * w * math.sin(w * t_s)
        if self.name == "multitone":
            total = 0.0
            for amp, freq in self.components:
                w = TWO_PI * freq
                total += -(amp / 1000.0) * w * w * math.sin(w * t_s)
            return total
        if self.name in REAL_RECORDS:
            # The recording's own acceleration, scaled by the same factor as
            # its displacement (differentiating interpolated samples would
            # only produce noise).
            rec = _record(self.name)
            return self.amplitude_mm * _record_at(rec, "acc_ms2", t_s) / rec["peak_mm"]
        h = 0.001
        second = (self.value_mm(t_s + h) - 2.0 * self.value_mm(t_s) + self.value_mm(t_s - h)) / (h * h)
        return second / 1000.0

    # -- closed-form expectations ----------------------------------------
    @property
    def peak_expected_mm(self) -> Optional[float]:
        if self.name == "zero":
            return 0.0
        if self.name == "constant":
            return abs(self.level_mm)
        if self.name in ("sine", "square", "triangle", "sawtooth", "chirp", "step", "impulse") \
                or self.name in REAL_RECORDS:
            return abs(self.amplitude_mm)
        if self.name == "multitone":
            return None            # depends on phase alignment within the window
        return None

    @property
    def rms_expected_mm(self) -> Optional[float]:
        if self.name == "zero":
            return 0.0
        if self.name == "constant":
            return abs(self.level_mm)
        if self.name == "sine":
            return abs(self.amplitude_mm) / math.sqrt(2.0)
        if self.name == "square":
            return abs(self.amplitude_mm)
        if self.name in ("triangle", "sawtooth"):
            return abs(self.amplitude_mm) / math.sqrt(3.0)
        if self.name == "multitone":
            return math.sqrt(sum(amp * amp for amp, _ in self.components) / 2.0)
        return None                # chirp, step, impulse, noise

    @property
    def cycle_seconds(self) -> Optional[float]:
        if self.name in ("sine", "square", "triangle", "sawtooth") and self.frequency_hz > 0:
            return 1.0 / self.frequency_hz
        return None

    def whole_cycles_window_ms(self, duration_ms: float) -> tuple:
        """Largest window of whole cycles inside the run, so the closed-form
        RMS applies exactly rather than approximately."""
        cycle = self.cycle_seconds
        if cycle is None:
            return (0.0, duration_ms)
        cycles = math.floor((duration_ms / 1000.0) / cycle)
        if cycles < 1:
            return (0.0, duration_ms)
        return (0.0, cycles * cycle * 1000.0)

    def describe(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "display_name": self.display_name,
            "description": self.description,
            "amplitude_mm": self.amplitude_mm,
            "frequency_hz": self.frequency_hz,
            "peak_expected_mm": self.peak_expected_mm,
            "rms_expected_mm": self.rms_expected_mm,
        }

    DISPLAY_NAMES = {
        "zero": "no base motion",
        "constant": "constant offset",
        "sine": "sine",
        "square": "square wave",
        "triangle": "triangle wave",
        "sawtooth": "sawtooth wave",
        "multitone": "two frequencies at once",
        "chirp": "frequency sweep",
        "step": "step",
        "impulse": "short pulse",
        "noise": "random shaking (0.2-2 Hz)",
        "izmit1999": "İzmit 1999 earthquake (real record)",
        "maras2023": "Kahramanmaraş 2023 earthquake (real record)",
        "istanbul2025": "İstanbul 2025 earthquake (real record)",
    }

    @property
    def display_name(self) -> str:
        return self.DISPLAY_NAMES.get(self.name, self.name)

    @property
    def uses_frequency(self) -> bool:
        return self.name in ("sine", "square", "triangle", "sawtooth")

    @property
    def uses_amplitude(self) -> bool:
        return self.name not in ("zero", "constant", "noise")

    @property
    def label(self) -> str:
        if self.name == "multitone":
            parts = " + ".join(f"{a:g}mm@{f:g}Hz" for a, f in self.components)
            return f"multitone ({parts})"
        if self.name == "chirp":
            end = self.frequency_end_hz if self.frequency_end_hz is not None else self.frequency_hz * 4
            return f"chirp {self.frequency_hz:g}->{end:g}Hz, {self.amplitude_mm:g}mm"
        if self.name == "constant":
            return f"constant {self.level_mm:g}mm"
        if self.name == "zero":
            return "constant 0mm"
        if self.name in ("step", "impulse"):
            return f"{self.name} {self.amplitude_mm:g}mm at {self.event_time_s:g}s"
        if self.name == "noise":
            return f"noise {self.amplitude_mm:g}mm (seed {self.seed})"
        if self.name in REAL_RECORDS:
            return f"{REAL_RECORDS[self.name]['short']}, peak {self.amplitude_mm:g}mm"
        return f"{self.name} {self.amplitude_mm:g}mm @ {self.frequency_hz:g}Hz"


# Real ground motion. Each file holds processed ground displacement (cm) and
# acceleration (g) of one recorded horizontal component. Displacement and
# acceleration are scaled by one factor so the peak displacement equals the
# chosen amplitude; shape and timing are the recording's own.
REAL_RECORDS = {
    "izmit1999": {
        "file": "izmit1999_izt090.csv",
        "short": "Izmit 1999 (IZT 90°)",
    },
    "maras2023": {
        "file": "maras2023_khmn_n.csv",
        "short": "Kahramanmaras 2023 (KHMN N-S)",
    },
    "istanbul2025": {
        "file": "istanbul2025_silv_e.csv",
        "short": "Istanbul 2025 (SILV E-W)",
    },
}
_RECORDS: dict = {}


def _record(name: str) -> dict:
    if name not in _RECORDS:
        import os
        path = os.path.join(os.path.dirname(__file__), "data", REAL_RECORDS[name]["file"])
        t, disp_mm, acc_ms2 = [], [], []
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                if not line.strip() or line.startswith("#") or line.startswith("t_s"):
                    continue
                a, b, c = line.split(",")
                t.append(float(a)); disp_mm.append(float(b) * 10.0); acc_ms2.append(float(c) * 9.80665)
        _RECORDS[name] = dict(dt=t[1] - t[0], disp_mm=disp_mm, acc_ms2=acc_ms2,
                              peak_mm=max(abs(v) for v in disp_mm), seconds=t[-1])
    return _RECORDS[name]


def record_seconds(name: str) -> float:
    return _record(name)["seconds"]


def _record_at(rec: dict, series: str, t_s: float) -> float:
    values = rec[series]
    if t_s <= 0.0 or t_s >= rec["seconds"]:
        return 0.0
    x = t_s / rec["dt"]
    i = int(x)
    frac = x - i
    return values[i] * (1.0 - frac) + values[min(i + 1, len(values) - 1)] * frac


_NOISE_CACHE: dict = {}


def _noise_components(seed: int):
    """Eight random tones between 0.2 and 2 Hz - the band a hand-shaken table
    actually produces - weighted towards the slow end, as manual shaking is."""
    import random
    if seed not in _NOISE_CACHE:
        rng = random.Random(seed)
        parts = []
        for _ in range(8):
            freq = rng.uniform(0.2, 2.0)
            parts.append((1.0 / freq, freq, rng.uniform(0.0, TWO_PI)))
        total = sum(weight for weight, _, _ in parts)
        _NOISE_CACHE[seed] = [(weight / total, freq, phase) for weight, freq, phase in parts]
    return _NOISE_CACHE[seed]


def _band_limited_noise(seed: int, t_s: float) -> float:
    """Reproducible random-looking motion in [-1, 1]. Smooth, unlike white noise:
    a value that jumps every millisecond is not something a shaking table makes,
    and would only show how a late controller fails at frequencies no trial uses."""
    return sum(w * math.sin(TWO_PI * f * t_s + p) for w, f, p in _noise_components(seed))


def _deterministic_noise(seed: int, t_s: float) -> float:
    """Reproducible pseudo-random value in [-1, 1] from (seed, time).

    A hash rather than an RNG stream, so the value at a given time is the same
    no matter which sample asks for it or in what order. Reproducibility is the
    whole point of a test fixture.
    """
    key = (seed * 1_000_003) ^ int(round(t_s * 1000.0)) * 2_654_435_761
    key &= 0xFFFFFFFF
    key = (key ^ (key >> 16)) * 0x45D9F3B & 0xFFFFFFFF
    key = (key ^ (key >> 16)) * 0x45D9F3B & 0xFFFFFFFF
    key = key ^ (key >> 16)
    return (key / 0xFFFFFFFF) * 2.0 - 1.0


# The waveforms offered in the dashboard and on the command line.
CATALOG = {
    "sine": Waveform(name="sine", amplitude_mm=10.0, frequency_hz=1.0,
                     description="Single frequency. The reference case: RMS = A/sqrt(2)."),
    "multitone": Waveform(name="multitone", components=((6.0, 0.5), (4.0, 1.3)),
                          amplitude_mm=10.0, frequency_hz=0.5,
                          description="Two frequencies at once. RMS = sqrt(sum(Ai^2)/2)."),
    "chirp": Waveform(name="chirp", amplitude_mm=10.0, frequency_hz=0.2,
                      frequency_end_hz=2.5, sweep_seconds=20.0,
                      description="Frequency sweep. Shows how the view and charts behave across a band."),
    "noise": Waveform(name="noise", amplitude_mm=10.0, seed=20261204,
                      description="Random-looking motion in the 0.2-2 Hz band of hand shaking. "
                                  "Reproducible across runs."),
    "izmit1999": Waveform(name="izmit1999", amplitude_mm=10.0,
                          description="Real ground motion of the 17 August 1999 Izmit earthquake, "
                                      "Izmit station, 90° component (PEER NGA-West2 RSN1165). "
                                      "Scaled so its largest displacement equals Amplitude; timing "
                                      "is the recording's own: 30 s, strongest from 3 s to 16 s. "
                                      "Press R to play it again."),
    "maras2023": Waveform(name="maras2023", amplitude_mm=10.0,
                          description="Real ground motion of the 6 February 2023 Kahramanmaras "
                                      "(Pazarcik) Mw 7.8 earthquake, Kandilli station KHMN in "
                                      "Pazarcik, north-south component (network KO). Scaled so its "
                                      "largest displacement equals Amplitude; timing is the "
                                      "recording's own. Press R to play it again."),
    "istanbul2025": Waveform(name="istanbul2025", amplitude_mm=10.0,
                             description="Real ground motion of the 23 April 2025 Istanbul "
                                         "(off Silivri) Mw 6.2 earthquake, Kandilli station SILV "
                                         "in Silivri, east-west component (network KO). Scaled so "
                                         "its largest displacement equals Amplitude; timing is "
                                         "the recording's own. Press R to play it again."),
}

# Closed-form signals kept only for verifying the metrics (tests and
# verification scenarios). They are not offered as mock inputs.
TEST_SIGNALS = {
    "zero": Waveform(name="zero", amplitude_mm=0.0,
                     description="No base motion. Checks that a valid 0.0 is a measurement, not missing data."),
    "constant": Waveform(name="constant", level_mm=5.0,
                         description="Static offset. Peak and RMS must both equal the offset."),
    "square": Waveform(name="square", amplitude_mm=8.0, frequency_hz=0.5,
                       description="Hard reversals. RMS = A; stresses the IMU channel with large accelerations."),
    "triangle": Waveform(name="triangle", amplitude_mm=9.0, frequency_hz=0.8,
                         description="Linear ramps. RMS = A/sqrt(3)."),
    "sawtooth": Waveform(name="sawtooth", amplitude_mm=9.0, frequency_hz=0.8,
                         description="Ramp with one discontinuity per cycle. RMS = A/sqrt(3)."),
    "step": Waveform(name="step", amplitude_mm=10.0, event_time_s=5.0,
                     description="Sudden offset. Checks transient handling and chart continuity."),
    "impulse": Waveform(name="impulse", amplitude_mm=12.0, event_time_s=5.0, pulse_width_s=0.2,
                        description="Short pulse. Peak must be caught even though RMS stays small."),
}


def get(name: str, **overrides) -> Waveform:
    base = CATALOG.get(name) or TEST_SIGNALS.get(name)
    if base is None:
        raise ValueError(f"unknown waveform {name!r}; available: {', '.join(CATALOG)}")
    return Waveform(**{**base.__dict__, **overrides}) if overrides else base


def names() -> list:
    return list(CATALOG)
