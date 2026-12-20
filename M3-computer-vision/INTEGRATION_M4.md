# Module 3 → Module 4: what Module 3 sends

A short note for the Module 4 team. It describes the records Module 3 produces today, how they reach
Module 4, and two things Module 4 could use if it wants to: Module 3's own acceleration and a capture
time for clock mapping. Nothing here asks for a change. Module 4's current code reads every record
below without rejecting it (checked with Module 4's own adapters, see the end).

All numbers are from a demonstration setup (phone videos, hand-moved markers). Module 3's accuracy has
not been validated against an accelerometer or the encoder yet.

## Connection

- Module 3 is the TCP server, Module 4 the client, as in Module 4's live mode: `127.0.0.1:5003` by
  default (`track.py --publish HOST:PORT`).
- One record per camera frame, one line of UTF-8 JSON ending in `\n` (NDJSON), exactly the line that is
  also written to the trial's `measurements.jsonl`, in frame order.
- A client can connect, leave and reconnect at any time; it receives the records published from then
  on. Each client has its own queue of 1000 records; a client that falls behind loses its oldest
  queued records (counted on Module 3's side), and the measurement is never slowed.
- `--wait-for-client` makes Module 3 start measuring only once a client is connected, so nothing is
  missed at the start.
- `python run_live_demo.py` (in `M3-computer-vision/`) starts both programs on one computer with a
  recorded video played as if live; see the Module 3 README.

## The record (`type: measurement`, `schema_version: 1`)

| Field | Type / unit | Meaning |
|---|---|---|
| `type` | `"measurement"` | |
| `schema_version` | `1` | Fields are only ever added; existing names, units and meanings stay. |
| `source` | string | `"cv"` (camera), `"cv_mock"` (generated records with a known answer) |
| `trial_id` | string | |
| `frame_id` | integer ≥ 0 | Record number in the trial, from 0 at the first measured frame. |
| `video_frame` | integer ≥ 0 | Frame number in the video file or camera stream. A missing number is a dropped frame. |
| `t_ms` | ms | Time since the trial's first record. |
| `source_t_ms` | ms | The frame's time on Module 3's clock (see `timing_basis`). `t_ms` = `source_t_ms` − `source_t_ms` of the first record. |
| `capture_unix_ms` | ms, Unix time | **Live records only** (camera or a video played as if live); absent otherwise. See below. |
| `timing_basis` | string | Where the times come from; see below. |
| `status` | string | `ok` (all targets valid), `degraded` (some invalid), `reference_lost` or `reference_moved` (every target invalid). |
| `markers` | list | One entry per target, always all four, in the order `BASE`, `FLOOR_1`, `FLOOR_2`, `FLOOR_3`. |
| `events` | list | `marker_lost` / `marker_recovered` events that happened at this frame (usually empty). |

Each entry of `markers`:

| Field | Type / unit | Meaning |
|---|---|---|
| `name`, `id` | string, integer | `BASE` 10, `FLOOR_1` 21, `FLOOR_2` 22, `FLOOR_3` 23 (ArUco IDs) |
| `x_mm` | mm or `null` | Horizontal position relative to the fixed references and the trial's zero; `+X` points from reference ID 0 to reference ID 1. |
| `valid` | bool | `true` exactly when `x_mm` is a number. |
| `confidence` | 0..1 | Detection quality; 0 when not valid. |
| `reason` | string | `ok`, or why `x_mm` is `null`: `missing`, `ambiguous`, `low_quality`, `size_changed`, `reference_lost`, `reference_moved`. |
| `ax_m_s2` | m/s² or `null` | Acceleration along X, **calculated from the camera positions** (not an accelerometer). |
| `vx_mm_s` | mm/s or `null` | Velocity along X, from the same fit; `null` whenever `ax_m_s2` is. |
| `accel_valid` | bool | `true` exactly when `ax_m_s2` is a number. |
| `accel_reason` | string | `ok`, `gap_in_window` (a position missing within ±0.11 s), `edge` (first or last 0.11 s of a trial), `too_few_points`. |

Each event: `{"type": "marker_lost" | "marker_recovered", "id": <ArUco ID>, "frame_id": ..., "t_ms": ...}`.
The ID can also be a reference (0 or 1); `marker_lost` comes after 3 unusable frames in a row.

Invalid values are always `null`, never 0, a guess, or the last good value. A target may be valid
while its acceleration is `null` (near a gap or the trial's ends); the reverse never happens.

### `timing_basis`

| Value | Used for | Times are |
|---|---|---|
| `video_timestamps` | a recorded video | the file's own frame times |
| `declared_constant_fps` | a video with `--assume-fps`, and the mock | frame number / frame rate |
| `host_clock_fitted` | live (camera or `--simulate-live`), and a live trial's raw recording measured again | frame number × the camera's steady frame period, fitted to the computer's monotonic clock (arrival jitter removed) |
| `host_clock` | not written any more | raw arrival stamps; only in live trials recorded before the fitted times were added |

## Delay: records arrive about 0.15 s after their frame

A record is sent when its acceleration is known, which needs the frames up to 0.11 s after it (3
frames at 30 fps). With detection time, a record left Module 3 about 150–170 ms (median) after its frame
reached the computer on the Windows development PC (`summary.json` > `timing` > `latency_ms.record`).
It has not been measured on the presentation Mac yet. For any timing it is better to use the record's
own times (`t_ms`, or `capture_unix_ms`) than the time a line arrives.

## `capture_unix_ms` and a possible clock map

In a live record, `capture_unix_ms` is the frame's fitted time (`source_t_ms`) on the computer's wall
clock, in Unix ms. It is Module 3's clock origin (`time.time()` at the first frame) plus the fitted
monotonic time, so within a trial it advances steadily and

    capture_unix_ms − t_ms  =  one constant for the whole trial

(example `Kat_Kaybi_live.jsonl`: 1797703054785.17 ms in every record, within 0.005 ms).

It is the time the frame reached the computer, on the fitted line, not the moment of exposure; the
camera's own delay before that is not included and has not been measured.

When Module 3 and Module 4 run on the same computer, this is enough for a clock map in Module 4's
existing form (`trial_t = scale × t_ms + offset`, `ClockMap` in `app/clockmap.py`, source `"cv"`). If a
live trial in Module 4 started at Unix time `T0` (ms, `time.time() × 1000` on the same computer):

    scale = 1
    offset_ms = (capture_unix_ms − t_ms) − T0        # from any one record

A producer that reports Unix times from the same computer's clock (for example Module 2, if its
records were stamped on arrival there) could be mapped the same way, which would put both streams on
one time axis. This is a suggestion only; whether, where and how Module 4 approves a clock map is
Module 4's decision.

## Acceleration from Module 3

Module 4 currently reads only `x_mm` and takes acceleration from Module 2's IMUs, which is a deliberate
design choice. If Module 4 wants to show Module 3's acceleration too (for example as a separate
"acceleration (camera)" series next to the IMU one), these points may help:

- It is the second derivative of a 4th-order polynomial fitted to the positions of 7 frames (±0.11 s,
  30 fps; 13 frames at 60 fps). Share of a sine's true amplitude that it keeps: 100 % up to 2 Hz, 98 %
  at 3 Hz, 95 % at 4 Hz, 90 % at 5 Hz (30 fps).
- Still-position noise of about 0.01 mm gives roughly 0.004–0.008 m/s² RMS of acceleration noise.
- Fast motion blurs the markers; blurred frames are invalid, and each invalid frame removes the
  acceleration of the 7 frames around it, so fast swings often have `null` acceleration.
- Pairing with Module 2's IMUs (same field name `ax_m_s2`, same unit): BASE ↔ BASE, FLOOR_1 ↔ STAGE,
  FLOOR_2 ↔ FLOOR_2, FLOOR_3 ↔ FLOOR_3. The IMU X direction should match Module 3's `+X` (reference 0 →
  reference 1); this is not agreed yet.

## Example files (`M3-computer-vision/examples/`)

Five seconds (150 records, 30 fps) each. The file examples are cut unchanged from the saved runs in
`results/` (measured on macOS); the live one is the same stretch of the same video measured as if live
on the Windows development PC. All of them replay in Module 4 (`python -m app --replay <path>`).

| File | `timing_basis` | What it shows |
|---|---|---|
| `Durgun_file.jsonl` | `video_timestamps` | Everything still: the noise floor |
| `Bilinen_Hareket_file.jsonl` | `video_timestamps` | Targets pushed to ruler marks: the run's largest acceleration (about 1.9 m/s²) |
| `Hizli_Hareket_file.jsonl` | `video_timestamps` | Fast hand motion: blurred frames leave `null` gaps and many loss events |
| `Kat_Kaybi_file.jsonl` | `video_timestamps` | A floor marker, then both references lost and recovered (`reference_lost`) |
| `Kat_Kaybi_live.jsonl` | `host_clock_fitted` | The same frames as `Kat_Kaybi_file.jsonl`, measured live; has `capture_unix_ms` |
| `Referans_Kaybi_file.jsonl` | `video_timestamps` | A reference covered: every target `null` |
| `mock_2Hz.jsonl` | `declared_constant_fps` | `source: cv_mock`, a 2 Hz sine with known acceleration; FLOOR_3 lost 1–2 s, a reference lost 3.5–4 s |

`python make_examples.py` remakes them.

## How this was checked

In `M3-computer-vision/test_module3.py` (run on macOS and Windows in CI), Module 4's own code is
imported unchanged and used as the reader:

- `CvRecordAdapter` normalizes records from a video, from the mock and from a live run with no
  rejection, with and without a clock map; for live records it gives the same samples and events with
  and without `capture_unix_ms`.
- `LiveAdapter` (Module 4's TCP client) reads a published stream of mock and of live records: no
  rejection, contract `ready`.
- `JsonlReplayAdapter` reads every example file with no rejected line.
- `run_live_demo.py` runs both programs end to end: Module 4's `/api/status` reports every published
  line received from Module 3, contract `ready`, no rejections. On the Windows development PC, with
  `Bilinen_Hareket_Module3.MOV`: 1153 of 1153 records.

Not checked yet: a real camera (the presentation iPhone on the Mac), and the dashboard on the Mac.
