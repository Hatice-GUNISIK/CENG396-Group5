# Module 3 – Computer Vision & Tracking: documents

After the module demonstrations the instructor asked that the **acceleration be obtained by our own
calculation**; displacement is no longer the main focus. The documents were revised for that.

| File | What it is |
|---|---|
| `Strata_Module3_Documentation.pdf` | Software design, **revision 2** (7 Dec 2026): acceleration as the main output, new function F22, Section 6 on the acceleration calculation (method, frequency response, limits, validation), acceleration fields in the record, acceleration tests. |
| `Module3_Progress_Report_Rev2.pdf` | Progress report, **revision 2**: acceleration results of the five recorded tests, plots, 25 automated tests, updated progress and next steps. |
| `Module3_Progress_Report.pdf` | The first progress report (displacement-focused), kept unchanged for reference. |
| `source/` | HTML sources, figures and `build.sh` for the two revised PDFs (headless Google Chrome, no LaTeX needed). |

The acceleration is calculated from camera positions and has **not yet been compared with an accelerometer**.
Code and results: [`M3-computer-vision/`](../../M3-computer-vision/).
