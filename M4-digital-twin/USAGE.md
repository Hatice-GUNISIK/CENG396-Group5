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

**Live.** Data really comes from the other modules. Right now only M3 (camera) is
read live. M1 and M2 can connect, but their records are stored without being
interpreted: M1's format is not agreed yet, and the M2 reader is only used for
replaying M2 files for now (it is deliberately not wired into live mode yet).

```sh
python3 -m app --live --m3 127.0.0.1:5003
```

**Replay.** Plays back a file that was recorded earlier. In the dashboard choose
**Data source → Replay (file)**; a **Replay file** list opens below it. It offers:

- **Module 3 · camera:** M3's five test runs (at rest, known motion, fast motion,
  floor marker lost, reference marker lost),
- **Module 2 · IMU:** M2's IMU capture,
- **Examples:** our own small synthetic files.

Click a file and it loads at once; press Space to play. **Other file (type a path)…**
at the bottom takes any path. A `.jsonl` or `.ndjson` file put into `test-data/`
shows up in the list after a page reload. From the command line:

```sh
python3 -m app --replay test-data/m3/Hizli_Hareket.jsonl
python3 -m app --replay examples/normalized_mock.jsonl --speed 0.5
```

## What is on the screen

Top section:

- Left: a 3D model of the rig: table, the lower base and its stops, the motorised
  upper stage, floor 1 (fixed to the stage), floor 2 and roof, with the camera markers
  and the IMU positions. Each layer moves with its measured X position and the
  columns lean as floors move apart. Drag to rotate it 360°, scroll or pinch to zoom
  (arrow keys and + / − also work); **Reset view** goes back to the start. A layer
  with no data is drawn as a dashed outline. The geometry and travel limits are
  illustrative; when motion goes past a drawn limit the title says "visual travel
  limited", and the charts keep the measured values.
- Middle: the displacement chart (mm) and the acceleration chart (m/s²), showing the
  last 20 seconds. Where data stops, the line stops too. Gaps are never filled in.
  In mock mode every layer has an acceleration channel: base, stage / floor 1 (floor 1
  is fixed to the stage, so they are one layer), floor 2 and roof.
  A colour always means the same layer in both charts.
- Below the charts each channel name has a small checkbox. Untick it to hide that
  channel from the chart. The data is still recorded. The choice is remembered in the
  browser. In presentation mode (F) the checkboxes are hidden and only the selected
  channels are shown.
- Right: current values, plus peak and RMS over the last window.

Below it, "Camera + IMU fusion": for the layer chosen in its menu, three lines of the
same displacement. Grey is the camera, dashed orange is the IMU integrated twice on
its own, coloured is the fused value the 3D view uses. Under it: how far the fused
value and the IMU alone are from the camera (RMS), and the IMU offset the fusion has
learnt. With clean mock sensors all three nearly agree; tick **realistic sensor
errors** and the IMU alone drifts tens of millimetres while the fused line stays on the
camera; tick **roof marker lost** and the fused roof keeps moving for 1 s on the IMU
before it is shown as missing.

Bottom section, "Stabilizer OFF vs ON" (mock mode only):

- The same base motion is computed twice, once with the stabilizer off and once with
  it on. The two runs are shown as two 3D models side by side (they share one view:
drag either to turn both, scroll or pinch to zoom, double-click to reset), with an
OFF/ON chart below. The chart shows
  the roof by default; pick another layer (floor 2, stage / floor 1) in the **OFF vs
  ON details** card on the right.
- The big percentage shows how much the roof motion (RMS) dropped over the last few
  seconds. The table next to it gives OFF and ON RMS for each floor, over the last
  few seconds (now) and over the whole run (run), and the transmissibility (roof ÷
  base) with the stabilizer OFF and ON.
- **Reduction over time** draws one line per floor (roof solid, floor 2 dashed,
  stage / floor 1 dotted). Click a name in its legend to hide or show that line.
- The dashed **ideal reduction** line is not a measurement. It is the value a formula
  gives from the controller settings (gain and latency), for a sine input only. The
  details card shows it as a number and says "✓ data agrees" when the simulation
  matches it.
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
  seven: roof marker lost, camera reference lost, IMU feed dropped, IMU saturated,
  repeated frames, IMU clock not mapped, realistic sensor errors (IMU offset and
  noise, camera noise).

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

## Waveforms in mock mode

- **sine**, **multitone** (two frequencies at once), **chirp** (frequency sweep),
  **noise** (random shaking)
- Three real earthquake records: **İzmit 1999**, **Kahramanmaraş 2023** (Pazarcık
  station) and **İstanbul 2025** (Silivri station). Each is scaled so its largest
  displacement equals Amplitude; press R to play it again from the start. Sources and
  processing are in the README.

A real record looks gentler than a sine of the same amplitude: its largest
displacement is one short pulse and most of the record is well below it.

## Command line examples

```sh
python3 -m app --waveform maras2023 --amplitude 10
python3 -m app --waveform chirp --fault marker-loss --fault imu-dropout
python3 -m app --control off --amplitude 14
python3 -m app --records-root ~/Desktop/records
python3 -m app --autostart          # start at once, without waiting for Space
```

Waveform names on the command line: `sine`, `multitone`, `chirp`, `noise`,
`izmit1999`, `maras2023`, `istanbul2025`. The verification scenarios still use their
own closed-form test signals (no motion, constant, square, triangle, sawtooth, step,
short pulse); those are not offered as mock inputs.

## Tests

Unit tests (165 tests):

```sh
python3 -m unittest discover -s tests -t .
```

The independent test suite runs 19 scenarios and one OFF/ON pair, compares each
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
app/adapters/   data sources: simulation, replay, live connection, M3 and M2 readers
app/data/       the three earthquake records
app/web/        browser interface
contracts/      internal data formats (JSON schemas)
examples/       sample recordings
test-data/      the other modules' real test outputs (offered in Replay)
screenshots/    dashboard screenshots for the presentation
records/        OFF/ON records (only the mock example is shared in git)
tests/          unit tests
tools/          test suite, sample file generator, original replay tool
verification/   latest test report
EXPECTATIONS.md what we expect from M1, M2 and M3 and how we coordinate
INTEGRATION.md  assumptions and open decisions about the other modules
```

## Good to know

- The dashboard sends no command to the motor or the stabilizer. It only reads.
- No number shown in mock mode is a physical measurement.
- Missing data is never shown as zero. It shows up either as a gap or as "—".
