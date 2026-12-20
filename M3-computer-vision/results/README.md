# Module 3 demonstration runs: acceleration from the camera

Five phone videos (tripod, 30 fps, markers on cardboard, moved by hand along a ruler), processed on
macOS (GitHub Actions `macos-latest`, Python 3.12, OpenCV 4.13.0, NumPy 2.0.2) with
`batch.py --ref-mm 299 --zero-at 1` and `../config.json`. The videos are in
`../videos/`; each `metadata.json` holds the exact settings and versions.

For each target the program tracks the horizontal position (mm) and **calculates the acceleration (m/s²)**
from it: a 4th-order polynomial fitted over ±0.11 s around each frame (7 frames at 30 fps), second
derivative. At 30 fps this keeps 98 % of the amplitude at 3 Hz and 90 % at 5 Hz. See the main README.

**These are demonstration results. The acceleration has not been compared with an accelerometer yet.**

| Folder | What was filmed | Peak \|a\| (m/s²) BASE / F1 / F2 / F3 | What the run shows |
|---|---|---|---|
| `Durgun_Module3` | Everything still | 0.026 / 0.014 / 0.019 / 0.019 | Noise floor: RMS 0.004–0.007 m/s² |
| `Bilinen_Hareket_Module3` | Targets pushed to ruler marks and stopped | 0.87 / 1.11 / 1.41 / 1.91 | A short burst of acceleration and braking at every push; flat in between |
| `Referans_Kaybi_Module3` | A reference marker covered | 0.039 / 0.019 / 0.014 / 0.021 | Every value is `null` while a reference is hidden (`reference_lost`), valid again after |
| `Kat_Kaybi_Module3` | Floor markers covered | 0.029 / 0.059 / 0.153 / 0.229 | Covered markers are `null`; the small pulse at 2.1 s is the card being nudged (floors moved 0.4–1.6 mm) |
| `Hizli_Hareket_Module3` | Fast back-and-forth motion | 1.12 / 0.86 / 1.21 / 1.51 | **Many fast swings have no value** (acceleration valid in 60–74 % of frames): blurred frames are rejected, so these peaks can be lower than the real ones |

Peak and RMS for every target are in each `summary.json` (`targets.<name>.accel`), with the main motion
frequency in `targets.<name>.dominant_frequency`. The hand motions here are slow (main frequency 0.07–0.28 Hz,
or none for the still videos), so none of the runs warns that the acceleration is shown too low.

Compared with the earlier ±0.2 s window, the noise floor is about 4–5 times higher and the pulses are
taller and more detailed, because less is smoothed away; the acceleration is valid in more frames,
because one bad frame now removes 7 frames instead of 13. Which window is closer to the true acceleration
has not been checked against an accelerometer yet.

Each folder has:

| File | Content |
|---|---|
| `plot.png` | acceleration vs time (main result) |
| `plot_displacement.png` | position vs time, the input to the acceleration |
| `measurements.csv` / `.jsonl` | per frame and target: `ax_m_s2`, `vx_mm_s`, `x_mm`, validity and reasons |
| `events.jsonl`, `metadata.json`, `summary.json` | marker loss events; settings, filter response and noise; counts, peak and RMS |

Remake a plot with `python plot.py results/<folder>`.

## Why a value is missing

- `gap_in_window`: one frame within ±0.11 s has no valid position (blur, hand over the marker, reference
  hidden). One bad frame therefore removes the acceleration for 7 frames.
- `edge`: the first and last 0.11 s of a run.

To get acceleration during fast shaking, the camera must see the markers sharply while they move:
60 fps if the phone offers it, plenty of light, short exposure.

## Plots

Red ticks under a line are frames where the value is `null`, not 0.

### Still: `Durgun_Module3`
![Still](Durgun_Module3/plot.png)

### Known motion: `Bilinen_Hareket_Module3`
Each push shows as a short burst: speeding up, small hand corrections, then braking. The four targets are on
one card, yet the peaks rise up the card (0.87 / 1.11 / 1.41 / 1.91 m/s²) because the card turns while it is
pushed by hand. `python compare.py rigid results/Bilinen_Hareket_Module3` checks this (`compare_report.json`,
`compare_rigid.png`):

| Pair | Apart (mm) | RMS difference (m/s²) | Peak difference (m/s²) | Correlation |
|---|---|---|---|---|
| BASE – FLOOR_1 | 72 | 0.056 | 0.46 | 0.89 |
| FLOOR_1 – FLOOR_2 | 71 | 0.066 | 0.46 | 0.95 |
| FLOOR_2 – FLOOR_3 | 69 | 0.062 | 0.50 | 0.98 |
| BASE – FLOOR_2 | 143 | 0.107 | 0.92 | 0.72 |
| FLOOR_1 – FLOOR_3 | 141 | 0.125 | 0.96 | 0.87 |
| BASE – FLOOR_3 | 213 | 0.158 | 1.42 | 0.59 |

The difference grows with the distance between the targets (0.070 m/s² RMS per 100 mm, correlation 0.98),
as turning predicts. The card turned between −2.0° and +2.0° (peak angular acceleration 6.7 rad/s²), and a
rigid card's shift plus turning accounts for 99.5 % of the differences. What no rigid motion can make is
0.0043 m/s² RMS over the 988 frames where all four targets have a value, 0.0076 m/s² RMS while the card
moves (187 frames), peak 0.030 m/s²: about the still noise. This is a lower bound on the acceleration
error: errors all targets share (scale, frame times, the window's gain) cancel here and still have to be
checked with the crank or an accelerometer. The targets' heights were measured from the video's zero
frames on Windows.
![Known motion](Bilinen_Hareket_Module3/plot.png)
![Known motion, targets on one card](Bilinen_Hareket_Module3/compare_rigid.png)

### Reference loss: `Referans_Kaybi_Module3`
![Reference loss](Referans_Kaybi_Module3/plot.png)

### Floor loss: `Kat_Kaybi_Module3`
![Floor loss](Kat_Kaybi_Module3/plot.png)

### Fast motion: `Hizli_Hareket_Module3`
Only the slowing down near the stops is measured; the fast swings themselves are gaps.
![Fast motion](Hizli_Hareket_Module3/plot.png)

## Next checks

- Tape a phone running an accelerometer app (e.g. phyphox) to the moving part and film it at the same time,
  to compare the two accelerations (`compare.py accel`).
- Drive the base with the crank at a known frequency and pin hole (`compare.py sine`).
- Compare with Module 2's IMUs (same field `ax_m_s2`, same unit). Pairs: BASE with BASE, the FLOOR_1 marker
  with STAGE (floor 1 is fixed to the stage), FLOOR_2 with FLOOR_2, FLOOR_3 with FLOOR_3.
- Repeat the fast test at 60 fps with more light.
