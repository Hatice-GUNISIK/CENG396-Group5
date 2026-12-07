# Digital Twin and Analytics - to-do list

Türkçe: [TODO.tr.md](TODO.tr.md)

Last updated 4 December 2026. Demo on 4 December, final on 30 December.

Mock simulation, replay and OFF/ON records work and pass their tests. Most of what
is missing has to do with real data and depends on the other modules. What we
expect from each module, and how we plan to coordinate, is in
[EXPECTATIONS.md](EXPECTATIONS.md); the open questions are repeated briefly here.

## Waiting on the other modules

### M1 (stabilizer and shaking)

Nothing from M1 in the repository yet (`M1-hardware/` holds only its README).

- [ ] Status record format: stabilizer state, stage position, limit and fault flags
- [ ] Shaking program: can the same program be repeated for the OFF and ON runs?
- [ ] `shake_started` / `shake_stopped` events with the program description
- [x] Absolute stage position: the camera's FLOOR_1 marker (floor 1 is fixed to the stage)
- [ ] Port (5001 proposed) and a 30-second sample file
- [ ] M1 pushes its current work to its folder so we can look for a common format

Until these arrive, live mode shows the stabilizer as "UNKNOWN" and a run's input
as "set by Module 1, not reported".

### M2 (IMU sensors)

A first capture arrived (`test-data/m2/imu_capture.ndjson`): our format, 100 Hz,
18.6 s, MPU-6500 with its 92 Hz built-in low-pass declared. Only BASE was
connected; the other sensors are reported "disconnected". It used the IDs `BASE`,
`STAGE`, `FLOOR_1`, `FLOOR_3`; M2 has been told to use `BASE`, `STAGE`, `FLOOR_2`,
`FLOOR_3`.

- [x] Format of section 3 of `EXPECTATIONS.md` followed
- [x] Sample rate (100 Hz), range (±4 g) and filter declared
- [ ] The four sensors connected, with the agreed IDs
- [ ] +X checked on the hardware (the capture says "not yet defined")
- [ ] One check run with sensors on both the stage and floor 1, to show they move as one
- [ ] Port (5002 proposed), and a 30-second capture with all sensors and one sync tap

### M3 (camera)

Five test runs arrived (`M3-computer-vision/results/`, copied to `test-data/m3/`).
All of them read in our dashboard with no rejected record.

- [x] Format of M3's proposal followed; our reader accepts it as is
- [x] Frame rate: 30 fps
- [ ] Timing is relative to the video start only: a sync tap (or the same computer)
      is needed before camera and IMU data can be compared
- [ ] Live sending over TCP (port 5003): not built yet on M3's side
- [ ] Fast motion: most of the travel happens while markers are invalid (motion
      blur), so fast shaking is poorly measured. Shorter exposure or more light?
- [ ] Is it right that "reference_lost" makes every value invalid?
- [ ] How is the zero point taken: at the start of each trial, or against a fixed reference?

### Whole group

- [ ] How the clocks are matched: same computer, sync tap or time query
- [ ] +X means the same physical direction for everyone
- [ ] Ports and addresses on the demo laptop

## Our side

Done since 3 December:

- [x] Stage and floor 1 merged into one layer ("stage / floor 1"), drawn as two
      stacked rectangles; M2 sensors BASE, STAGE, FLOOR_2, FLOOR_3
- [x] M2 file reader (`adapters/imu.py`), used in replay; live wiring left for later
- [x] `test-data/` with M3's and M2's real test outputs, chosen from a list in Replay
      (no path typing); relative replay paths work from any folder
- [x] Three real earthquake records as mock inputs (İzmit 1999, Kahramanmaraş 2023,
      İstanbul 2025); step, short pulse, constant, no motion, sawtooth, triangle and
      square removed from the menu (kept only for verification)
- [x] OFF/ON section: one line per floor in "reduction over time" with legend
      toggles, the "ideal reduction" line, a layer choice for the OFF/ON chart, and
      the details moved to a side card
- [x] Screenshots for the presentation (`screenshots/`)
- [x] Camera + IMU fusion per layer (`app/fusion.py`): the IMU's acceleration is
      integrated twice between camera frames, the camera corrects drift and the IMU
      offset is learnt; the 3D view uses the fused position; comparison card; a
      "realistic sensor errors" mock switch; scenario S20
- [ ] Stabilizer OFF/ON: acceleration reduction per floor and roof/base acceleration ratio
- [ ] Fourier view: input wave split into its frequency components, spectrum of each
      floor, transfer function and natural frequency

Done between 30 November and 3 December:

- [x] Simulation waits for Space at start; R resets to t = 0
- [x] Mock screen cleaned up (no recording controls or status badges in mock)
- [x] OFF/ON records: create, record OFF and ON runs, load, play, compare
- [x] Runs aligned at the shaking start and cut to the same length
- [x] Input wave stored per run; warning when OFF and ON inputs differ
- [x] Example mock record in `records/example_mock`
- [x] One expectations document for all modules (`EXPECTATIONS.md`)

Before or right after the demo:

- [ ] Rehearse the demo from start to finish on the presentation laptop
- [ ] Move the project out of the iCloud Desktop folder on the demo laptop (iCloud
      offloads the files and the server then starts slowly, after the launcher
      has stopped waiting, so no browser tab opens)
- [ ] A replayed M3 or M2 test file is labelled "recorded synthetic"; it should say
      "recorded live"
- [ ] At the end of a replay the source is shown as "disconnected"; it should say
      "finished"
- [x] 3D structure view replaces the 2D front view (Enes); rotation direction and trackpad zoom fixed

Once the data formats arrive:

- [ ] Wire the M2 reader into live mode (port 5002)
- [ ] Write the M1 reader; use its shaking start/stop events to align OFF and ON
      runs instead of detecting the start from the base signal
- [ ] Add two ratios to the comparison: stage ÷ base (what the stabilizer does) and
      roof ÷ stage (how the structure responds)
- [ ] Clock matching with tap detection or time query
- [ ] Retune the 250 ms gap, 60 % coverage and 25 % input-match limits with real
      recordings. The current values are guesses.

Before the final (30 December):

- [ ] Record OFF and ON runs on the real hardware and compare them
- [ ] Add the measured latency and frame rate to the report (not measured yet)
- [ ] Close the verification plan items still marked "partial" or "not possible"

## Known gaps

- On the real system OFF and ON are two separate runs. The shaking is never
  exactly the same, so the base input of both runs is always shown with the result.
- The shaking start is detected from the base signal (first movement above 15 % of
  the largest excursion). M1's start/stop events will replace this.
- Latency, jitter and the real sample rate have not been measured, because no real
  source is connected live yet.
- In mock mode the stabilizer is a simple model made of a gain and a delay. It does
  not represent how the real motor behaves; the reductions it shows are ideal-case
  figures. A real system is expected to do noticeably worse.
- The real earthquake records are scaled to the chosen amplitude by their largest
  displacement, not by acceleration; their time scale is not compressed for the
  model's size.
