# Digital Twin and Analytics

Türkçe: [README.tr.md](README.tr.md)

**Owners:** Semih Çakır and Enes Taha Kılıç
**Status (4 December 2026):** runnable local dashboard with three modes: mock
simulation, replay and live. Live mode reads Module 3 today. Module 2's file format
is read in replay (its live connection is deliberately not wired yet); Module 1's
format is not agreed yet. The other modules' real test outputs can be replayed from
a list in the dashboard. OFF/ON records (two runs with the same shaking) can be
recorded, played back and compared. The mock simulation can shake the model with
three real earthquake records. No physical measurement is claimed anywhere.

Quick guides: [USAGE.md](USAGE.md) (how to run and use it),
[EXPECTATIONS.md](EXPECTATIONS.md) (what we need from M1, M2 and M3 and how we plan
to coordinate) and [TODO.md](TODO.md) (open items). Each has a Turkish version
(`.tr.md`).
**Design baseline:** 5 November 2026 planning package; implementation started
25 November 2026.

Digital Twin and Analytics receives measurements and control status, aligns their time references,
updates a measurement-driven structural visualization, and presents plots and
trial metrics. It does not read raw camera images, calibrate IMUs, or close the
motor loop.

> **This dashboard issues no motor or safety command.** The control badge shows
> the state the configured source reports, read-only. A physical ON/OFF interface
> needs an explicitly agreed safe command contract from Module 1.

## Run it

Python 3.10+ and the standard library. No `pip install`, no `npm install`, no
internet, no cloud account.

```sh
# from this directory (M4-digital-twin/)
python3 -m app
# then open http://127.0.0.1:8765
```

```sh
python3 -m app --control off --amplitude 14        # mock M1 reports control OFF
python3 -m app --waveform maras2023 --amplitude 10  # a real earthquake record
python3 -m app --waveform chirp --fault marker-loss --fault imu-dropout
python3 -m app --replay test-data/m3/Hizli_Hareket.jsonl  # M3's real test output
python3 -m app --replay test-data/m2/imu_capture.ndjson   # M2's real IMU capture
python3 -m app --replay examples/cv_mock.jsonl     # replay the M3-shaped fixture
python3 -m app --replay examples/normalized_mock.jsonl --speed 0.5
python3 -m app --port 9000 --records-root ~/strata-records --verbose
python3 -m app --autostart                          # start at once instead of waiting for Space
python3 -m app --config my-config.json
python3 -m app --live --m3 127.0.0.1:5003           # read the real camera stream
```

The waveform, amplitude, frequency, mock controller gain and latency, and six
faults can also be switched from the dashboard while it runs. In replay mode the
file is picked from a list (`test-data/` and `examples/`), so no path has to be
typed; a relative path is read from this folder wherever the server was started. The simulation
waits at t = 0 until Space (or ▶) is pressed; Space then pauses and resumes, R (or
↺) goes back to t = 0, F toggles presentation mode.

Run the independent test suite and write the acceptance report:

```sh
python3 tools/run_verification.py                    # 19 scenarios + the OFF/ON pair
python3 tools/run_verification.py --list             # what each scenario does
python3 tools/run_verification.py --scenario S11 --verbose
python3 tools/run_verification.py --out ~/strata-trials/verification --json
```

Run the unit tests:

```sh
python3 -m unittest discover -s tests -t . -v        # 165 tests
```

Generate a longer synthetic fixture (the committed ones are only 0-500 ms):

```sh
python3 tools/make_fixture.py --seconds 30 --control off --loss-start 12 --out /tmp/off.jsonl
python3 tools/make_fixture.py --seconds 30 --control on  --loss-start 12 --out /tmp/on.jsonl
python3 -m app --replay /tmp/on.jsonl
```

The original stdout replay utility is unchanged and still available:

```sh
python3 tools/replay.py examples/cv_mock.jsonl --speed 2
```

## What the dashboard does today

| Area | State |
|---|---|
| 3D structure view | Rotatable (360°) and zoomable 3D model of the rig: table, base, the "stage / floor 1" layer (floor 1 is fixed to the stage: M3's FLOOR_1 marker, or `xs = xb + xr` from M1), floor 2 and roof, driven by the measured X positions; camera markers and IMU positions drawn; unavailable layers drawn as dashed outlines, never interpolated into fiction. Geometry and travel limits are illustrative |
| Camera + IMU fusion | Per layer, M3's camera position and M2's acceleration are combined into one displacement (`app/fusion.py`): the IMU is integrated twice between camera frames, every camera frame corrects the position and learns the IMU's constant offset (bias). The 3D view shows the fused position. A "Camera + IMU fusion" card plots, for a chosen layer, the camera, the IMU integrated twice on its own and the fused value, with the RMS difference of each to the camera and the learnt offset. See "Camera + IMU fusion" below |
| Displacement chart | mm, signed, per-channel; `stage_relative_x` drawn dashed because it is a different reference frame; invalid samples become gaps |
| Acceleration chart | m/s², configured sensors only: BASE, STAGE (the stage / floor 1 layer), FLOOR_2 and FLOOR_3 (roof), the names agreed with M2 |
| Mock inputs | sine, two tones, frequency sweep, random shaking, and three real earthquake records (İzmit 1999, Kahramanmaraş 2023, İstanbul 2025) scaled so their largest displacement equals the chosen amplitude |
| Replay | any JSONL/NDJSON recording; the dashboard lists `test-data/` (M3's five camera test outputs, M2's IMU capture) and `examples/` so a file is one click away |
| Source health | waiting / live / stale / disconnected per source, with accepted, rejected, duplicate and invalid-measurement counters, and whether the stream is clock-mapped |
| Provenance | `MOCK SIMULATION` / `REPLAY` label always visible in the top bar, and a `SIMULATED` tag on the OFF/ON comparison; a replayed recording keeps `recorded_origin` |
| Records (OFF vs ON) | **Create new record** (Live) records an OFF run and an ON run into `records/<name>/off` and `/on`; **Load record** (any mode) plays either run. Both runs are aligned at the moment the shaking starts and cut to the same length, then compared per floor (RMS, peak, reduction) next to the base input of both runs, with warnings when the inputs differ, the input programs differ or the reported stabilizer state disagrees with the label. A re-recorded run is moved to `_discarded/`, never deleted. `records/example_mock` is a mock-made example, labelled mock everywhere |
| Playback control | mock and replay start paused at t = 0 (READY); Space plays/pauses, R resets to t = 0 with the same settings |
| Metrics | peak \|x\| and time-weighted RMS with gap-aware coverage and an acceptance threshold |
| OFF/ON comparison (mock) | mock mode: every frame is computed with the stabilizer OFF and ON from the same base sample and streamed with the live data, so the comparison stops when the stream stops. A large roof reduction figure, a "reduction over time" chart with one line per floor (each can be hidden from its legend) plus the dashed "ideal reduction" line from the closed-form formula (sine input only), and an OFF/ON chart for a layer chosen in the "OFF vs ON details" card. When a record is loaded this section shows the two measured runs instead |
| Live adapters | NDJSON over TCP with reconnect; M3 normalizer done and tested; M1 and M2 connected but logged raw. The M2 reader (`adapters/imu.py`) exists and is used for replaying M2 files; it is deliberately not wired into live mode yet (see `EXPECTATIONS.md`, `INTEGRATION.md`) |

## Camera + IMU fusion

Why both sensors: the camera (M3) measures position directly and does not drift, but
only about 30 times a second, with blur on fast motion, and nothing while a marker is
hidden. The IMU (M2) measures acceleration 100 times a second and never loses sight,
but position from acceleration needs two integrations: v = ∫a dt, x = ∫v dt. A
constant sensor offset b then grows as ½·b·t², so a 0.02 m/s² offset is already 1 m
after 10 s. Each sensor is good exactly where the other is weak.

Method (`app/fusion.py`, a third-order complementary filter written as an observer),
per layer: BASE ↔ base_accel_x, FLOOR_1 ↔ stage_accel_x, FLOOR_2 ↔ floor2_accel_x,
FLOOR_3 ↔ roof_accel_x.

- On every IMU sample: `v += (a − b̂)·dt`, `x += v·dt` (trapezoid rule).
- On every camera frame, with the error `e = z − x`: `x += L1·e·dt`, `v += L2·e·dt`,
  `b̂ −= L3·e·dt`, where `L1 = 3ωc`, `L2 = 3ωc²`, `L3 = ωc³` and `ωc = 2π·0.5 Hz`.
  Below 0.5 Hz the camera decides, above it the IMU; a constant IMU offset is learnt
  (`b̂`) instead of being integrated.
- The IMU may carry a layer alone for 1 s without a camera frame (a lost or blurred
  marker); after that the fused value is reported as missing, not guessed.
- Only samples on the shared trial clock are fused. An unmapped IMU clock means no
  fusion, and the twin falls back to the camera.
- For comparison, the IMU alone is also integrated twice with a 0.1 Hz leak so it stays
  bounded. With an offset it settles at `b / (2π·0.1)²` away from the truth.

Fused and integrated values are derived: shown live, recomputed from the recorded raw
samples, never written to a trial as measurements, and left out of the peak/RMS
metrics. The mock's **realistic sensor errors** switch adds a per-sensor IMU offset
(0.012, −0.008, 0.015, 0.02 m/s²), 0.01 m/s² IMU noise and 0.05 mm camera noise.
Scenario S20 checks the result: fused within 0.08 mm RMS of the camera on every layer,
the IMU alone 20 mm or more away, every offset learnt within 0.002 m/s², and a 0.6 s
roof marker loss bridged.

## Real earthquake records (mock inputs)

| Name | Earthquake | Station, component | Source | Length |
|---|---|---|---|---|
| `izmit1999` | 17 Aug 1999 Kocaeli (İzmit), Mw 7.6 | İzmit (IZT), 90° | PEER NGA-West2, RSN1165 (processed displacement and acceleration) | 30 s |
| `maras2023` | 6 Feb 2023 Kahramanmaraş (Pazarcık), Mw 7.8 | Kandilli KO.KHMN, Pazarcık, north-south | Kandilli Observatory FDSN service, raw accelerometer counts | 99 s |
| `istanbul2025` | 23 Apr 2025 İstanbul (off Silivri), Mw 6.2 | Kandilli KO.SILV, Silivri, east-west | Kandilli Observatory FDSN service, raw accelerometer counts | 52 s |

The two Kandilli records were processed by `tools/import_kandilli_record.py`
(counts to m/s², 0.1-25 Hz Butterworth, double integration with a high-pass after
each step, trimmed to 0.5-99 % of the Arias intensity). Each CSV in `app/data/`
starts with a header naming its source. Peak ground acceleration after processing:
Pazarcık 0.64 g, Silivri 0.056 g.

In the mock simulation each record is scaled so that its **largest displacement
equals Amplitude**; acceleration is scaled by the same factor and timing is the
recording's own. A real record therefore looks gentler than a sine of the same
amplitude: its peak is one short pulse, most of the record is far below it, and
its displacement is dominated by slow (multi-second) motion that moves a small,
stiff model almost rigidly. The RMS figures show this (İzmit at 10 mm: base RMS
2.2 mm against 7.1 mm for a 0.7 Hz sine).

## Independent testing

The course asks each module to work and be judged on its own. Digital Twin and Analytics can be,
because it never needs a sensor to be exercised: it needs an input whose correct
answer is already known.

`tools/run_verification.py` drives 19 scenarios plus an OFF/ON pair through the
same ingestion, normalization, clock-mapping, buffering, deduplication and
metric code the live dashboard uses, then compares each result with an
expectation stated before the run. Where the waveform has a closed-form peak or
RMS, that expectation is the mathematical value, so a passing check means the
arithmetic agrees with mathematics rather than with itself.

| Input | Closed form | Exercises |
|---|---|---|
| no motion (0 mm) | peak 0, RMS 0 | a valid zero is a measurement, not missing data |
| constant offset | peak \|c\|, RMS \|c\| | the simplest non-trivial case |
| sine | peak A, RMS A/√2 | the reference case |
| square | peak A, RMS A | hard reversals; saturates the generated IMU channel |
| triangle, sawtooth | peak A, RMS A/√3 | piecewise-linear content |
| two tones | RMS √((A₁²+A₂²)/2) | superposition |
| frequency sweep | peak A | behaviour across a band, no dropped samples |
| step | peak A, RMS A√((T−t₀)/T) | transient handling |
| short pulse | peak A, RMS A√(w/T) | a large peak with a small RMS |
| deterministic noise | — | reproducibility across runs |

These closed-form signals exist only for this verification. The dashboard and the
command line offer sine, two tones, frequency sweep, random shaking and three real
earthquake records (İzmit 1999, Kahramanmaraş 2023, İstanbul 2025).

Faults are injected separately from the waveform, so any input can be run with
any failure: roof marker lost, CV reference lost, IMU feed dropped, IMU
saturated, duplicate frames, frames out of order, and a stream with no approved
clock map. Each has an expected handling behaviour, not just an expected number.

The report lands as `verification/verification-report.md` and `.html`, with a
per-check expected-vs-measured table, the closed-form formulas used, and an
honest coverage map of the verification plan: which items the suite settles,
which are partial, and which cannot be answered until the real producers exist.

## Layout

```text
M4-digital-twin/
  app/
    __main__.py          CLI entry point (python3 -m app)
    config.py            F01 configuration validation
    waveforms.py         mock base inputs (incl. real earthquake records) and the
                         closed-form verification signals
    data/                the three earthquake records, processed to displacement/acceleration CSV
    faults.py            injectable failures, independent of the waveform
    fusion.py            camera + IMU fusion per layer (complementary filter)
    scenarios.py         the independent test suite and its expectations
    model.py             F05/F06 normalized Sample and Event types
    clockmap.py          F07 source clock -> trial time
    health.py            F08 stream health states
    buffers.py           F09 bounded per-channel buffers and deduplication
    metrics.py           F15 peak, time-weighted RMS, coverage
    compare.py           F16 OFF/ON comparison and comparability warnings
    recorder.py          F13/F14/F17/F18 recording of one run and export
    records.py           OFF/ON records: folders, alignment, trimming, comparison
    pipeline.py          F03/F04/F10/F19 ingestion orchestration
    server.py            local HTTP + Server-Sent Events
    pacing.py            pausable playback clock (Space)
    ab.py                OFF/ON model prediction and the scripted A/B run
    transport.py         NDJSON over TCP client for live producers
    adapters/            base, cv (M3 records), imu (M2 records), synthetic, replay, live
    web/                 index.html, app.js, style.css
  contracts/
    normalized-sample.schema.json   internal numeric sample (unchanged)
    event.schema.json               internal event record (new)
  examples/              synthetic fixtures (unchanged)
  test-data/             real test outputs of the other modules, offered in Replay
    m3/                  M3's five camera runs (copies of M3-computer-vision/results)
    m2/                  M2's IMU capture
  records/               OFF/ON records; only example_mock is shared in git
  screenshots/           dashboard screenshots for the presentation, with captions
  tools/
    replay.py            original stdout replay CLI (unchanged)
    make_fixture.py      longer synthetic fixture generator
    run_verification.py  runs the suite and writes the acceptance report
    make_example_record.py  regenerates records/example_mock
    import_kandilli_record.py  turns a Kandilli accelerometer record into a waveform CSV (needs obspy)
  tests/                 165 tests, standard library only
  EXPECTATIONS.md, .tr.md  what we expect from M1-M3 and how we coordinate
  INTEGRATION.md         assumptions, open contract decisions, verification status
  USAGE.md, USAGE.tr.md  how to run and use the dashboard (English, Turkish)
  TODO.md, TODO.tr.md    open items and what we need from other modules
  README.tr.md           this file in Turkish
```

## Implementation choices and why

- **Standard library only, no build step.** The planning package proposed
  React + Vite + Recharts with a FastAPI service. That stack is fine, but it
  needs `npm install` and `pip install` on the demonstration laptop, which is a
  real risk for an offline demo on a deadline. The dashboard is therefore one
  static page plus a stdlib HTTP server. The normalized payloads and the data
  contract are unchanged, so swapping the frontend for React + Recharts later
  touches only `app/web/`.
- **Server-Sent Events instead of WebSocket.** Push-based, no polling, and the
  standard library can serve it. The transport is isolated in `server.py`; a
  WebSocket or TCP transport can reuse the same payloads.
- **Mock data travels the production path.** The synthetic generator emits
  records shaped like M3's proposed measurement record and an illustrative
  M1/M2 record, and they pass through the same validation, normalization, clock
  mapping, buffering and recording code a live adapter will use. There is no
  special-case mock route into the UI.

## Honesty rules the code enforces

These are tested, not just documented:

- A missing or invalid reading is `null` with `valid=false`; it is never zero,
  never the last known value presented as current, and never a chart point.
- A valid `0.0` is a measurement and stays distinct from missing.
- A lost CV reference invalidates every CV displacement, not only the occluded
  marker.
- An unmapped stream carries `trial_t_ms=null`, `clock_map_id=null`,
  `synchronized=false` and cannot enter cross-source analysis.
- A replayed synthetic recording keeps `recorded_origin=synthetic`, so it can
  never be presented as measured data.
- Duplicate `(source, trial_id, sequence, channel)` is counted once; a late
  sample does not rewind the live view.
- RMS is unavailable - not weak, not NaN - when coverage falls below the
  configured threshold or no eligible pair exists.
- `reduction_pct` is unavailable when the OFF metric is zero or below the agreed
  noise threshold, and a negative value (worse under control) is shown as is.
- `UNKNOWN` control mode is never treated as `OFF`.
- A recording failure marks the trial incomplete and stays visible to the
  operator even if visualization continues.

## Planning package

- [Software design](../docs/Digital%20Twin%20%26%20Analytics/Module4_Software_Design.md)
- [Input/output and architecture diagrams](../docs/Digital%20Twin%20%26%20Analytics/Architecture.md)
- [Data interfaces and unresolved integration decisions](../docs/Digital%20Twin%20%26%20Analytics/Data_Interfaces.md)
- [Independent verification plan](../docs/Digital%20Twin%20%26%20Analytics/Verification_Plan.md)
- [Internal sample schema](contracts/normalized-sample.schema.json)
- [Synthetic records](examples/README.md)

## Inputs and outputs

| Source | Input | Use |
|---|---|---|
| M1 | Stage displacement, timestamp, ON/OFF and limit/fault status | Stage view, control-state labels, trial segmentation |
| M2 | X acceleration in m/s² from BASE, STAGE, FLOOR_2 and FLOOR_3, timestamp, sensor health | Acceleration plots and peak/RMS metrics |
| M3 | BASE and FLOOR_1-3 signed X displacement in mm (FLOOR_1 = the stage / floor 1 layer), timestamp, validity/confidence and events | Measured structural motion and displacement plots |
| Local fixtures | Explicitly synthetic records or recorded trials | Independent development and replay |

Outputs: live structure view, synchronized plots, stream-quality indicators,
per-trial peak/RMS metrics, OFF/ON comparison, and exported data/report files.

## Next

1. Agree clock mapping, +X direction and transport with M1-M3 (see
   `EXPECTATIONS.md`). Then wire the M2 reader into live mode and write the M1
   reader against `app/adapters/base.py`. M1's shaking-start/stop events and program
   description will replace the onset detection used today to align OFF and ON runs.
2. Long-run buffer and latency measurement (V19) on the demonstration laptop.
3. Replay equivalence across a recorded physical trial (V20) once one exists.

Items 2 and 3 are the only verification-plan entries the independent suite
cannot reach, because both need a real producer rather than a generator.

Scope boundary unchanged: Digital Twin and Analytics never runs the latency-critical motor loop,
and Module 1 must stay independently functional with the camera, server and
dashboard disconnected.
