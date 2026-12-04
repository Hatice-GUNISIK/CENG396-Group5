"""Turn a Kandilli (KOERI, network KO) accelerometer record into a waveform CSV.

The CSV has the same columns as app/data/izmit1999_izt090.csv:
t_s, displacement_cm, acceleration_g at 100 Hz.

Processing, the usual strong-motion recipe:
  counts -> m/s2 with the channel sensitivity from the station service,
  mean and trend removed, 5% taper, 0.1-25 Hz 4th-order Butterworth applied
  forward and backward (no phase shift), integrated twice to displacement with
  the same high-pass after each integration so the baseline does not drift.
  The output keeps the stretch between 0.5% and 99% of the Arias intensity,
  with 2 s of quiet before and after.

Needs obspy (pip install obspy). Only used to build the data files, not by the
dashboard itself.

    python3 tools/import_kandilli_record.py RECORD.mseed CHANNEL SENSITIVITY OUT.csv "header line" ...
"""

import sys

import numpy as np
from obspy import read
from scipy.integrate import cumulative_trapezoid
from scipy.signal import butter, sosfiltfilt

G = 9.80665


def process(path, channel, sensitivity, low_hz=0.1, high_hz=25.0):
    stream = read(path).select(channel=channel)
    stream.merge(method=1, fill_value="interpolate")
    trace = stream[0]
    dt = trace.stats.delta
    acc = trace.data.astype(float) / sensitivity
    acc -= acc.mean()
    trace.data = acc
    trace.detrend("linear")
    trace.taper(0.05)
    acc = trace.data
    sos = butter(4, [low_hz, high_hz], btype="bandpass", fs=1.0 / dt, output="sos")
    hp = butter(4, low_hz, btype="highpass", fs=1.0 / dt, output="sos")
    acc = sosfiltfilt(sos, acc)
    vel = sosfiltfilt(hp, cumulative_trapezoid(acc, dx=dt, initial=0.0))
    disp = sosfiltfilt(hp, cumulative_trapezoid(vel, dx=dt, initial=0.0))

    arias = np.cumsum(acc ** 2)
    arias /= arias[-1]
    first = max(int(np.searchsorted(arias, 0.005)) - int(2.0 / dt), 0)
    last = min(int(np.searchsorted(arias, 0.99)) + int(2.0 / dt), len(acc))
    acc, disp = acc[first:last], disp[first:last]
    # fade the ends to zero over 1 s so playback starts and stops at rest
    ramp = np.ones(len(acc))
    n = int(1.0 / dt)
    ramp[:n] = np.linspace(0.0, 1.0, n)
    ramp[-n:] = np.linspace(1.0, 0.0, n)
    disp = (disp - disp[0]) * ramp
    acc = acc * ramp
    start = trace.stats.starttime + first * dt
    return dt, acc, disp, start


def main(argv):
    path, channel, sensitivity, out = argv[1], argv[2], float(argv[3]), argv[4]
    header = argv[5:]
    dt, acc, disp, start = process(path, channel, sensitivity)
    with open(out, "w", encoding="utf-8") as stream:
        for line in header:
            stream.write(f"# {line}\n")
        stream.write(f"# First sample {start.isoformat()}Z, dt = {dt:g} s, "
                     f"{len(acc) * dt:.1f} s long.\n")
        stream.write("t_s,displacement_cm,acceleration_g\n")
        for i, (d, a) in enumerate(zip(disp, acc)):
            stream.write(f"{i * dt:.3f},{d * 100.0:.6g},{a / G:.6g}\n")
    print(f"{out}: {len(acc)} samples, {len(acc) * dt:.1f} s, "
          f"PGA {abs(acc).max() / G:.3f} g, PGD {abs(disp).max() * 100:.2f} cm")


if __name__ == "__main__":
    main(sys.argv)
