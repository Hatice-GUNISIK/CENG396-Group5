# Test data from the other modules

Real outputs the other modules produced while testing, kept here so they can be
replayed in the dashboard: choose **Data source → Replay (file)**, then pick a
file from the **Replay file** list. No path needs typing. Any `.jsonl` or
`.ndjson` file dropped into these folders shows up in the list after a page reload.

| File | From | What it is |
|---|---|---|
| `m3/Durgun.jsonl` | Module 3 (camera) | structure at rest |
| `m3/Bilinen_Hareket.jsonl` | Module 3 | known, hand-measured motion |
| `m3/Hizli_Hareket.jsonl` | Module 3 | fast motion |
| `m3/Kat_Kaybi.jsonl` | Module 3 | a floor marker lost from view |
| `m3/Referans_Kaybi.jsonl` | Module 3 | the reference marker lost from view |
| `m2/imu_capture.ndjson` | Module 2 (IMU) | 18.6 s at 100 Hz, only the BASE sensor connected; uses the older IDs `STAGE`, `FLOOR_1`, `FLOOR_3` for the others |

The M3 files are copies of `M3-computer-vision/results/<run>_Module3/measurements.jsonl`
(30 fps, timing relative to the video start). The M2 file is the capture M2 sent on
3 December.

These are test recordings, not trials: their timing is each module's own and
they are not aligned with each other.
