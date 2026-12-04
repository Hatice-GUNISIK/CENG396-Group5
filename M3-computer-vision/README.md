# Strata Module 3: marker displacement, demonstration version

Reads a recorded video, finds six ArUco markers, and saves signed horizontal displacement in mm.
**Status: working demonstration. Accuracy on real hardware has not been measured.**

## Setup (macOS / Linux, Python 3.9 or newer)

    cd M3-computer-vision
    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt

On Windows activate with `.venv\Scripts\activate`.

## Try it without hardware

    python synthetic.py
    python track.py synthetic.mp4 --ref-mm 440 --zero-at 0
    python -m unittest -v

## Plot a run

    python plot.py trials/<trial_id>

Writes `plot.png` into the trial folder and prints the median value of every still period of 1 s or more.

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

## Output: `trials/<trial_id>/`

| File | Content |
|---|---|
| `measurements.csv` | one row per frame; an invalid displacement is an **empty cell** |
| `measurements.jsonl` | same data in the documented schema; invalid is `null`, plus `video_frame` and `source_t_ms` |
| `events.jsonl` | `marker_lost` after 3 bad frames in a row, `marker_recovered` on return |
| `metadata.json` | scale, zero, stationary noise, warnings, settings, versions |
| `summary.json` | valid/invalid counts and range per target |
| `annotated.mp4` | only with `--save-video` |

Reasons: `ok`, `missing`, `ambiguous`, `low_quality`, `size_changed`, `reference_lost`, `reference_moved`.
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

Live camera, lens-distortion correction (F02/F03), raw-video sidecar (F18), TCP to Module 4 (F19), and the
mock-record stream (F15; `synthetic.py` makes a test video instead).
