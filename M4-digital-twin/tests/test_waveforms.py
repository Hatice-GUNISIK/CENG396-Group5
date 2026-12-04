"""Closed-form properties of the test waveforms, checked numerically.

These guard the guards: if a waveform implementation drifts from the formula it
claims, every scenario built on it would start measuring the wrong thing while
still reporting PASS.
"""

import math
import unittest

from app import waveforms
from app.metrics import compute_metrics


def sampled(waveform, duration_ms=20000.0, step_ms=2.0):
    return [
        {"t_ms": float(t), "value": waveform.value_mm(t / 1000.0), "valid": True}
        for t in range(0, int(duration_ms) + 1, int(step_ms))
    ]


def measure(waveform, duration_ms=20000.0, window=None):
    window = window or waveform.whole_cycles_window_ms(duration_ms)
    return compute_metrics(sampled(waveform, duration_ms), waveform.name, "mm",
                           max_analysis_gap_ms=50.0, interval_ms=window)


class ClosedFormTests(unittest.TestCase):
    def test_every_catalog_entry_is_finite_and_bounded(self):
        for name in waveforms.names():
            waveform = waveforms.get(name)
            for t in (0.0, 0.37, 4.999, 5.0, 5.001, 13.3, 19.99):
                value = waveform.value_mm(t)
                self.assertTrue(math.isfinite(value), f"{name} at {t}s")
                self.assertLessEqual(abs(value), max(abs(waveform.amplitude_mm),
                                                     abs(waveform.level_mm)) + 1e-9,
                                     f"{name} exceeded its own amplitude at {t}s")

    def test_sine_rms_is_amplitude_over_root_two(self):
        result = measure(waveforms.get("sine"))
        self.assertAlmostEqual(result.peak_abs, 10.0, places=6)
        self.assertAlmostEqual(result.rms, 10.0 / math.sqrt(2.0), places=3)

    def test_square_rms_equals_amplitude(self):
        result = measure(waveforms.get("square"))
        self.assertAlmostEqual(result.peak_abs, 8.0, places=9)
        self.assertAlmostEqual(result.rms, 8.0, places=6)

    def test_triangle_and_sawtooth_rms_is_amplitude_over_root_three(self):
        for name in ("triangle", "sawtooth"):
            result = measure(waveforms.get(name))
            self.assertAlmostEqual(result.peak_abs, 9.0, places=4, msg=name)
            self.assertAlmostEqual(result.rms, 9.0 / math.sqrt(3.0), places=3, msg=name)

    def test_multitone_rms_is_root_mean_of_components(self):
        waveform = waveforms.get("multitone")
        result = measure(waveform, window=(0.0, 20000.0))      # two 10 s periods
        self.assertAlmostEqual(result.rms, math.sqrt((36.0 + 16.0) / 2.0), places=3)

    def test_constant_and_zero(self):
        constant = measure(waveforms.get("constant"), window=(0.0, 20000.0))
        self.assertAlmostEqual(constant.peak_abs, 5.0, places=9)
        self.assertAlmostEqual(constant.rms, 5.0, places=9)
        zero = measure(waveforms.get("zero"), window=(0.0, 20000.0))
        self.assertEqual(zero.peak_abs, 0.0)
        self.assertEqual(zero.rms, 0.0)
        self.assertTrue(zero.rms_available, "a flat zero signal is a result, not missing data")

    def test_step_and_pulse_energy(self):
        step = measure(waveforms.get("step"), window=(0.0, 20000.0))
        self.assertAlmostEqual(step.rms, math.sqrt(100.0 * 15.0 / 20.0), places=2)
        pulse = measure(waveforms.get("impulse"), window=(0.0, 20000.0))
        self.assertAlmostEqual(pulse.peak_abs, 12.0, places=9)
        self.assertAlmostEqual(pulse.rms, 12.0 * math.sqrt(0.2 / 20.0), places=2)

    def test_chirp_sweeps_and_stays_bounded(self):
        waveform = waveforms.get("chirp")
        self.assertAlmostEqual(measure(waveform, window=(0.0, 20000.0)).peak_abs, 10.0, places=1)
        # Zero crossings must get denser as the sweep rises.
        def crossings(a, b):
            values = [waveform.value_mm(t / 1000.0) for t in range(int(a), int(b), 2)]
            return sum(1 for x, y in zip(values, values[1:]) if x <= 0 < y or x >= 0 > y)
        self.assertGreater(crossings(15000, 20000), crossings(0, 5000))

    def test_noise_is_reproducible_and_seed_dependent(self):
        first = waveforms.get("noise")
        second = waveforms.get("noise")
        other = waveforms.get("noise", seed=99)
        times = [t / 100 for t in range(0, 500)]
        self.assertEqual([first.value_mm(t) for t in times],
                         [second.value_mm(t) for t in times])
        self.assertNotEqual([first.value_mm(t) for t in times],
                            [other.value_mm(t) for t in times])

    def test_whole_cycle_window_trims_to_complete_periods(self):
        self.assertEqual(waveforms.get("sine").whole_cycles_window_ms(20500.0), (0.0, 20000.0))
        self.assertEqual(waveforms.get("square").whole_cycles_window_ms(20500.0), (0.0, 20000.0))
        self.assertEqual(waveforms.get("noise").whole_cycles_window_ms(20500.0), (0.0, 20500.0))

    def test_unknown_waveform_is_refused(self):
        with self.assertRaises(ValueError):
            waveforms.get("earthquake")


if __name__ == "__main__":
    unittest.main()


class IzmitRecordTests(unittest.TestCase):
    """The real 1999 Izmit record (PEER RSN1165, IZT 90°), scaled to the model."""

    def test_peak_equals_amplitude_and_the_record_ends(self):
        from app import waveforms
        for amplitude in (5.0, 10.0):
            wave = waveforms.get("izmit1999", amplitude_mm=amplitude)
            values = [wave.value_mm(i / 200.0) for i in range(0, 6400)]
            self.assertAlmostEqual(max(abs(v) for v in values), amplitude, places=6)
            self.assertEqual(max(abs(v) for v in values[6000:]), 0.0)
            self.assertEqual(wave.value_mm(0.0), 0.0)

    def test_acceleration_is_the_recordings_own_and_matches_the_displacement(self):
        import statistics
        from app import waveforms
        wave = waveforms.get("izmit1999", amplitude_mm=10.0)
        h = 0.02
        times = [i * 0.1 for i in range(10, 280)]
        numeric = [(wave.value_mm(t + h) - 2 * wave.value_mm(t) + wave.value_mm(t - h)) / h / h / 1000
                   for t in times]
        recorded = [sum(wave.acceleration_m_s2(t + k * 0.005) for k in range(-4, 5)) / 9 for t in times]
        self.assertGreater(statistics.correlation(numeric, recorded), 0.95)


class RealRecordTests(unittest.TestCase):
    """Every real earthquake record: scaled to Amplitude, at rest outside the
    recording, and its acceleration agrees with its displacement."""

    def test_each_record_peaks_at_amplitude_and_ends_at_rest(self):
        from app import waveforms
        for name in waveforms.REAL_RECORDS:
            with self.subTest(name):
                seconds = waveforms.record_seconds(name)
                wave = waveforms.get(name, amplitude_mm=8.0)
                values = [wave.value_mm(i / 200.0) for i in range(0, int(seconds * 200) + 400)]
                self.assertAlmostEqual(max(abs(v) for v in values), 8.0, places=6)
                self.assertEqual(wave.value_mm(0.0), 0.0)
                self.assertEqual(wave.value_mm(seconds + 1.0), 0.0)

    def test_acceleration_matches_the_displacement(self):
        import statistics
        from app import waveforms
        for name in ("maras2023", "istanbul2025"):
            with self.subTest(name):
                wave = waveforms.get(name, amplitude_mm=10.0)
                h = 0.02
                end = waveforms.record_seconds(name) - 1.0
                times = [i * 0.1 for i in range(10, int(end * 10))]
                numeric = [(wave.value_mm(t + h) - 2 * wave.value_mm(t) + wave.value_mm(t - h)) / h / h / 1000
                           for t in times]
                recorded = [sum(wave.acceleration_m_s2(t + k * 0.005) for k in range(-4, 5)) / 9
                            for t in times]
                self.assertGreater(statistics.correlation(numeric, recorded), 0.9)


class MenuTests(unittest.TestCase):
    def test_menu_offers_only_the_chosen_waveforms(self):
        from app import waveforms
        self.assertEqual(waveforms.names(),
                         ["sine", "multitone", "chirp", "noise",
                          "izmit1999", "maras2023", "istanbul2025"])

    def test_removed_signals_are_refused_as_mock_input(self):
        from app.config import AppConfig, ConfigError
        for name in ("zero", "constant", "square", "triangle", "sawtooth", "step", "impulse"):
            with self.subTest(name):
                config = AppConfig()
                config.simulated_waveform = name
                with self.assertRaises(ConfigError):
                    config.validate()
