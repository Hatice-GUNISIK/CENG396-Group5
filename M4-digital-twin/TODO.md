# Digital Twin and Analytics - to-do list

Türkçe: [TODO.tr.md](TODO.tr.md)

Last updated 30 November 2026. Demo on 4 December, final on 30 December.

Mock simulation and replay work and pass their tests. Most of what is missing has to
do with real data and depends on information from the other modules.

## What we need from the other modules

### M1 (stabilizer and control)

- [ ] The format of the data they send: field names, units, status codes
- [ ] Stage position relative to the base (mm), with a timestamp
- [ ] Whether control is on or off
- [ ] Limit and fault warnings (hit the end stop, motor error and so on)
- [ ] Which port and which kind of connection (TCP or serial)
- [ ] Who reports the absolute stage position, M1 or the camera with a marker? The
      group needs to decide.

Until these arrive, the control state shows "UNKNOWN" in live mode.

### M2 (IMU sensors)

- [ ] Has `contracts/M2_IMU_DIRECTIVE.md` been sent to M2? Did they reply?
- [ ] Where the four sensors go. Our suggestion: base, stage, floor 1 and roof.
- [ ] Sample rate (at least 100 Hz), measuring range, filter used
- [ ] +X direction checked on the hardware. All four sensors must face the same way.
- [ ] Whether gravity is removed
- [ ] Port (we suggest 5002)
- [ ] A 30-second sample recording

### M3 (camera)

- [ ] Is the format in M3's PDF final? Our reader was written and tested against it.
- [ ] Is it right that "reference_lost" makes every value invalid?
- [ ] How is the zero point taken? At the start of each trial, or against a fixed
      reference?
- [ ] Frame rate and latency
- [ ] Port (5003 assumed for now)
- [ ] A short recording from the real camera

### Whole group

- [ ] How the clocks are matched. Options: everything runs on the same computer, the
      base is struck once at the start of each trial, or the clock is asked with a ping.
- [ ] +X means the same physical direction for everyone
- [ ] Connection method. For now we assume line-by-line JSON over TCP (M3's proposal).

## Our side

Before the demo (4 December):

- [ ] Rehearse the demo from start to finish on the presentation laptop
- [ ] Record a screen capture of the dashboard
- [ ] Regenerate the verification report and check it
- [ ] Go over the dashboard together with Enes

Once the data formats arrive:

- [ ] Write the M2 reader (four sensors, `M2_IMU_DIRECTIVE.md` format)
- [ ] Write the M1 reader
- [x] Mock simulation has an acceleration channel on every layer (base, stage,
      floors 1-3), in the colour of its layer
- [ ] Match the live acceleration channels to the sensors M2 actually installs
- [ ] Add two ratios to the comparison: stage ÷ base (what the stabilizer does) and
      roof ÷ stage (how the structure responds)
- [ ] Clock matching with tap detection or ping
- [ ] Retune the 250 ms gap and 60 percent coverage limits with real recordings. The
      current values are guesses.

Before the final (30 December):

- [ ] Record OFF and ON trials on the real hardware and compare them
- [ ] Add the measured latency and frame rate to the report (not measured yet)
- [ ] Close the verification plan items still marked "partial" or "not possible"
- [ ] Bring `INTEGRATION.md` up to date

## Known gaps

- In live mode OFF and ON cannot be shown at the same time. On the real system two
  separate trials have to be recorded and compared. The base motion will not be the
  same in both, so the ratio (roof ÷ base) should be used.
- Latency, jitter and the real sample rate have not been measured, because no real
  source is connected yet.
- In mock mode the stabilizer is a simple model made of a gain and a delay. It does
  not represent how the real motor behaves.
