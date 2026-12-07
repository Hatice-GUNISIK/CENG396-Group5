# Module 3 demonstration runs: acceleration from the camera

Five phone videos (tripod, 30 fps, markers on cardboard, moved by hand along a ruler), processed with
`track.py --ref-mm 299 --zero-at 1` and the `config.json` in this folder. The videos are in `../videos/`.

For each target the program tracks the horizontal position (mm) and **calculates the acceleration (m/s²)**
from it: a 4th-order polynomial fitted over ±0.2 s around each frame, second derivative. At 30 fps this
reproduces shaking up to about 2 Hz (95 % of the amplitude at 2 Hz, 79 % at 3 Hz). See the main README.

**These are demonstration results. The acceleration has not been compared with an accelerometer yet.**

| Folder | What was filmed | Peak \|a\| (m/s²) BASE / F1 / F2 / F3 | What the run shows |
|---|---|---|---|
| `Durgun_Module3` | Everything still | 0.005 / 0.003 / 0.003 / 0.004 | Noise floor: RMS 0.001–0.002 m/s² |
| `Bilinen_Hareket_Module3` | Targets pushed to ruler marks and stopped | 0.55 / 0.60 / 0.62 / 0.72 | A clear acceleration and braking pulse at every start and stop; flat in between |
| `Referans_Kaybi_Module3` | A reference marker covered | 0.005 / 0.003 / 0.004 / 0.005 | Every value is `null` while a reference is hidden (`reference_lost`), valid again after |
| `Kat_Kaybi_Module3` | Floor markers covered | 0.007 / 0.026 / 0.061 / 0.097 | Covered markers are `null`; the small pulse at 2.1 s is the card being nudged (floors moved 0.4–1.6 mm) |
| `Hizli_Hareket_Module3` | Fast back-and-forth motion | 0.34 / 0.35 / 0.48 / 0.62 | **Most fast swings have no value**: blurred frames are rejected, so these peaks are lower than the real ones |

Peak and RMS for every target are in each `summary.json` (`targets.<name>.accel`).

Each folder has:

| File | Content |
|---|---|
| `plot.png` | acceleration vs time (main result) |
| `plot_displacement.png` | position vs time, the input to the acceleration |
| `measurements.csv` / `.jsonl` | per frame and target: `ax_m_s2`, `vx_mm_s`, `x_mm`, validity and reasons |
| `events.jsonl`, `metadata.json`, `summary.json` | marker loss events; settings, filter response and noise; counts, peak and RMS |

Remake a plot with `python plot.py results/<folder>`.

## Why a value is missing

- `gap_in_window`: one frame within ±0.2 s has no valid position (blur, hand over the marker, reference
  hidden). One bad frame therefore removes the acceleration for 13 frames.
- `edge`: the first and last 0.2 s of a run.

To get acceleration during fast shaking, the camera must see the markers sharply while they move:
60 fps if the phone offers it, plenty of light, short exposure.

## Plots

Red ticks under a line are frames where the value is `null`, not 0.

### Still: `Durgun_Module3`
![Still](Durgun_Module3/plot.png)

### Known motion: `Bilinen_Hareket_Module3`
Each push gives a positive and a negative pulse (speed up, then brake). The upper floors show slightly larger
pulses than BASE because the card turned a little (about 1.3°) while it was pushed by hand.
![Known motion](Bilinen_Hareket_Module3/plot.png)

### Reference loss: `Referans_Kaybi_Module3`
![Reference loss](Referans_Kaybi_Module3/plot.png)

### Floor loss: `Kat_Kaybi_Module3`
![Floor loss](Kat_Kaybi_Module3/plot.png)

### Fast motion: `Hizli_Hareket_Module3`
Only the slowing down near the stops is measured; the fast swings themselves are gaps.
![Fast motion](Hizli_Hareket_Module3/plot.png)

## Next checks

- Tape a phone running an accelerometer app (e.g. phyphox) to the moving part and film it at the same time,
  to compare the two accelerations.
- Compare with Module 2's IMUs (same field `ax_m_s2`, same unit). Pairs: BASE with BASE, the FLOOR_1 marker
  with STAGE (floor 1 is fixed to the stage), FLOOR_2 with FLOOR_2, FLOOR_3 with FLOOR_3.
- Repeat the fast test at 60 fps with more light.
