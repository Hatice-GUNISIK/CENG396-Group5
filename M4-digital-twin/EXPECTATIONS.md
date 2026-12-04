# What Digital Twin and Analytics expects from the other modules

Türkçe: [EXPECTATIONS.tr.md](EXPECTATIONS.tr.md)

Last updated 4 December 2026. This is a proposal, not a final contract. Field names
can change if a module has a good reason; tell us and we adapt our side.

Digital Twin and Analytics only **reads** data. It shows the structure live,
records trials and compares stabilizer OFF with ON. It never sends a command to
the motor or the sensors, and every other module must keep working when the
dashboard is closed.

---

## 1. How we plan to work together

### 1.1 One way of sending data for everyone

- Each module runs a small **TCP server** and sends its data line by line: **one
  JSON object per line** (NDJSON), UTF-8, ending with `\n`.
- The dashboard connects to each module as a client and reconnects by itself if
  the connection drops.
- Ports: **M1 → 5001, M2 → 5002, M3 → 5003**. All modules on the same laptop or on
  the same local network.
- Sending must not depend on us: keep measuring whether the dashboard is
  connected or not.

### 1.2 Rules every record follows

| Rule | Why |
|---|---|
| `t_ms`: milliseconds from the device's own **monotonic** clock (never wall-clock time), taken when the value is measured, not when it is sent | we put all modules on one timeline |
| `sequence`: +1 per record, starting at 0 | we detect lost, repeated and reordered data |
| A missing or untrusted value is `null` with `"valid": false` and a `reason` | a `0` or the previous value would be shown as a real measurement |
| Units: displacement in **mm**, acceleration in **m/s²** | no conversions hidden in between |
| **+X is the same physical direction** for every module | otherwise floors appear to move against each other |
| A `status` record on connect and every few seconds; an `event` record when something changes | the dashboard shows each source's health |

### 1.3 Matching the clocks

Every device has its own clock, so 1250 ms on the camera is not 1250 ms on the
IMU board. The group has to pick one of these (they can be combined):

1. **Same computer:** all producer programs run on one laptop and use its
   monotonic clock. Simplest.
2. **Sync tap:** at the start of each trial the base is struck once. The spike
   appears in the camera and the IMU data and we line them up on it.
3. **Time query:** we send `{"type":"time_request","nonce":"..."}`, the module
   replies at once with its current `t_ms`. We estimate the offset from the round
   trip.

Until one is agreed, the dashboard marks those streams "unmapped" and keeps them
out of cross-module comparisons.

### 1.4 OFF/ON trials (records)

This is how the final result is produced:

1. The operator creates a record in the dashboard (**Create new record**).
2. **OFF run:** M1 runs its shaking program with the stabilizer OFF; we record.
3. **ON run:** M1 runs **the same program** with the stabilizer ON; we record.
4. The dashboard aligns both runs at the moment the shaking starts, cuts the
   longer run to the shorter one, and compares the floors' RMS motion. It shows
   the base input of both runs next to the result and warns if they differ by
   more than 25 %, if the input programs differ, or if M1 reported a different
   stabilizer state than the run's label.

The dashboard only labels a run OFF or ON. Switching the stabilizer is M1's job.

### 1.5 Steps to integration

1. Each module sends us a **30-second sample file** of its real output (the raw
   lines exactly as sent), plus the host and port.
2. We write or adjust our reader and test it against that file. Nothing is
   changed in the other module's folder.
3. Live test on the same network: we connect, check rates, gaps and timing.
4. Full OFF/ON dry run with all modules before the demo.

Questions and format changes: write to Semih or Enes. When a format changes,
update the sample file too. This file is updated when something is agreed.

---

## 2. Module 1 (stabilizer and shaking)

M1 produces the shaking and runs the stabilizer, so it is the source of truth
for "what shook the structure" and "was the stabilizer on".

### 2.1 Status record, 20–50 times per second, port 5001

```json
{"type":"status","schema_version":1,"source":"m1","trial_id":"none",
 "sequence":812,"t_ms":40612.5,"timing_basis":"device_monotonic",
 "control_state":"ON","stage_relative_x_mm":-1.84,
 "limit_flags":[],"fault":null}
```

| Field | Meaning |
|---|---|
| `control_state` | `"ON"`, `"OFF"` or `"FAULT"`. Never guessed: if the state is not known, say `"UNKNOWN"` |
| `stage_relative_x_mm` | stage position relative to the base, mm, `null` if not measured. Optional, but it lets us separate what the stabilizer did from how the building responded |
| `limit_flags` | e.g. `["stroke_saturated"]` when the stage hits its travel limit |
| `fault` | `null`, or a short text such as `"motor_overcurrent"` |

### 2.2 Shaking program events

Sent once when the shaking starts and once when it stops:

```json
{"type":"event","schema_version":1,"source":"m1","t_ms":41000.0,
 "kind":"shake_started",
 "program":{"program_id":"sine_10mm_0p7hz","waveform":"sine",
            "amplitude_mm":10,"frequency_hz":0.7,"duration_s":20}}
{"type":"event","schema_version":1,"source":"m1","t_ms":61000.0,"kind":"shake_stopped"}
```

With these we can (a) check that the OFF and ON runs got the same input, and
(b) cut both runs at exactly the shaking start and end instead of detecting them
from the base signal.

Also send `{"kind":"control_changed","control_state":"OFF"}` when the
stabilizer is switched, and `limit_reached` / `fault` events when they happen.

### 2.3 What we need to know from M1

- [ ] Is the shaking a fixed program (which ones: sine, sweep, recorded quake)?
      Can the same program be repeated exactly for the OFF and ON runs?
- [ ] Can M1 send the status record and the two shaking events above?
- [x] Absolute stage position: the camera's `FLOOR_1` marker (floor 1 is fixed to
      the stage). `stage_relative_x_mm` from M1 is still welcome as a second view.
- [ ] Stage travel limit (mm) and the controller's update rate
- [ ] A 30-second sample file with one OFF and one ON stretch

Until M1's format is agreed, live mode shows the stabilizer as `UNKNOWN` (never
as OFF) and the input of a run as "set by Module 1, not reported".

---

## 3. Module 2 (IMU sensors)

### 3.1 Sensors and placement

Four X-axis accelerometers, one on every layer that moves on its own. In the
model **floor 1 is fixed to the stabilizer stage**, so they are one layer,
"stage / floor 1", and one sensor covers both.

| `id` | Mounted on | Why |
|---|---|---|
| `BASE` | lower shaking base | the input; every result is compared against it |
| `STAGE` | stage / floor 1 (one rigid layer) | what the building actually receives; separates the stabilizer from the structure |
| `FLOOR_2` | second floor | the middle of the structure |
| `FLOOR_3` | roof | the main result |

No separate `FLOOR_1` sensor: it would measure the same thing as `STAGE`. Once,
with both fitted, a short check that the two signals agree within noise proves
the stage and floor 1 really move as one.

All four point **+X the same way** (push the structure gently toward +X: all four
spike with the same sign), are fixed rigidly at the centre of their layer with no
rubber or play, and ideally are the same model with the same settings.

### 3.2 Timing

- All four are read in **one cycle** and share one `t_ms`. If they sit on
  separate boards with separate clocks, each board is its own `source`
  (`m2_imu_a`, `m2_imu_b`) and the status record says so.
- At least **100 Hz** (200 Hz preferred), steady.
- The sync tap at the start of a trial (section 1.3) must not be filtered away.
- Optional but helpful: answer `time_request` as in section 1.3.

### 3.3 Measurement record, port 5002

```json
{"type":"measurement","schema_version":1,"source":"m2_imu","trial_id":"none",
 "sequence":18342,"t_ms":183420.512,"timing_basis":"device_monotonic",
 "sensors":[
   {"id":"BASE",    "ax_m_s2": 0.412, "valid":true,  "reason":"ok"},
   {"id":"STAGE",   "ax_m_s2":-0.051, "valid":true,  "reason":"ok"},
   {"id":"FLOOR_2", "ax_m_s2": 0.087, "valid":true,  "reason":"ok"},
   {"id":"FLOOR_3", "ax_m_s2": null,  "valid":false, "reason":"saturated"}]}
```

- `ax_m_s2`: X acceleration in **m/s²** (not g, not raw counts), **gravity
  removed** (subtract the at-rest bias measured at startup). `null` when not valid.
- All four sensors appear in **every** record, even a failed one.
- `reason`: `"ok"`, `"saturated"`, `"read_error"`, `"disconnected"` or
  `"not_calibrated"`. A value at full scale is `null` + `"saturated"`, never the
  clipped number.
- `t_ms` with at least 0.1 ms resolution. Above 200 Hz, up to 50 ms of cycles
  may be batched as `"samples":[{sequence,t_ms,sensors}, ...]`.

### 3.4 Status and events

On connect and every 2 seconds:

```json
{"type":"status","schema_version":1,"source":"m2_imu","t_ms":183421.0,
 "state":"ok","sample_rate_hz":200,"full_scale_g":4,
 "gravity_removed":true,"bias_m_s2":{"BASE":0.031,"STAGE":-0.012,"FLOOR_2":0.004,"FLOOR_3":0.019},
 "x_axis":"+X points toward the camera","filters":"none",
 "clock":"device_monotonic, single board","dropped_lines":0,"firmware":"m2-0.1.0"}
```

`filters` names every filter the sensor or firmware applies, including its
built-in bandwidth, or says `"none"`. Events (only on change): `sensor_lost`,
`sensor_recovered`, `saturation_start`, `saturation_end`, `clock_reset`,
`config_changed`, e.g.
`{"type":"event","schema_version":1,"source":"m2_imu","t_ms":183500.2,"kind":"sensor_lost","sensor_id":"FLOOR_2","reason":"I2C read timeout"}`.

Not allowed: sending `0` or a repeated value for a missing reading; timestamping
at send time or with wall-clock time; resetting `sequence`/`t_ms` without a
`clock_reset` event; integrating to velocity or displacement; any undeclared
filter, axis change or sign flip.

### 3.5 Self-check before sending us the sample file

Run the producer, then this script on the same machine (Python 3.8+, nothing to
install). It reads 5 seconds and checks the rules above:

```python
import json, socket, sys, time
HOST, PORT, SECONDS = "127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 5002, 5
IDS = {"BASE", "STAGE", "FLOOR_2", "FLOOR_3"}
s = socket.create_connection((HOST, PORT), timeout=3); f = s.makefile("r", encoding="utf-8")
end, errors, meas, status, last_seq, last_t = time.time() + SECONDS, [], 0, 0, None, None
def err(m):
    errors.append(m)
while time.time() < end:
    line = f.readline()
    if not line: err("connection closed"); break
    if not line.endswith("\n"): err("line not newline-terminated")
    try: r = json.loads(line, parse_constant=lambda c: err(f"non-JSON constant {c}"))
    except ValueError as e: err(f"invalid JSON: {e}"); continue
    if r.get("type") == "status": status += 1; continue
    if r.get("type") != "measurement": continue
    cycles = r["samples"] if "samples" in r else [r]
    for c in cycles:
        meas += 1; seq, t = c.get("sequence"), c.get("t_ms")
        if not isinstance(seq, int) or not isinstance(t, (int, float)): err("missing sequence/t_ms"); continue
        if last_seq is not None and seq != last_seq + 1: err(f"sequence jump {last_seq}->{seq}")
        if last_t is not None and t <= last_t: err(f"t_ms not increasing {last_t}->{t}")
        last_seq, last_t = seq, t
        got = {x.get("id") for x in c.get("sensors", [])}
        if got != IDS: err(f"sensors {sorted(got)} != {sorted(IDS)}")
        for x in c.get("sensors", []):
            v, ok = x.get("ax_m_s2"), x.get("valid")
            if ok and not isinstance(v, (int, float)): err(f"{x.get('id')}: valid but value {v!r}")
            if not ok and v is not None: err(f"{x.get('id')}: invalid but value {v!r} (must be null)")
            if ok and abs(v) > 200: err(f"{x.get('id')}: {v} m/s2 - wrong unit?")
rate = meas / SECONDS
if status == 0: err("no status record received")
if rate < 100: err(f"rate {rate:.0f} Hz < 100 Hz")
print(f"{meas} cycles, {rate:.0f} Hz, {status} status records")
print("PASS" if not errors else "FAIL\n" + "\n".join(sorted(set(errors))[:20]))
```

By hand on the hardware: all four near 0 m/s² at rest; one base tap spikes on
`BASE` first and then the others; unplugging one sensor makes it `null` and sends
`sensor_lost` while the others keep going.

### 3.6 What we received and what is still open

M2's first capture (`test-data/m2/imu_capture.ndjson`, 18.6 s) follows this section:
measurement and status records, 100 Hz, ±4 g, gravity removed, the MPU-6500's 92 Hz
built-in low-pass declared in `filters`, one board and one clock. Our reader plays it
back in the dashboard (Replay → Module 2 · IMU). Only `BASE` was connected; it read
`not_calibrated` for the first second, then `ok`. That capture used the IDs `BASE`,
`STAGE`, `FLOOR_1`, `FLOOR_3`; the agreed set is `BASE`, `STAGE`, `FLOOR_2`, `FLOOR_3`
(no separate `FLOOR_1`, see 3.1), and M2 has been told.

- [x] Record format, rate, range and filter
- [ ] The four sensors connected, with the agreed IDs
- [ ] +X checked on the hardware (the capture says `"x_axis":"not yet defined"`)
- [ ] Live sending on port 5002 (our reader is ready; we wire it into live mode
      once the four sensors run)
- [ ] A 30-second capture with all four sensors and one sync tap

---

## 4. Module 3 (camera)

Our reader already follows the format in M3's proposal and is tested with
it. One record per camera frame, port **5003**:

```json
{"type":"measurement","schema_version":1,"source":"cv_live","frame_id":1203,
 "t_ms":40100.0,"timing_basis":"device","status":"ok",
 "markers":[{"name":"BASE","id":10,"x_mm":3.21,"confidence":0.97,"valid":true,"reason":"ok"},
            {"name":"FLOOR_1","id":21,"x_mm":4.02,"confidence":0.95,"valid":true,"reason":"ok"}],
 "events":[]}
```

- Markers: **BASE, FLOOR_1, FLOOR_2, FLOOR_3**, signed X displacement in mm.
- Floor 1 is fixed to the stage, so the `FLOOR_1` marker (ID 21) is the position
  of the "stage / floor 1" layer. It gives the absolute stage position; no extra
  marker is needed.
- A marker that is not seen is `valid:false` with a reason; it is not dropped.
- `reference_lost` makes every value in that frame invalid (we treat it that
  way today; please confirm).

What we received: five test runs from video (`M3-computer-vision/results/`, copied
to `test-data/m3/` and playable from Replay → Module 3 · camera): at rest, known
motion, fast motion, floor marker lost, reference marker lost. All five are read by
our reader with no rejected record. Findings:

- 30 frames per second; `t_ms` counts from the start of the video
  (`"timing_basis":"video_timestamps"`), so the camera's time has to be matched to the
  other modules (sync tap or same computer, section 1.3).
- In the fast-motion run most of the travel happens while markers are invalid
  (motion blur), so fast shaking is poorly measured. Shorter exposure or more light
  would help.
- Events inside the measurement records (`{"type":"marker_lost","id":10,...}`)
  follow M3's proposal and our reader turns them into dashboard events. The
  separate `events.jsonl` holds the same events; we do not need it.
- No live sending yet: M3's README lists the TCP link to Module 4 as not done.

Open with M3:

- [x] Record format: the proposal's format, read as is
- [x] Frame rate: 30 fps (from video)
- [ ] Live sending on port 5003
- [ ] How the zero point is taken: at the start of each trial or against a fixed
      reference?
- [ ] Delay from frame capture to the record being sent
- [ ] Motion blur at fast shaking

---

## 5. Decisions for the whole group

- [ ] Clock matching: same computer, sync tap or time query (section 1.3)
- [ ] +X physical direction, written down and marked on the setup
- [ ] Ports and host addresses for the demo laptop
- [x] Absolute stage position: M3's `FLOOR_1` marker, since floor 1 is fixed to the stage
- [ ] The shaking programs used for the OFF/ON trials

## 6. What already works on our side

So other modules know what they can test against today:

- Mock simulation, replay and live mode in one local dashboard (`python3 -m app`)
- Live M3 reader, tested; M1 and M2 connections open and logged raw
- M2 reader for section 3's format, used in replay today, ready for live
- The other modules' test outputs (`test-data/`) chosen from a list in Replay, so
  each module can see its own data in the dashboard
- Records: OFF and ON runs saved together under `records/`, played back,
  aligned at the shaking start, trimmed to the same length and compared with
  warnings
- An example record made from the mock simulation (`records/example_mock`),
  marked as mock everywhere
- 165 automatic tests and an independent verification report
