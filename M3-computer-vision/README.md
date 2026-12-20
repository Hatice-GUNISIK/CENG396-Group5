# Strata Module 3: marker acceleration from a camera, demonstration version

Reads a recorded video or a live camera, finds six ArUco markers, tracks each target's horizontal position, and
**calculates its acceleration (m/s²)** from that position. Displacement (mm) is still saved, as the
step the acceleration is calculated from.
**Status: working demonstration. Accuracy on real hardware has not been measured.**

## How the acceleration is calculated

1. Each frame gives the target's signed X position in mm (along the line from reference 0 to 1).
2. For every frame, a 4th-order polynomial is fitted (least squares, real frame times) to that target's
   positions in the frames on each side that fit in ±0.11 s at the nominal frame rate (3 on each side,
   7 in all, at 30 fps; 13 at 60 fps). The window is counted in frames, not in time, so a frame
   stamped a few milliseconds late cannot drop out of it.
3. The polynomial's second derivative at the frame is the acceleration; its first derivative is the velocity.
4. If any frame in that window has no valid position or is missing (a dropped frame), or the recording
   does not cover ±0.11 s around the frame, the acceleration is `null` with a reason (`gap_in_window`,
   `edge`), never 0 or a guess.

Settings in `config.json`: `accel_half_window_s` (0.11) and `accel_poly_order` (4). Fraction of a
sinusoidal acceleration's true amplitude that is reported:

| Frame rate (frames in window) | 0.5 Hz | 1 Hz | 2 Hz | 3 Hz | 4 Hz | 5 Hz |
|---|---|---|---|---|---|---|
| 30 fps (7) | 1.00 | 1.00 | 1.00 | 0.98 | 0.95 | 0.90 |
| 60 fps (13) | 1.00 | 1.00 | 1.00 | 0.98 | 0.95 | 0.89 |

The crank of the test rig runs up to about 5 Hz, so the window is short enough to keep at least 90 % of
the acceleration up to 5 Hz. The price is noise: at 30 fps a still position noise of 0.01 mm gives about
0.008 m/s² of acceleration noise, about 5.6 times more than the earlier ±0.2 s window (which kept only
79 % at 3 Hz and 22 % at 5 Hz). A wider window gives less noise but cuts off lower frequencies.

`metadata.json` warns if a setting leaves fewer frames in the window than the fit needs
(`accel_poly_order` + 3). In a recorded video a frame is counted as missing when the file's time jumps by
about two frame periods; in a live trial, when a frame number never arrives.

Each run's `metadata.json` lists this table and the acceleration noise expected from the still-period
position noise. `summary.json` gives each target's main motion frequency (FFT of its longest unbroken
stretch of valid positions) and the fraction kept there; if that is below 0.9 it warns that the
acceleration is shown too low.

Records are written with the first frame more than 0.11 s after their own (133 ms later at 30 fps, 117 ms
at 60 fps), because the window needs the frames after it.

What limits it on real video: one invalid frame (motion blur, a hand over a marker) removes the
acceleration for 7 frames around it. Fast swings are where blur happens, so their acceleration is often
missing. Use 60 fps if the phone offers it, plenty of light, and a short exposure.

Acceleration from a camera is not the same as an accelerometer reading. Compare it with Module 2's IMUs
(same field name `ax_m_s2`, same unit; marker BASE with IMU BASE, FLOOR_1 with STAGE, FLOOR_2 with FLOOR_2,
FLOOR_3 with FLOOR_3), or tape a phone running an accelerometer app (e.g. phyphox) to
the moving part as a reference.

## Setup

The code runs unchanged on macOS (the presentation laptop) and Windows. Python 3.12 is the tested
version; the tests run on both systems in GitHub Actions (`.github/workflows/m3-tests.yml`) whenever
this folder changes.

macOS (main target):

    cd M3-computer-vision
    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python -m unittest -v

Windows (development):

    cd M3-computer-vision
    py -3.12 -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python -m unittest -v

The commands below are written as `python ...`. Either activate the environment first
(`source .venv/bin/activate` on macOS, `.venv\Scripts\activate` on Windows) or type the full path
(`.venv/bin/python` or `.venv\Scripts\python`).

## User manual

The path from a fresh computer to a live measurement sent to Module 4, step by step. Each step names the
section below with the details. Commands are written for macOS; on Windows use `.venv\Scripts\python`
instead of `.venv/bin/python`.

**1. Install** (once). Python 3.12, then the commands under "Setup" above. The tests must end with `OK`;
they need no camera and no network.

**2. Markers and rig** (once per setup). `python make_markers.py`, print `markers.pdf` at 100 %, measure
a black square with calipers and put its width in `config.json` as `marker_size_mm`. Mount the markers
as in "Rig setup checklist": references 0 and 1 on a fixed upright board, 10 on the lower base, 21–23 on
floors 1–3, all faces in one plane, +X from reference 0 to reference 1. Measure the centre-to-centre
distance between markers 0 and 1: this is **D** (`--ref-mm D`).

**3. Connect the camera.** On the Mac, an iPhone appears as a camera through Continuity Camera (same
Apple ID, close to the Mac, locked, landscape, on a fixed holder). If the Mac offers video effects for
it (Control Center > Video Effects), turn them all off: Center Stage crops and moves the picture,
which changes the scale. Then find its index:

    .venv/bin/python track.py --list-cameras

The first time, macOS asks for camera access for Terminal (or VS Code); allow it and restart that app.

**4. Check the capture** (before every session, with the model moving as in the trial):

    .venv/bin/python check_video.py --camera N --width 1920 --height 1080 --fps 60 --seconds 20

It must say **suitable**. Otherwise fix the cause it names (`blur`: more light, shorter exposure;
`hidden`: framing, nothing in front; frames dropped by this computer: `--width 1280 --height 720`)
and check again. Details: "Check a recording or a camera before measuring" and "Capture guide".

**5. Lens calibration** (optional, once per camera setting). "Lens calibration": print `board.pdf`,
`calibrate.py --camera N` with the same size as the trials, then add `--calibration calibration.json`
to every `track.py` command. Without it the program measures as before, with no lens correction.

**6. Measure and zero.**

    .venv/bin/python track.py --camera N --width 1920 --height 1080 --fps 60 --ref-mm D

A window opens. Keep everything still with all six markers in view and press **Z**: the zero needs 30
complete still frames and prints `Zero taken. Scale ... mm/pixel.` and any setup warnings (they should be
none). Then run the motion; press **Q** (or Ctrl+C) to stop. Without a window: `--zero-at 2 --no-window`
takes the zero 2 s after the start. Results go to `trials/<trial_id>/` (see "Output"); the raw
recording `raw.avi` + `raw_timestamps.csv` lets you measure the trial again later.

**7. Send to Module 4.** On the same computer, start Module 4 first, then Module 3 with `--publish`:

    cd ../M4-digital-twin && ../M3-computer-vision/.venv/bin/python -m app --live      # dashboard http://127.0.0.1:8765
    .venv/bin/python track.py --camera N --ref-mm D --publish 127.0.0.1:5003 --wait-for-client

To rehearse without a camera: `.venv/bin/python run_live_demo.py` (one command, a recorded video played
as if live; see "Module 3 and Module 4 together"). The dashboard shows Module 3's positions; it does not
show Module 3's acceleration and marks the stream unsynchronized (Module 4's current design).

**8. After the trials.** `python plot.py trials/<trial_id>` for the plots; `compare.py` against the crank or
an accelerometer ("Compare with a reference"); `session.py` for a whole day ("Process a whole session").

**Troubleshooting**

| What you see | Why, and what to do |
|---|---|
| `Cannot get frames from camera N ...` | Camera access not allowed (the message says where), wrong index (`--list-cameras`), or another app is using the camera. On Windows try `--backend msmf`. |
| `WARNING: Camera gives ...` | The camera did not accept the size or frame rate asked for; the trial uses what it gave (`metadata.json` > `source.actual`). Ask for one it offers, e.g. 1280x720 or 30 fps. |
| `Zero failed: only n complete frames ...` | Not all six markers were usable for 30 frames: something covers a marker, a marker is out of the picture, or the image is blurred or dark. |
| `Zero failed: NAME was not still ...` | Something moved while the zero was taken. Wait until everything is still and press Z again. |
| `No scale: ...` | Give `--ref-mm D` (or `--ruler-mm` / `--mm-per-px`). |
| Every value `null`, reason `reference_lost` | A reference marker is hidden or blurred. |
| Reason `reference_moved` | The reference board turned or moved after the zero. Fix it and take a new zero (new trial). |
| Many `size_changed` | A marker is partly covered, blurred, or the camera is not square to the marker plane ("Rig setup checklist"). |
| Acceleration often `null` (`gap_in_window`) | Blurred frames during motion: more light, shorter exposure, 60 fps; run `check_video.py`. |
| `WARNING: the measurement is slower than the camera` | Frames are being dropped: use 1280x720 or 30 fps, close other programs; `summary.json` > `source.frames_dropped`. |
| `Cannot publish on 127.0.0.1:5003 ...` | Another program (often an earlier run still open) uses the port: close it, or use another port in both `--publish` and Module 4's `--m3`. |
| Module 4 shows nothing from Module 3 | Start Module 4 first, then Module 3 with `--publish ... --wait-for-client`; both on the same computer and port. |
| `calibration ... was made at ...` | The calibration was made at another image size: calibrate again at the trial's size, or measure without `--calibration`. |

## Try it without hardware

    python synthetic.py
    python track.py synthetic.mp4 --ref-mm 440 --zero-at 0
    python -m unittest -v

Add `--no-window` (it then needs `--zero-at`) to run without a window.

## Mock records (no video at all)

    python mock_records.py --duration 20 --freq 2 --lose FLOOR_3:5:6 --lose REF_RIGHT:12:12.5

Writes `trials/<trial_id>/measurements.jsonl` with records of the same schema as `track.py`
(`source` is `cv_mock`), for Module 4 and transport tests. Every target moves as `x = A sin(2 pi f t)`
(default `A`: BASE 9, FLOOR_1 12, FLOOR_2 15, FLOOR_3 18 mm; change with `--amp FLOOR_3=20`), so its
true acceleration `-A (2 pi f)^2 sin(2 pi f t)` is known exactly and is what the records carry.
`--lose NAME:START_S:END_S` makes a marker unusable in that window: a target becomes `null`
(`missing`), a reference makes every target `null` (`reference_lost`). As in a real trial, the
acceleration is `null` within the window half-width of a lost position (`gap_in_window`) and of either
end (`edge`), and one `marker_lost` / `marker_recovered` event is reported. Both `track.py` and the mock
build each record with the same function (`core.build_record`, F14), which refuses a record whose
values and `valid` flags, reasons, order or status disagree.

## Send records to Module 4 over TCP (F19)

    python track.py my_video.mov --ref-mm D --zero-at 1 --publish 127.0.0.1:5003
    python mock_records.py --duration 300 --publish 127.0.0.1:5003 --wait-for-client

With `--publish HOST:PORT` Module 3 runs a TCP server and Module 4 connects to it as a client (its live
mode expects Module 3 on `127.0.0.1:5003`). Every record is sent as one line of UTF-8 JSON (NDJSON),
exactly the text written to `measurements.jsonl`, in the same order. `mock_records.py` sends one record
every 1/fps s, as a camera would; `track.py` sends each record as soon as its acceleration is known.
`--wait-for-client` holds the start until a client has connected (Ctrl+C stops the wait).

Publishing never slows or stops the measurement: each client has its own queue of 1000 records, and a
client that cannot keep up loses its oldest queued records (counted as `dropped`) while the others are
not affected. With no client connected nothing is sent. Clients may connect, leave and come back at any
time; a new client gets the records from then on. The local files are written in every case. The
counters go to `summary.json` under `publish`: `published`, `sent` (summed over clients), `dropped`,
`unsent_at_close`, `clients` (connected at the end), `connections`, `queue_size`, `endpoint`.
Use port 0 to let the system choose a free port (it is printed).

To watch a mock stream on the Module 4 dashboard on the same computer (no camera needed), start Module 4
first, then the mock:

    cd M4-digital-twin                   # from the repository root
    python -m app --live                 # dashboard on http://127.0.0.1:8765

    cd M3-computer-vision                # second terminal, from the repository root
    python mock_records.py --duration 300 --lose FLOOR_3:20:22 --publish 127.0.0.1:5003 --wait-for-client

or, for real measurements from a recorded video arriving as if from a camera (see the next section):

    python track.py --simulate-live videos/Kat_Kaybi_Module3.MOV --ref-mm 299 --zero-at 1 --no-window --publish 127.0.0.1:5003 --wait-for-client

Module 4 shows the stream as unsynchronized (no clock map is agreed yet for live Module 3 data) and plots
it on Module 3's own time axis. The next section does both steps in one command.

## Module 3 and Module 4 together, in one command (no camera)

    python run_live_demo.py                                  videos/Bilinen_Hareket_Module3.MOV
    python run_live_demo.py videos/Kat_Kaybi_Module3.MOV     another video (--ref-mm 299 --zero-at 1 are the defaults)

Starts Module 3 on the video played as if live (`track.py --simulate-live ... --publish 127.0.0.1:5003
--wait-for-client`), then Module 4's dashboard in live mode (`python -m app --live`, run from
`../M4-digital-twin` as it is), and prints the dashboard address (`http://127.0.0.1:8765`) to open in a
browser. Both programs run with the same Python, and their output is shown tagged `[M3]` and `[M4]`. When
the video ends, the script asks Module 4 what it received from Module 3 and prints, for example,
`Module 4 received 1153 of 1153 records from Module 3; contract: ready; rejections: 0.`; the full answer
is saved as `m4_status.json` in the trial folder. The dashboard keeps running until Ctrl+C
(`--stop-when-done` stops it at once). Ctrl+C stops both; Module 3 keeps the records measured so far.
Other options: `--m3-port`, `--dashboard-port`, `--trial-id`, `--no-raw`, `--m4-dir`; see `--help`.

Module 4 needs nothing beyond the Python standard library, so on the Mac the environment made for
Module 3 (see Setup) runs it too: after `.venv/bin/python -m unittest -v`, run
`.venv/bin/python run_live_demo.py`. To check Module 4 itself on that Mac:
`cd ../M4-digital-twin` and `../M3-computer-vision/.venv/bin/python -m unittest discover -s tests`.

The dashboard plots Module 3's positions (`x_mm`). It does not show Module 3's acceleration (Module 4
reads only `x_mm`; its acceleration charts come from Module 2's IMUs), and it keeps live Module 3 data
unsynchronized until a clock map is agreed. `INTEGRATION_M4.md` describes what Module 3 sends, including
the capture time that a clock map could use, and `examples/` has short runs in the current format.

## Live camera, and a recorded video played as if live (F05, F06, F18)

    python track.py --list-cameras                                  which camera index is which
    python track.py --camera 0 --ref-mm D                           live; press Z while still, Q to stop
    python track.py --camera 0 --ref-mm D --zero-at 2 --no-window   no window; Ctrl+C stops
    python track.py --simulate-live my_video.mov --ref-mm D --zero-at 1 --no-window

`--simulate-live VIDEO` plays a recorded video in real time, at its own frame times, and measures it
exactly like a camera: frames are stamped when they are delivered, a capture thread feeds the
measurement, and the same raw recording is kept. It tries the whole live path (including Module 4 over
TCP) without a camera. On `Bilinen_Hareket_Module3.MOV` it gives the same `x_mm` for every frame as the
recorded-video path, the same acceleration validity for every value, and accelerations within
0.0001 m/s² of it (frame times as described below). The tests also play the synthetic video with frames
stamped 0–30 ms late, one of them a further 33 ms, and one frame left out: the acceleration stays within
0.02 m/s² of the recorded-video path, and around the missing frame it is `null` (`gap_in_window`).

The camera backend follows the system (macOS: AVFoundation, which also shows an iPhone through Continuity
Camera; Windows: DirectShow); change it with `--backend`. `--width`, `--height` and `--fps` ask the camera
for a format; `metadata.json` records what was asked and what the camera really gave (size from the
frames themselves), and a difference is printed as a warning. If the camera does not open, the message says
where to allow camera access (macOS: System Settings > Privacy & Security > Camera, for Terminal or VS Code).

Timing of a live trial. Each frame is stamped on the computer's monotonic clock when it arrives, but the
operating system hands frames over late by a varying amount (on the development PC well under 1 ms; on a
shared macOS test machine a median of about 23 ms and up to about 80 ms). Acceleration is a second
derivative and very sensitive to that: with the raw stamps such delays put errors of whole m/s² into it.
So the measurement times each frame by its frame number at the camera's steady rate instead: the frame
period is the slope of the line under the stamps of the last 6 s (a late stamp does not pull it), and the
times follow that line slowly (time constant 60 s), so they stay on the computer's clock without its
jitter. A frame dropped on the way leaves its frame number out, so it is a gap, not a longer step.
`timing_basis` is then `host_clock_fitted`; `source_t_ms` (and `t_ms`) are these times, in ms since the
first frame. The stamps as taken are kept in `raw_timestamps.csv` (`source_t_ms`, and the wall-clock
`capture_unix_ms`), and `metadata.json` > `source` > `origin_unix_ms` is the wall-clock time of the first
frame. Each live record also carries `capture_unix_ms`: its fitted frame time on the computer's wall
clock, in Unix ms (`origin_unix_ms` + `source_t_ms`), for matching with other modules on the same
computer; `capture_unix_ms - t_ms` is one number for the whole trial. It is the time the frame reached the
computer (on the fitted line), not the moment of exposure, which is earlier by the camera's own delay
(not measured). Records from a video file or the mock have no such field.
If the camera's backend gives frames a timestamp of its own (`CAP_PROP_POS_MSEC`), it is kept in
`raw_timestamps.csv` (`device_t_ms`) and summarised in `summary.json` > `source` > `device_clock`, but not
used yet; whether the presentation camera gives correct ones has not been checked.

`summary.json` > `timing` has the speed and delay numbers: `processing_fps` (frames measured per second of
measuring), and for a live trial `fps` and `frame_period_ms` (the camera's real rate, from the stamps),
`stamp_lateness_ms` (how late frames were stamped: median, 95th percentile, most), `frames_missing`, and
`latency_ms`, the delay from a frame's stamp until the measurement took it (`queue`), until its positions
were known (`detection`) and until its record was written and handed to the TCP sender (`record`, which
includes the wait for the acceleration window). If frames came more than 2 % faster or slower than the
camera reported, a warning says so.

If the measurement cannot keep up with the frame rate, the oldest waiting frame is dropped (as a camera
would lose it), a warning is printed and `summary.json` > `source` counts it (`frames_captured`,
`frames_measured`, `frames_dropped`, `capture_fps`). A live trial cannot be paused.

Raw recording: unless `--no-raw` is given, every captured frame is also written to the trial folder as
`raw.avi` (MJPEG, quality 95; about 7.7 MB/s for 1080p at 30 fps, so about 0.5 GB per minute) and
`raw_timestamps.csv` (`raw_frame`, `video_frame`, `source_t_ms`, `capture_unix_ms`, `device_t_ms`). It starts before the
zero, so it is kept even if no zero was taken. Measure it again, for example with other settings:

    python track.py trials/<trial_id>/raw.avi --timestamps trials/<trial_id>/raw_timestamps.csv --ref-mm D --zero-at 2 --no-window

This gives back the same frame numbers and times as the live trial (the frame times are fitted from the
same stamps in the same way). MJPEG is not lossless: on
`Bilinen_Hareket_Module3.MOV` the positions came back within 0.015 mm and one marker value in 4612 changed
validity.

## Lens calibration (F02, F03)

A phone's wide lens bends straight lines, most near the edges of the image, where the reference markers
usually are. Without a correction the scale taken from the references and the targets' positions are
off by an amount that depends on where they sit in the image. With a calibration, the corners of every
detected marker are corrected for the lens before anything is measured (`cv2.undistortPoints`; only the
corners, not the whole image, which is much cheaper and gives the same positions).

    python make_board.py                                     board.pdf: 9 x 6 inner corners, 25 mm squares, A4 landscape
    python calibrate.py --camera N --width 1920 --height 1080 --seconds 60
    python calibrate.py board_photos/                         or a folder of images
    python calibrate.py trials/<trial_id>/raw.avi             or a video (a frame every 0.5 s)
    python track.py --camera N --width 1920 --height 1080 --ref-mm D --calibration calibration.json

Print `board.pdf` at 100 %, glue it flat on something stiff and measure 10 squares (`--square-mm`). Take
the views with the camera that will measure, at the same size and zoom as the trials: phone photos have
another size and crop than the video and do not fit. Show the whole board in 15–20 places, the corners
of the image included, tilted up to about 30 degrees, held still. `--camera` shows a window (the board's
corners are drawn when it is found, Q stops) and keeps the frames it used in `calibration_views/`.

`calibrate.py` writes `calibration.json`: camera matrix, distortion (OpenCV k1 k2 p1 p2 k3), image size,
`calibration_id`, the reprojection error overall (`rms_px`) and per view, and the images it did not use.
It stops, and leaves an earlier `calibration.json` as it was, when fewer than `--min-views` (10) views
show the whole board, or the error is above `--max-rms` (1 px). An image of another size than the first
one is not used and is listed with its size. Views far worse than the rest (over 3 times the median
error and over 0.5 px) are dropped once and the solve is repeated.
`track.py --calibration` stops before measuring if the image does not have the calibrated size. The
trial's `metadata.json` then has `lens_correction: "corner_points"` and the calibration under
`calibration`; the records do not change. `batch.py --calibration` passes it to every video.

What has been checked, with computer-drawn images only (`synthetic_lens.py` makes them: an 800x600 camera
with strong barrel distortion, k1 = -0.28, up to about 50 px at the corners): `calibrate.py` finds the
camera matrix within 0.2 % and corrects points to within 0.07 px of where a distortion-free lens puts
them, everywhere the boards covered (allowing the small overall scale and shift that the references and
the zero take out). In the synthetic marker scene seen through a lens with k1 = -0.2, a 20 mm move of
BASE measured 20.91 mm without the correction and 20.008 mm with it. How much a real phone lens bends,
and how well it calibrates, has not been measured.

## Plot a run

    python plot.py trials/<trial_id>

Writes `plot.png` (acceleration) and `plot_displacement.png` into the trial folder, and prints the peak
and RMS acceleration and the median position of every still period of 1 s or more.

## Several videos in one go

    python batch.py                              every *_Module3.MOV in videos/ (else in ~/Downloads)
    python batch.py path/to/a.MOV path/to/b.MOV  only these
    python batch.py --ref-mm 299 --zero-at 1     the defaults; change them for another setup

For each video it writes the data, the plots and `annotated.mp4` into `trials/<video name>_<date-time>/`
(`--no-video` skips the annotated video, `--out` changes the folder). A video that fails does not stop
the others. At the end it prints the paths of what it made. On macOS `./make_annotated.sh` still works
and calls `batch.py`.

`results/` is made on macOS, the presentation platform, by the `results` job of
`.github/workflows/m3-tests.yml` (it runs `batch.py` after every push that passes the tests and uploads
the trial folders as an artifact). On Windows the same videos give very slightly different positions
(differences of the order of 0.005 mm); in the moving videos one or two borderline frames per target can
land on the other side of a validity limit, which also changes the acceleration of the frames around them.

## Use it with a phone video

1. `python make_markers.py`, print `markers.pdf` at 100 %, check the bar is 100 mm, measure a black square
   and put its real width in `config.json` as `marker_size_mm`. Cut with at least 10 mm white border.
2. Place markers: IDs 0 and 1 on fixed supports, 10 on the lower base, 21, 22, 23 on floors 1 to 3.
   All faces flat and in one plane. Motion must be along the line from 0 to 1; +X points from 0 to 1.
3. Fix the phone square to that plane (side-on or looking straight down both work). Landscape, main camera at 1x, fixed frame rate if offered,
   focus and exposure locked, stabilization off, HDR and slow motion off.
4. Measure the straight centre-to-centre distance between markers 0 and 1. Call it D.
5. Record: 5 s still, then the motion, then 5 s still. Copy the original file (not a messenger copy).
6. `python track.py my_video.mov --ref-mm D` and press **Z** while still. Or `--zero-at 1` for automatic zero.

Keys: SPACE pause, Z zero, Q quit.
Scale choices (use one): `--ref-mm D`; `--ruler-mm 100` (click two ruler marks; the ruler must lie in the
marker plane); `--mm-per-px 0.5`. Other options: `python track.py --help`.

## Check a recording or a camera before measuring

`check_video.py` looks at every frame as `track.py` would and says whether the capture is good enough to
measure acceleration, and why not. It needs no zero and no scale, and measures nothing.

    python check_video.py my_video.mov
    python check_video.py --camera N --seconds 20 --width 1920 --height 1080 --fps 60
    python check_video.py my_video.mov --json check.json      # also save the full report

During a camera check, move the model as it will move in the trial. The report gives:

- the real frame rate and how even the frame times are (irregular steps, missing frames; for a camera,
  frames the camera skipped, frames this computer dropped and how late the host stamps were);
- for each marker: how often it is found and usable, how often it is soft (blurred), its median sharpness
  and its size in pixels;
- for each target: how often its position and its acceleration could be calculated, and why frames were
  lost: `blur` (moved too fast for the exposure), `hidden` (covered or out of the picture), `distorted`
  (sharp but its edges changed length: partly covered or turned), `low_quality`, or `reference` (a
  reference marker was not usable);
- the five worst moments (time, frames, markers and cause).

The verdict is **not suitable** when a target's acceleration can be calculated in fewer than 90 % of
the frames, a marker is never found, the frame rate is under 24 fps, more than 1 % of the frame steps are
uneven or missing, or (camera) this computer drops more than 1 % of the frames. Under 50 fps a note
recommends 60 fps. Exit code: 0 suitable, 2 not suitable, 1 could not check. The limits are in
`quality.py`; they were set from the five recorded videos and are not validated.

The five recorded videos (Windows; acceleration possible for BASE / FLOOR_1 / FLOOR_2 / FLOOR_3):

| Video | Verdict | Acceleration possible | Main cause of lost frames |
|---|---|---|---|
| `Durgun_Module3` | suitable | 100 / 100 / 100 / 100 % | none |
| `Hizli_Hareket_Module3` | not suitable | 64 / 66 / 72 / 78 % | blur on every floor; a hand also covers BASE and FLOOR_1 for a while |
| `Bilinen_Hareket_Module3` | not suitable | 88 / 99 / 99 / 98 % | BASE distorted while the hand pushes its card |
| `Kat_Kaybi_Module3` | not suitable | 64 / 82 / 63 / 59 % | hidden (markers covered on purpose) |
| `Referans_Kaybi_Module3` | not suitable | 33 / 34 / 34 / 34 % | reference (a reference covered on purpose) |

## Capture guide

Acceleration needs the markers sharp **while they move**. At 3 Hz and ±9 mm the base moves at up to
170 mm/s: 2.8 mm (about 6 px at the test videos' scale) during a 1/60 s exposure, 0.17 mm during 1/1000 s.

- **Frame rate:** 60 fps if the camera offers it, at a fixed rate, no slow motion. The acceleration window
  (±0.11 s) then holds 13 frames instead of 7: the same response (about 98 % of a 3 Hz motion, 89 % of
  5 Hz) with about 30 % less noise from the same position noise.
- **Exposure:** 1/500 to 1/1000 s. A phone's own camera app usually does not let you set it; use a camera
  app with manual shutter and frame rate (for example Blackmagic Camera on an iPhone; check that it runs
  on your phone). A live camera on a Mac (Continuity Camera) chooses its exposure itself, so there the
  only lever is light.
- **Light:** plenty, even and steady: daylight or a bright LED lamp without flicker. Short exposures
  darken the image, and the detector needs contrast.
- **Focus:** fixed (tap and lock on the marker plane). **Stabilization off**, HDR off, zoom at 1x
  (main camera), the same camera settings for calibration and trials.
- **Framing:** all six markers in the picture for the whole motion (the stage moves ±35 mm, plus the
  crank's stroke), nothing passes in front of them, phone fixed and square to the marker plane.
- **Before every session:** record 10–20 s with the real motion and run `check_video.py` on it (or
  `--camera N` for a live trial). Fix what it reports first.

## Rig setup checklist

Go through it before the first trial of a session, and again whenever the camera or a marker is touched.
`track.py` prints `setup_warnings` when the zero is taken (scale, plane and angle checks); they must be
empty before the trials that count.

1. **References fixed, not on the model:** markers 0 and 1 on a stiff upright board clamped or taped to
   the table, never to the shaking base or the building. If they move, every target's position is wrong
   (`reference_moved` catches a turn over 1° or a stretch over 0.5 %, not a small rigid shift).
2. **One plane:** the reference board's face in the same vertical plane as the target markers' faces
   (same distance from the camera, within a few mm). A target out of the plane shows as a `Plane check`
   warning; its displacement is then off by about the size difference shown.
3. **Axis:** the line from reference 0 to reference 1 parallel to the shaking direction; `+X` points from
   0 to 1. If the team agrees on the opposite direction, set `x_sign` to −1 in `config.json`.
4. **Camera from the side and square to the plane:** on a tripod or fixed holder, the image centre near
   the middle of the markers, no tilt. The two references should look the same size (`Angle check`).
5. **Framing:** every marker inside the picture with margin over the whole stroke: the stage's ±35 mm plus
   the crank's amplitude, and the building's top floor swaying more than the base.
6. **Distance D:** the centre-to-centre distance between markers 0 and 1, measured with a ruler or calipers
   on the board, written in the session manifest as `ref_mm`.
7. **Marker size:** `marker_size_mm` in `config.json` equal to the printed black square measured with
   calipers (the `Scale check` compares it with D).
8. **Nothing in front:** cables, hands and the crank arm stay out of the line between camera and markers.
9. **Capture:** the settings of the "Capture guide" above, then a short `check_video.py` run.

## Compare with a reference: crank, accelerometer, encoder, rigid card

`compare.py` sets a trial's results against something known. Each mode writes its section into
`trials/<id>/compare_report.json` (other sections are kept) and a plot `compare_<mode>.png`; `--out`
puts them elsewhere. The arithmetic is in `comparison.py`. Invalid (`null`) values never enter a fit.

    python compare.py sine     trials/<id> --crank-hz 2 --crank-mm 9
    python compare.py accel    trials/<id> phyphox_export.csv            (or a Module 2 .ndjson)
    python compare.py position trials/<id> encoder.csv
    python compare.py rigid    trials/<id>

- **sine** (crank): fits a sine to a target's position (`--target`, default BASE) over the longest
  stretch of steady motion (or `--start`/`--end` in s), so the acceleration it must have is
  A (2πf)². Reports that against a sine fitted to the camera's acceleration at the same frequency
  (`ratio`, and `ratio_after_filter_gain` once the window's known gain at f is allowed for), the
  phase error (acceleration should be opposite to position) and, with `--crank-hz`/`--crank-mm`,
  the crank as set. This checks the second derivative and the window, not the scale: an error in
  `--ref-mm` changes the position and the acceleration alike.
- **accel**: a reference acceleration, either a phyphox CSV export (comma, semicolon or tab;
  decimal comma accepted; column "Linear Acceleration x" if there is one, else "Acceleration x",
  or name it with `--column`) or a Module 2 NDJSON capture (`--sensor`, default the target's name;
  pairs: BASE–BASE, FLOOR_1–STAGE, FLOOR_2–FLOOR_2, FLOOR_3–FLOOR_3). The reference is first
  smoothed with the camera's own window (`--no-smooth` to skip), so a noisy accelerometer does not
  pull the gain down.
- **position**: a reference position, a CSV with a time column (`t_s`, `t_ms`, or a header with
  "time"; ms if the name says so) and `x_mm` (or `--column`), e.g. the Module 1 base encoder.

For accel and position the reference is shifted in time by cross-correlation (search ±`--max-lag-s`,
default 2 s, after `--ref-offset-s`), then: `lag_s` (the reference is that much later than the
camera), `correlation`, `gain` (camera / reference, least squares), `rms_error` as they are and
`rms_error_after_gain` with gain and offset fitted out, and a `clock_map_suggestion` in Module 4's
form (`reference_t_ms = 1.0 × camera_t_ms + offset_ms`, uncertainty half a frame; the scale is not
estimated). `--m3-time` picks the camera time: `t_ms` (from the zero), `source_t_ms` (time in the
video, or since the camera opened) or `capture_unix_ms` (live trials). `--sign -1` flips a
reference whose X points the other way; if the best match is clearly negative the report says so.
**A repeating motion only fixes the shift to a whole period:** other shifts that match almost as well
are listed in `other_matching_lags_s` with a warning. Record the start or stop of the motion (5 s
still before and after) so there is only one answer.

- **rigid**: with no accelerometer at all. When the targets are all on one rigid card (the test card
  taped to the base), they must move alike, except that the card can turn a little. A card shifting
  along X and turning a small angle θ moves a target at height Y by x = x_c + θY, so its
  acceleration is a = a_c + αY. The mode gives each pair's RMS and peak difference and correlation,
  how the difference grows with the distance between the pair, the card's turning angle and angular
  acceleration, and what is left after a straight line in Y is fitted in every frame: the part no
  rigid motion can make. That residual is a **lower bound** on the acceleration error: errors that
  all targets share (scale, frame times, the window's gain) cancel in it, and need the crank or an
  accelerometer to show. The targets' heights come from the trial's video (the frames the zero was
  taken on; `--video` if it has moved, without lens correction) or from `--across-mm BASE=..,FLOOR_1=..`.

`results/Bilinen_Hareket_Module3` (the four targets on one hand-pushed card; see `results/README.md`):
the peaks rise up the card, 0.87 / 1.11 / 1.41 / 1.91 m/s² for BASE / FLOOR_1 / FLOOR_2 / FLOOR_3, and
the RMS difference of a pair grows with their distance apart (0.056 m/s² at 72 mm, 0.158 m/s² at 213 mm).
The card turned between −2.0° and +2.0° while pushed, and that turning accounts for 99.5 % of the
differences. What is left is 0.0043 m/s² RMS (0.0076 m/s² while the card moves, peak 0.030 m/s²),
close to the still noise. A demonstration with hand pushes, not a validation.

## Process a whole session in one command

    python session.py session_example.json                 the five videos + the synthetic one (run synthetic.py first)
    python session.py trials/<day>/session.json --dry-run  check a manifest, list the steps, run nothing
    python session.py trials/<day>/session.json            run everything
    python session.py trials/<day>/session.json --only crank_2hz,crank_3hz --out trials/<day>_again

A session manifest (JSON; start from `session_template.json`) lists the trials of a recording day: the
video (or `live_trial`, a live trial's folder, whose `raw.avi` and `raw_timestamps.csv` are then measured
again), a free-text `test` type, the scale (`ref_mm`, the distance D, or `mm_per_px`), `zero_at`, the
crank's `crank_hz` and `crank_mm`, `rigid` for a test card, and `references` (each with `kind` `accel` or
`position`, `file`, and the options of `compare.py`: `column`, `sign`, `sensor`, `max_lag_s`, `ref_offset_s`,
`m3_time`, `target`, `no_smooth`). `defaults` applies to every trial unless the trial sets the key itself;
`config`, `calibration`, `target` (default BASE), `check` (default true) and `save_video` can also be set.
Paths are relative to the manifest. Keys starting with `_` are comments. A typo in a key, a missing
scale or zero, or two trials with the same id stop it before anything runs.

For every trial, in order: `check_video.py` (unless `check` is false or `--no-check`), `track.py
--no-window`, `plot.py`, then `compare.py sine` (when `crank_hz` is given, or `sine` is true), one
`compare.py accel`/`position` per reference, and `compare.py rigid` (when `rigid` is true). A trial that
fails does not stop the others; if tracking fails, its plot and comparisons are skipped. "Not suitable"
from the capture check is reported, and the trial still runs.

Output in `--out` (default `trials/<session>_<date-time>/`): one trial folder per trial (as from
`track.py`, with each reference's result in `reference_<n>/`), `logs/<id>.log` (everything each tool
printed) and `logs/<id>_check.json`, and:

- `session_report.md`: a summary table (capture check, position and acceleration valid share, peak and
  RMS acceleration, main frequency of the trial's target, one line per comparison, number of warnings,
  failed steps), then per trial a table for every target, the comparisons, all warnings (setup, window,
  motion, comparison) and links to the plots. A missing value is `n/a`, never 0.
- `session_results.json`: the same in JSON, for further tables.

Exit code 0 when every step of every trial worked, else 1. For a live trial the capture check sees the
raw recording's evenly spaced frame times, so its timing lines say nothing about the live camera; the
live trial's own `summary.json > timing` does.

## Output: `trials/<trial_id>/`

| File | Content |
|---|---|
| `measurements.csv` | one row per frame: per target `ax_m_s2`, `accel_reason`, `vx_mm_s`, `x_mm`, `valid`, `confidence`, `reason`; an invalid value is an **empty cell** |
| `measurements.jsonl` | same data in the documented schema; each marker has `ax_m_s2`, `vx_mm_s`, `accel_valid`, `accel_reason` next to `x_mm`; invalid is `null`; live records also `capture_unix_ms` |
| `events.jsonl` | `marker_lost` after 3 bad frames in a row, `marker_recovered` on return |
| `metadata.json` | scale, zero, stationary noise, acceleration method, frequency response and expected noise, warnings, settings, versions; `lens_correction` (`none` or `corner_points`) and, with `--calibration`, the calibration used; for a live trial (or `--timestamps`) also `source`: kind, camera format asked for and received, `origin_unix_ms` |
| `summary.json` | per target: acceleration valid/invalid, min, max, peak and RMS; displacement valid/invalid and range; `dominant_frequency` (`hz`, `amplitude_mm`, `segment_s`, `accel_gain`, `reason`); `warnings`; `timing` (processing rate; live: frame rate, stamp lateness, delays); for a live trial the frame counters under `source` (with the raw recording's under `source.raw`); with `--publish`, the TCP counters under `publish` |
| `raw.avi`, `raw_timestamps.csv` | live trials only (not with `--no-raw`): every captured frame and its times |
| `m4_status.json` | only from `run_live_demo.py`: what Module 4 reported about the Module 3 stream |
| `annotated.mp4` | only with `--save-video`; shows each target's acceleration and position |
| `plot.png`, `plot_displacement.png` | after `python plot.py trials/<trial_id>` |
| `compare_report.json`, `compare_<mode>.png` | after `python compare.py <mode> trials/<trial_id> ...` |

`timing_basis`: `video_timestamps` (from the file), `declared_constant_fps` (`--assume-fps`, and mock
records), `host_clock_fitted` (live, or a raw recording measured again with `--timestamps`: frame times
fitted to the host clock, see "Timing of a live trial"). Trials made before this had `host_clock`.
`stop_reason`: `end_of_video`, `user_stop` (Q or Ctrl+C), `camera_stopped` (no frames from the camera),
or `error: ...`.
Acceleration reasons: `ok`, `gap_in_window`, `edge`, `too_few_points`.
Main frequency reasons: `ok`, `no_valid_data`, `too_short` (longest valid stretch under 2 s), `no_motion`
(under 1 mm peak to peak); `hz` is then `null`.
Displacement reasons: `ok`, `missing`, `ambiguous`, `low_quality`, `size_changed`, `reference_lost`, `reference_moved`.
Record `status`: `reference_lost` or `reference_moved` (every target invalid; a target that was already
unusable keeps its own reason), else `degraded` (some target invalid), else `ok`.
`size_changed`: one of the marker's four edges is more than `max_edge_change_percent` (2 %) longer or
shorter than when zero was taken. This catches a partly covered marker, which is often still detected
but with a wrong centre. Fast motion blur can also trigger it. With a tilted camera, markers that move
far across the image change apparent size and are rejected too, so keep the camera square to the plane.
Differences from the document: displacement is measured along the line from reference 0 to reference 1
(image-right for a level side-on camera, so the same as F12 there), and targets are expressed in the
references' own frame, which also cancels small in-plane turning. `reference_moved` means the reference
line turned more than 1 degree or stretched more than 0.5 %, so the setup was disturbed.
Sharpness limits (10 / 50) were set from the first phone pilot video and are still not validated.

## Not in this version

A lens calibration of the presentation camera (the tools are there, see "Lens calibration"; they have
been tried on computer-drawn images only). The whole image is not undistorted as the document's F07
says; only the marker corners are, which gives the same positions. The live camera path has been tried with a stand-in camera in the
tests and with `--simulate-live`, not yet with the presentation camera (an iPhone on a Mac). A frame the
camera itself skips without its frame counter showing it is not detected: in a simulation the acceleration
in the frames around it was wrong by more than its peak, and for the next 6 s off by about 1.5 % at 30 fps
(0.7 % at 60 fps) while the frame period settled. The camera's own frame timestamps, which would show such
a skip, are recorded where the backend gives them, but not used. `compare.py` has been tried on computer-made references and the recorded videos only: the phyphox column names follow its export as documented, not a real export; the Module 1 encoder's file format is not agreed yet (a plain time + `x_mm` CSV is read); the clock map's scale (clock drift) is not estimated.
