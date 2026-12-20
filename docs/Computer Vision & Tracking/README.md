# Module 3 – Computer Vision & Tracking: documents

After the module demonstrations the instructor asked that the **acceleration be obtained by our own
calculation**; displacement is no longer the main focus. The documents were revised for that.

| File | What it is |
|---|---|
| `Strata_Module3_Documentation_Rev3.pdf` | Software design, **revision 3 (20 Dec 2026)**: every function as now built, the shorter acceleration window for the crank, live camera and raw recording, lens calibration, mock records, TCP delivery to Module 4, the supporting tools, the tests completed, the planned tests on the rig with the presentation camera (Section 8.3: what will be done, the tool, the acceptance criterion), and the implementation status with a progress table. It states which functions were designed but not yet implemented at revision 2 (F02, F03, F05 live, F07, F15, F18 raw recording, F19). |
| `Module3_Progress_Report_Rev3.pdf` | Progress report, **revision 3 (20 Dec 2026)**: requirements and evidence, progress, results on the five recorded videos, the live delivery to Module 4 without a camera, the rigid-card check and its limits, and a pointer to the planned tests. |
| `Strata_Module3_Documentation.pdf` | Software design, revision 2 (7 Dec 2026), kept as sent. Superseded by revision 3. |
| `Module3_Progress_Report_Rev2.pdf` | Progress report, revision 2 (7 Dec 2026), kept as sent. Superseded by revision 3. |
| `source/` | HTML sources, figures and the build script. |

Build the PDFs (macOS or Windows; needs Google Chrome, Microsoft Edge or Chromium, nothing else):

    python source/build.py                                  the current documents (revision 3 of both)
    python source/build.py Strata_Module3_Documentation     one by name, e.g. revision 2

`CHROME` can point to a browser that is not in its usual place. The fonts differ between systems
(Charter on macOS, Georgia on Windows), so page breaks can differ slightly.

The acceleration is calculated from camera positions and has **not yet been compared with an accelerometer**
or a known motion. Code and results: [`M3-computer-vision/`](../../M3-computer-vision/).
