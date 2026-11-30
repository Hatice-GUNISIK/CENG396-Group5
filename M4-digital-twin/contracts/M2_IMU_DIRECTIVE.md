# Directive for Module 2 (IMU sensors): output contract for Digital Twin and Analytics

**From:** Digital Twin and Analytics, STRATA, CENG396 Group 5
**To:** Module 2 (IMU sensors), and any assistant implementing Module 2's software
**Status:** proposal v1, 30 November 2026. Field names may be negotiated. The
timing rules in section 3 are not negotiable, because synchronization depends on them.

---

## 0. Instructions to the implementer (read first)

You are implementing the **output side** of Module 2: the software that reads four
accelerometers and streams their readings to Digital Twin and Analytics over the network.

- Implement exactly what this document specifies. Where it says **MUST**, do not
  substitute an alternative. Where it says **SHOULD**, do it unless the hardware
  makes it impossible, and then say so in the status record (section 6).
- **Do not modify any other module's code.** Digital Twin and Analytics adapts to this contract; you
  do not need to edit Digital Twin and Analytics.
- **Do not invent measurements.** If a value cannot be read, send `null` with a
  reason. Never send `0`, the previous value, or an interpolated value in its place.
- **Do not post-process silently.** No integration to velocity or displacement, no
  filtering, no sign flips, no unit conversion beyond what section 5 requires.
  Anything the firmware does to the signal must be declared in the status record.
- When something in this document conflicts with the hardware, keep the rule,
  report the conflict in the status record, and list it in the report-back in
  section 10. Do not quietly change the format.
- Before you report the work as done, pass every check in section 9.

## 1. Purpose

Digital Twin and Analytics shows a live digital twin of a 3-storey model building on an actively
stabilized base. Module 3 (camera) supplies **displacement**; Module 2 supplies
**acceleration**. Digital Twin and Analytics can compare floors, and compare acceleration with
camera displacement, only if every Module 2 sample has a timestamp it can map onto
one shared trial timeline. That is the main point of this contract.

## 2. Sensors and placement

Four single-axis readings (X axis) from four IMUs:

| `id` | Mounted on | Why |
|---|---|---|
| `BASE` | lower shaking base | the input motion; every result is normalized by it |
| `STAGE` | upper stabilizer stage (the platform the building stands on) | what the building actually receives; separates actuator performance from structural response |
| `FLOOR_1` | first floor | the first storey takes the largest inter-storey drift |
| `FLOOR_3` | third floor (roof) | the main performance figure |

Floor 2 has no IMU on purpose: the camera covers it.

Mounting requirements:

- **MUST:** All four sensors use the **same physical +X direction**. Verify this on
  the hardware: push the whole structure gently toward +X; all four readings
  must spike with the same sign.
- **MUST:** Each sensor is rigidly fixed, with no rubber pads and no play, at
  the centre of its layer. Off-centre mounting picks up rotation.
- **SHOULD:** Use the same sensor model and configuration on all four.

## 3. Timing rules (required for synchronization)

1. **MUST: device monotonic clock.** Every sample carries `t_ms`: milliseconds since an
   arbitrary start on a clock that **never goes backwards** and is **not** wall-clock
   time. Use the microcontroller's monotonic microsecond timer, or
   `time.monotonic()` / `CLOCK_MONOTONIC` on a host. Wall-clock time (`datetime.now()`,
   NTP time, time of day) is forbidden for `t_ms`, because it can jump.
2. **MUST: one clock for all four sensors.** All four sensors are read in one
   acquisition cycle and share **one** `t_ms` per cycle. If they are on separate
   boards with separate clocks, each board is a separate `source` (see 4.1) and you
   must say so in the status record.
3. **MUST: timestamp at acquisition.** Take `t_ms` when the sensor is read, not
   when the line is sent. Network or buffering delay must not shift it.
4. **MUST: sequence number.** `sequence` is an integer that increases by exactly 1 per
   acquisition cycle, starting from 0 when the stream starts. Digital Twin and Analytics uses it to
   detect lost, repeated and reordered samples. Never reuse a value in one session.
5. **MUST: resolution.** Send `t_ms` with at least 0.1 ms resolution, as a decimal
   number (e.g. `183420.512`).
6. **SHOULD: steady rate.** Use a fixed sample rate of **at least 100 Hz** (200 Hz
   preferred) and report it in the status record.
7. **MUST: sync tap support.** At the start of each trial the operator strikes
   the base once, sharply. You need not detect it. Just do not filter or rate-limit
   it away: the spike must appear in the raw stream with its true `t_ms`. Digital Twin and Analytics
   aligns the IMU clock to the camera clock with this spike.
8. **SHOULD: time query.** On receiving the line
   `{"type":"time_request","nonce":"<string>"}` from the client, reply immediately with
   `{"type":"time_reply","nonce":"<same string>","t_ms":<current device t_ms>}`.
   Digital Twin and Analytics uses the round trip to estimate the clock offset and its uncertainty.
   If you cannot implement this, the sync tap (rule 7) is the fallback.

## 4. Transport

1. **MUST:** TCP **server** listening on a configurable host and port, **default port
   5002**. Digital Twin and Analytics connects as a client and reconnects on its own if the
   connection drops.
2. **MUST:** newline-delimited JSON (NDJSON). One JSON object per line, UTF-8,
   terminated by `\n`. No pretty-printing and no multi-line objects. A line must be
   under 1 MiB.
3. **MUST:** valid JSON only. `NaN`, `Infinity` and trailing commas are invalid.
   Use `null` for a missing value.
4. **MUST:** acquisition does not depend on a client. Keep sampling at the
   configured rate whether or not a client is connected. Do not block if a client
   reads slowly: drop the oldest unsent lines and count them in the status record.
5. **SHOULD:** accept more than one client at a time and send every line to each.
6. **MUST:** send a `status` record (section 6) immediately after a client connects.

### 4.1 Source name

`source` is `"m2_imu"`. If rule 3.2 forces separate boards, use `"m2_imu_a"`,
`"m2_imu_b"`, and so on: one clock per source name.

## 5. Measurement record

One line per acquisition cycle:

```json
{"type":"measurement","schema_version":1,"source":"m2_imu","trial_id":"T07",
 "sequence":18342,"t_ms":183420.512,"timing_basis":"device_monotonic",
 "sensors":[
   {"id":"BASE",    "ax_m_s2": 0.412, "valid":true,  "reason":"ok"},
   {"id":"STAGE",   "ax_m_s2":-0.051, "valid":true,  "reason":"ok"},
   {"id":"FLOOR_1", "ax_m_s2": 0.087, "valid":true,  "reason":"ok"},
   {"id":"FLOOR_3", "ax_m_s2": null,  "valid":false, "reason":"saturated"}]}
```

| Field | Type | Rule |
|---|---|---|
| `type` | string | always `"measurement"` |
| `schema_version` | integer | always `1` for this contract |
| `source` | string | see 4.1 |
| `trial_id` | string | the current trial name if Module 2 knows it, otherwise `"none"` |
| `sequence` | integer ≥ 0 | rule 3.4 |
| `t_ms` | number ≥ 0 | rule 3.1, time of acquisition |
| `timing_basis` | string | `"device_monotonic"` (or `"host_monotonic"` if a PC timestamps) |
| `sensors` | array | all four entries in every record, in any order, even when a sensor fails |
| `sensors[].id` | string | `BASE`, `STAGE`, `FLOOR_1` or `FLOOR_3` |
| `sensors[].ax_m_s2` | number or null | X acceleration in **m/s²** (not g, not raw counts), **gravity removed**. `null` when `valid` is false |
| `sensors[].valid` | boolean | `false` whenever the value cannot be trusted |
| `sensors[].reason` | string | `"ok"` when valid; otherwise one of `"saturated"`, `"read_error"`, `"disconnected"`, `"not_calibrated"` |

Rules:

- **Saturation:** if a reading is at or beyond the sensor's full scale, set it to
  `null` with `valid:false, reason:"saturated"`. Never send the clipped value.
- **Gravity:** with X horizontal, gravity on X should be close to 0. Subtract the
  at-rest bias measured during a still period at startup, and report the bias
  you used in the status record. If you cannot remove the bias, send the raw value
  and set `"gravity_removed": false` in the status record.
- **Batching (optional):** at rates above 200 Hz you may put several cycles into one line
  as `"samples":[{sequence,t_ms,sensors}, …]` in place of the top-level `sequence`,
  `t_ms` and `sensors`. Each cycle keeps its own `sequence` and `t_ms`. Do not batch
  more than 50 ms of data into one line.

## 6. Status record

Send it on connect and then every 2 seconds:

```json
{"type":"status","schema_version":1,"source":"m2_imu","t_ms":183421.0,
 "state":"ok","sample_rate_hz":200,"full_scale_g":4,
 "gravity_removed":true,"bias_m_s2":{"BASE":0.031,"STAGE":-0.012,"FLOOR_1":0.004,"FLOOR_3":0.019},
 "x_axis":"+X points toward the camera",
 "placement":{"BASE":"lower base centre","STAGE":"stage centre","FLOOR_1":"floor 1 centre","FLOOR_3":"roof centre"},
 "filters":"none","clock":"device_monotonic, single board",
 "dropped_lines":0,"firmware":"m2-0.1.0","notes":""}
```

`state` is `"ok"`, `"degraded"` (at least one sensor invalid) or `"error"`.
`filters` must describe any filtering the sensor or firmware applies, including
the built-in low-pass or bandwidth setting, or say `"none"`.

## 7. Event records

Send an event when something changes. Events report transitions only; do not
repeat one every sample:

```json
{"type":"event","schema_version":1,"source":"m2_imu","t_ms":183500.2,
 "kind":"sensor_lost","sensor_id":"FLOOR_1","reason":"I2C read timeout"}
```

`kind` is one of `sensor_lost`, `sensor_recovered`, `saturation_start`,
`saturation_end`, `clock_reset` (the device restarted and `t_ms` / `sequence`
started again from 0), `config_changed`.

## 8. Forbidden behaviours

- Sending `0` or a repeated value in place of a missing reading.
- Timestamping at send time, or with wall-clock time.
- Resetting `sequence` or `t_ms` without a `clock_reset` event.
- Integrating acceleration into velocity or displacement.
- Applying a filter, axis change or sign flip without declaring it in `status`.
- Leaving a failed sensor out of `sensors` (it must appear with `null`).
- Sending units other than m/s².

## 9. Acceptance checks (all must pass before reporting done)

Run the producer, then run this script on the same machine (Python 3.8+, no
packages needed). It connects to the producer, reads 5 seconds and checks the contract:

```python
import json, socket, sys, time
HOST, PORT, SECONDS = "127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 5002, 5
IDS = {"BASE", "STAGE", "FLOOR_1", "FLOOR_3"}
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

Also verify by hand on the hardware:

1. **Sign:** push the structure gently toward +X. All four readings spike with the same sign.
2. **At rest:** with nothing moving, all four readings stay near 0 m/s² (within ±0.05).
3. **Sync tap:** strike the base once. The spike appears on `BASE` first, followed by
   `STAGE`, `FLOOR_1` and `FLOOR_3`, all with plausible `t_ms` values.
4. **Unplug one sensor** while streaming. It turns `null` / `valid:false`, a
   `sensor_lost` event is sent, the other three keep streaming, and `sequence` keeps counting.
5. **Disconnect the client** and reconnect it. Acquisition keeps running and the new
   connection receives a `status` record first.

## 10. Report back to Digital Twin and Analytics

When done, send Digital Twin and Analytics:

- the host and port the producer listens on
- the sample rate actually achieved
- sensor model, full scale and the configured bandwidth or filter
- the physical direction of +X, and a photo of the mounting if possible
- whether `time_request` (rule 3.8) is implemented
- the output of the acceptance script, plus a 30-second sample file (raw lines,
  including one sync tap and one sensor unplug)
- every deviation from this document, and why
