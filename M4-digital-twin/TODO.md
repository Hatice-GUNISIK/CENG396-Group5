# Digital Twin and Analytics - to-do list

Türkçe: [TODO.tr.md](TODO.tr.md)

Last updated 3 December 2026. Demo on 4 December, final on 30 December.

Mock simulation, replay and OFF/ON records work and pass their tests. Most of what
is missing has to do with real data and depends on the other modules. What we
expect from each module, and how we plan to coordinate, is in
[EXPECTATIONS.md](EXPECTATIONS.md); the open questions are repeated briefly here.

## Waiting on the other modules

### M1 (stabilizer and shaking)

- [ ] Status record format: stabilizer state, stage position, limit and fault flags
- [ ] Shaking program: can the same program be repeated for the OFF and ON runs?
- [ ] `shake_started` / `shake_stopped` events with the program description
- [ ] Who owns the absolute stage position: M1 or the camera?
- [ ] Port (5001 proposed) and a 30-second sample file
- [ ] M1 pushes its current work to its folder so we can look for a common format

Until these arrive, live mode shows the stabilizer as "UNKNOWN" and a run's input
as "set by Module 1, not reported".

### M2 (IMU sensors)

- [ ] Section 3 of `EXPECTATIONS.md` sent to M2, and their answer
- [ ] Sensors on base, stage, floor 1 and roof, +X checked on the hardware
- [ ] Sample rate (at least 100 Hz), range and filter
- [ ] Port (5002 proposed) and a 30-second sample file with one sync tap

### M3 (camera)

- [ ] Is the format in M3's proposal final? Our reader is written and tested against it.
- [ ] Is it right that "reference_lost" makes every value invalid?
- [ ] How is the zero point taken: at the start of each trial, or against a fixed reference?
- [ ] Frame rate and latency, port (5003 assumed), a short real recording

### Whole group

- [ ] How the clocks are matched: same computer, sync tap or time query
- [ ] +X means the same physical direction for everyone
- [ ] Ports and addresses on the demo laptop

## Our side

Done since 30 November:

- [x] Simulation waits for Space at start; R resets to t = 0
- [x] Mock screen cleaned up (no recording controls or status badges in mock)
- [x] OFF/ON records: create, record OFF and ON runs, load, play, compare
- [x] Runs aligned at the shaking start and cut to the same length
- [x] Input wave stored per run; warning when OFF and ON inputs differ
- [x] Example mock record in `records/example_mock`
- [x] One expectations document for all modules (`EXPECTATIONS.md`)

Before the demo (4 December):

- [ ] Rehearse the demo from start to finish on the presentation laptop
- [ ] Move the project out of the iCloud Desktop folder on the demo laptop (iCloud
      offloads the files and the server then starts slowly)
- [ ] Regenerate the verification report and check it
- [ ] Go over the dashboard together with Enes

Once the data formats arrive:

- [ ] Write the M2 reader
- [ ] Write the M1 reader; use its shaking start/stop events to align OFF and ON
      runs instead of detecting the start from the base signal
- [ ] Match the live acceleration channels to the sensors M2 actually installs
- [ ] Add two ratios to the comparison: stage ÷ base (what the stabilizer does) and
      roof ÷ stage (how the structure responds)
- [ ] Clock matching with tap detection or time query
- [ ] Retune the 250 ms gap, 60 % coverage and 25 % input-match limits with real
      recordings. The current values are guesses.

Before the final (30 December):

- [ ] Record OFF and ON runs on the real hardware and compare them
- [ ] Add the measured latency and frame rate to the report (not measured yet)
- [ ] Close the verification plan items still marked "partial" or "not possible"
- [ ] Bring `INTEGRATION.md` up to date

## Known gaps

- On the real system OFF and ON are two separate runs. The shaking is never
  exactly the same, so the base input of both runs is always shown with the result.
- The shaking start is detected from the base signal (first movement above 15 % of
  the largest excursion). M1's start/stop events will replace this.
- Latency, jitter and the real sample rate have not been measured, because no real
  source is connected yet.
- In mock mode the stabilizer is a simple model made of a gain and a delay. It does
  not represent how the real motor behaves.
