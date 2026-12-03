# Digital Twin and Analytics - usage guide

Türkçe: [USAGE.tr.md](USAGE.tr.md)

This file explains how to run the Digital Twin and Analytics dashboard and what is in it. For open
items and what we need from the other modules, see `TODO.md`.

## Setup

You only need Python 3.10 or newer. No extra packages, no internet.

```sh
cd M4-digital-twin
python3 -m app
```

Then open `http://127.0.0.1:8765` in a browser. The simulation does not start by itself:
a "READY" band waits at the top until you press Space (or the ▶ button). Press Ctrl+C
in the terminal to stop the server.

If the port is taken, pick another one: `python3 -m app --port 9000`

## Three modes

Choose one from the "Mode" card on the right side of the dashboard, or from the
command line.

**Mock simulation (default).** No sensors needed. The base motion comes from a
waveform we pick, and the stabilizer is simulated with a simple model. The "MOCK
SIMULATION" label stays at the top left the whole time, so nobody can mistake this
for real measurement. Use this mode to show the module on its own.

**Live.** Data really comes from the other modules. Right now only M3 (camera) can be
read. M1 and M2 can connect, but their formats are not agreed yet, so their records
are stored without being interpreted.

```sh
python3 -m app --live --m3 127.0.0.1:5003
```

**Replay.** Plays back a file that was recorded earlier.

```sh
python3 -m app --replay examples/cv_mock.jsonl
python3 -m app --replay examples/normalized_mock.jsonl --speed 0.5
```

## What is on the screen

Top section:

- Left: a front view of the structure: table, base, stabilizer stage and three
  floors. The boxes move with the measured position. The motion is magnified so it
  is visible, and the scale is written in the title. A floor with no data is drawn
  dashed and marked "NO DATA".
- Middle: the displacement chart (mm) and the acceleration chart (m/s²), showing the
  last 20 seconds. Where data stops, the line stops too. Gaps are never filled in.
  In mock mode every layer (base, stage, floors 1-3) has an acceleration channel.
  A colour always means the same layer in both charts.
- Below the charts each channel name has a small checkbox. Untick it to hide that
  channel from the chart. The data is still recorded. The choice is remembered in the
  browser. In presentation mode (F) the checkboxes are hidden and only the selected
  channels are shown.
- Right: current values, plus peak and RMS over the last window.

Bottom section, "Stabilizer OFF vs ON" (mock mode only):

- The same base motion is computed twice, once with the stabilizer off and once with
  it on. Two small models and a chart of the roof motion are shown side by side.
- The big percentage shows how much the roof motion dropped over the last few
  seconds. The table below gives the same figure for each floor.
- The "formula predicts" line is not a measurement. It is a theoretical value
  worked out from the controller settings. If the data matches it, it says "data agrees".
- This section is tied to the live stream. If the stream stops or is paused, this
  section stops too and the header says why.

RMS is the average size of a signal. For a sine wave it is about 0.707 times the
peak. If less than 60 percent of the window has data, RMS is not computed and "—"
is shown.

## Controls

- **Space:** starts the simulation or the replay after launch, pauses it, and
  continues it from the same point. Changing a setting keeps a paused run paused and
  a running one running. Live data cannot be paused.
- **R (or the ↺ button):** reset. Goes back to t = 0 with the same settings and
  waits for Space again. Live data cannot be reset.
- **F:** presentation mode. Hides the settings column on the right.
- **Test input card:** waveform, amplitude, frequency, controller gain and latency.
  A typed number is applied by itself within a second. An invalid value is rejected
  and the simulation keeps running.
- **Inject a fault card:** a fault stays on for as long as its box is ticked. There are
  six: roof marker lost, camera reference lost, IMU feed dropped, IMU saturated,
  repeated frames, IMU clock not mapped.

## Records (OFF vs ON with real data)

A record is two runs with the same shaking: one with the stabilizer OFF, one with it
ON. Records are kept in `records/`, one folder each (`record_001/off`, `record_001/on`).

- **Create new record** (top right, Live mode only): give a name or leave it empty for
  `record_001`, `record_002` and so on. Then press **● Record** on the OFF run, shake,
  press **■ Stop**. Switch the stabilizer on Module 1, and do the same for the ON run.
  A bad run can be recorded again; the old take is moved to `_discarded/`, not deleted.
- The OFF/ON word is only a label. This dashboard does not switch the motor. If Module 1
  reports a different state than the label, the comparison says so.
- **Load record** (any mode): lists the records. Pick OFF or ON to play that run. The
  bar at the top shows the record; switch between OFF and ON there, or close it with ✕.
- While a record is loaded, the "Stabilizer OFF vs ON" section shows the two measured
  runs: RMS per floor, the reduction, and the base input of both runs. If the shaking
  was not the same (base input more than 25 % apart), a warning says so.
- `records/example_mock` is made from the mock simulation so the screen can be shown
  before the other modules are connected. It is marked as mock everywhere. To make it
  again: `python3 tools/make_example_record.py`.

## Command line examples

```sh
python3 -m app --waveform square --frequency 0.4
python3 -m app --waveform chirp --fault marker-loss --fault imu-dropout
python3 -m app --control off --amplitude 14
python3 -m app --records-root ~/Desktop/records
python3 -m app --autostart          # start at once, without waiting for Space
```

Waveforms: zero, constant, sine, square, triangle, sawtooth, multitone, chirp, step,
impulse, noise.

## Tests

Unit tests (156 tests):

```sh
python3 -m unittest discover -s tests -t .
```

The independent test suite runs 18 scenarios and one OFF/ON pair, compares each
result with a value known in advance, and writes a report:

```sh
python3 tools/run_verification.py
```

The report goes to `verification/verification-report.html`. When showing that the
module works on its own, this report is the main evidence. The scenarios range from
no motion to sine, square wave and noise. Because the inputs have answers that can
be worked out with a formula, you can check that the results are actually right.

## Folder layout

```text
app/            the application (server, data pipeline, calculations, interface)
app/adapters/   data sources: simulation, replay, live connection, M3 reader
app/web/        browser interface
contracts/      data formats and the directive sent to M2
examples/       sample recordings
records/        OFF/ON records (only the mock example is shared in git)
tests/          unit tests
tools/          test suite, sample file generator, original replay tool
verification/   latest test report
INTEGRATION.md  assumptions and open decisions about the other modules
```

## Good to know

- The dashboard sends no command to the motor or the stabilizer. It only reads.
- No number shown in mock mode is a physical measurement.
- Missing data is never shown as zero. It shows up either as a gap or as "—".
