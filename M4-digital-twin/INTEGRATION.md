# Digital Twin and Analytics - integration notes

Working notes for the implementation that landed on 25 November 2026, last
reviewed on 4 December 2026. Assumptions are recorded here so another module team
can correct them instead of discovering them in a demo. What we expect from each
module is in `EXPECTATIONS.md`.

## 0. Two operating modes (decided 30 November 2026)

Digital Twin and Analytics runs in one of two modes. They must never be confused on screen, in a
recording, or in a report.

| | **Mock simulation** | **Live** |
|---|---|---|
| Base input | sine, two tones, frequency sweep, random shaking, or one of three real earthquake records (İzmit 1999, Kahramanmaraş 2023, İstanbul 2025) | whatever the producers measure |
| Stabilizer | simulated (gain 0.85 and 40 ms latency by default, adjustable) | the real Module 1 controller |
| Faults | switched on by hand; injected at the producer-record level, so Digital Twin and Analytics handles them exactly as it would a real one | real ones only |
| OFF/ON comparison | identical input, both states computed per frame and streamed live | two recorded trials; base input will differ, so transmissibility is the fair figure |
| Origin label | `MOCK SIMULATION`, standing amber banner | `LIVE`, no banner |
| Select with | default, or `--waveform …` | `--live --m3 HOST:PORT [--m1 …] [--m2 …]` |

A third mode, **Replay**, plays a recorded file back with its original origin
preserved. The dashboard offers the files in `test-data/` (M3's five camera test
runs, M2's IMU capture) and `examples/` as a list.

### What is ready for Live mode today

- Transport: newline-delimited JSON over TCP, with reconnect and backoff,
  half-line reassembly, a 1 MiB line cap, and a visible connection state per
  producer. This is M3's proposal; it is not yet a group decision.
- **M3 normalizer: ready.** It implements the record shape in M3's design
  document. Live M3 data flows end to end today (`tests/test_live.py`).
- **M2 normalizer: written, used in replay only.** `app/adapters/imu.py` reads the
  format of `EXPECTATIONS.md` section 3 (single records and `samples` batches,
  status and events) and maps BASE, STAGE, FLOOR_2 and FLOOR_3 to the acceleration
  channels. It plays M2's real capture today. It is deliberately not wired into live
  mode until M2 runs all four sensors with the agreed IDs.
- **M1 and M2 in live mode: connected and logged raw, not interpreted.** Every
  record is kept verbatim in the trial's `raw/` log and reported as "wire format not
  agreed". Nothing is guessed. The M1 normalizer waits for M1's format.
- Clock: no map is assumed for live producers, so every live stream is
  unsynchronized until one is approved, and stays out of cross-source analysis.
- Control mode reads `UNKNOWN` in Live until an agreed M1 status record exists.
- The dashboard hides the mock controls (waveform, faults, mock control, the
  identical-input OFF/ON view) in Live mode and shows a producer card instead.

### What Live mode still needs from the group

1. M1's wire format (field names, units, frames, status codes). M2 follows
   `EXPECTATIONS.md` section 3; its sensor IDs still have to be the agreed ones.
2. Transport per producer, with hosts and ports. The defaults in `config.py`
   (5001-5003 on localhost) are placeholders.
3. An approved clock mapping.
4. A sign convention for +X, checked on the hardware.

## 1. What is real and what is not

| Claim | Status |
|---|---|
| Local dashboard runs offline on one command | **verified** - stdlib only, tested on Python 3.13 |
| Normalized ingestion, clock mapping, bounded buffers, dedup | **verified** by tests |
| Measurement-driven 2D structure view and live charts | **verified** against simulated and replayed data |
| Trial recording, CSV/JSON/HTML export, reload round trip | **verified** by tests |
| peak and time-weighted RMS with gap-aware coverage | **verified** against ten closed-form inputs (constant, sine, square, triangle, sawtooth, two-tone, step, pulse) |
| Fault handling: marker loss, reference loss, IMU dropout, IMU saturation, duplicates, out-of-order frames, unmapped clock | **verified** by the independent suite, 60 checks |
| Camera + IMU fusion per layer (drift corrected, IMU offset learnt, short marker loss bridged) | **verified** in mock by S20 and `tests/test_fusion.py`; on the rig it needs M2 and M3 on one mapped trial clock |
| OFF/ON comparison arithmetic and comparability warnings | **verified** by tests |
| Any physical measurement, sensor accuracy, latency or response | **not claimed** - no producer is connected |
| M1/M2/M3 live adapters | M3 **built and tested**, and it reads all five of M3's real test outputs with no rejected record; M2 reader **built and tested** against M2's real capture, used in replay; M1 logged raw until its wire format is agreed |
| Measured rate, jitter, latency percentiles (V19) | **not measured** |

## 2. Assumptions this implementation makes

Each one is an assumption, not an agreement. They are all isolated in one file so
a correction is a small change.

| Assumption | Where | Correct it by |
|---|---|---|
| M3 record shape matches its PDF: `type/schema_version/source/trial_id/frame_id/t_ms/timing_basis/status/markers[]/events[]`, markers BASE/FLOOR_1/FLOOR_2/FLOOR_3 with `x_mm`, `confidence`, `valid`, `reason` | `app/adapters/cv.py` | confirmed by M3's real outputs (which add `video_frame` and `source_t_ms`, both accepted) |
| M3 X is relative to the fixed support and trial zero; reference frame label `fixed_support_trial_zero` | `app/adapters/cv.py` | confirming the zeroing procedure with M3 |
| `status=reference_lost` invalidates every CV displacement | `app/adapters/cv.py` | confirming M3's module-state semantics |
| M1 exposes a relative stage position (`base_relative`) plus control state and limit flags | `app/adapters/synthetic.py` | M1 publishing its actual telemetry fields |
| Floor 1 is rigidly fixed to the stage, so they are one layer ("stage / floor 1"); M3's FLOOR_1 marker is the stage's absolute position. `xs = xb + xr` from M1 is only derived when both are valid and on one approved clock map, and is labelled derived | `app/web/app.js`, `app/adapters/synthetic.py` | decided by the group (the model is built this way); M1's relative position stays welcome as a second view |
| Four X accelerometers (`m/s²`), BASE, STAGE (the stage / floor 1 layer), FLOOR_2 and FLOOR_3 (roof), on one board with one clock; mock simulation generates the same four | `app/adapters/imu.py`, `app/adapters/synthetic.py` | agreed with M2 (`EXPECTATIONS.md` section 3); M2's first capture still used `FLOOR_1` instead of `FLOOR_2` |
| Positive X means the same physical direction for every source | whole pipeline | a group-level sign convention, checked on hardware |
| Stale after 750 ms, max analysis gap 250 ms, minimum coverage 0.6 | `app/config.py` | pilot runs on the real rates; none of these is a measured value |

## 2b. Running the independent suite

```sh
python3 tools/run_verification.py            # writes verification/verification-report.{md,html}
python3 tools/run_verification.py --list
```

19 scenarios plus an OFF/ON pair, all deterministic, no hardware. The report
states the acceptance policy in force, every expected-vs-measured value, and
which verification-plan items remain out of reach until the producers exist.
`tests/test_scenarios.py` includes a self-test that a deliberately wrong
expectation fails, so a green suite is not green by construction.

## 3. Open decisions, unchanged from the planning package

These still need producer agreement before a live adapter can be written:

- Wire schema and metadata handshake per producer, with versioned examples and
  invalid-data rules.
- Transport per producer (TCP, serial, file), endpoint, reconnect and
  backpressure policy. M3 proposes newline-delimited UTF-8 JSON over TCP; its
  `trial_meta` wire fields are not specified yet.
- Clock mapping: who owns the clock, start/offset method, drift check and
  uncertainty. Until a mapping is approved, a stream stays unsynchronized and is
  excluded from cross-source analysis by design.
- Sensor placement, IDs, axes, reference frames and units.
- Measured input rates, jitter, and UI update/latency targets.
- Freshness, maximum analysis gap and minimum coverage thresholds.
- OFF/ON comparability tolerances, window selection and near-zero baseline
  policy. The implementation currently warns at a 25% base-input difference;
  this number is a placeholder for a group decision.
- Common trial identity, mode source and transitions.

## 4. Writing a live adapter

Implement `SourceAdapter` from `app/adapters/base.py` and yield `RawRecord`
objects. Nothing else changes: validation, clock mapping, buffering, recording,
metrics and the UI are all downstream of that interface.

```python
class MyLiveAdapter(SourceAdapter):
    source_id = "m2_live"
    origin = "live"
    label = "LIVE"

    def records(self):
        for wire_record in self.connection:            # your transport
            samples = [...]                            # build Sample objects
            yield RawRecord(source=self.source_id, raw=wire_record,
                            samples=samples, source_t_ms=wire_record["t_ms"])
```

Rules a live adapter must keep:

- Preserve the producer's own timestamp in `source_t_ms` and its declared
  `timing_basis`. Do not substitute arrival time.
- Ask the clock registry for the trial time. If the source has no approved map,
  leave `trial_t_ms`, `clock_map_id` null and `synchronized` false.
- Map an invalid reading to `value=None`, `valid=False`, `confidence` 0 or null,
  and a `reason`. Never substitute zero or a previous value.
- Report a malformed record through `RawRecord.rejected` rather than raising; one
  bad frame must not stop the stream.
- Keep the raw record so the recorder can log it verbatim.

## 5. Repository observations worth fixing (outside Digital Twin and Analytics)

Found while auditing; none of these were changed, since Digital Twin and Analytics owns only
`M4-digital-twin/`:

1. The root `README.md` declares `m1-control/`, `m2-imu/`, `m3-vision/`,
   `m4-dashboard/` and `simulation/`. The repository actually has
   `M1-hardware/`, `M2-sensing/`, `M3-computer-vision/`, `M4-digital-twin/`,
   plus `data/`, `shared/`, `tests/` and `reports/`. `simulation/` does not
   exist.
2. The root README says the full shared-contract field list lives in `shared/`.
   `shared/README.md` is a single newline, so the stated single source of truth
   does not exist yet.
3. `data/`, `shared/`, `tests/`, `reports/` and `docs/README.md` are 1-byte
   placeholders. `M1-hardware/` and `M2-sensing/` hold only a README (checked on
   4 December); `M3-computer-vision/` holds M3's tracker and results.
4. `Data_Interfaces.md` says no M2 software design has been uploaded. M2's PDF
   landed in commit `966b7c9` on 5 November, one commit after the stated
   baseline `a2a6a16`, and `docs/Strata_Input_Output.pdf` landed on 14 November.
   The M4 documents' baseline reference should be refreshed.
5. `tools/replay.py` rejects a decreasing timestamp, so it cannot feed the
   out-of-order case that verification item V06 requires. That case is covered
   by `tests/test_pipeline.py` instead.
6. Work goes onto a single `STRATA` branch, with no branch protection, CODEOWNERS
   or CI. The README's rule that `shared/` changes go through review is not
   enforced by anything. (M3 has started using pull requests.)
