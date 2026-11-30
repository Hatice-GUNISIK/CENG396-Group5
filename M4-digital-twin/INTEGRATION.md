# Digital Twin and Analytics - integration notes

Working notes for the implementation that landed on 25 November 2026. Assumptions
are recorded here so another module team can correct them instead of discovering
them in a demo.

## 0. Two operating modes (decided 30 November 2026)

Digital Twin and Analytics runs in one of two modes. They must never be confused on screen, in a
recording, or in a report.

| | **Mock simulation** | **Live** |
|---|---|---|
| Base input | generated test waveform (11 to choose from) | whatever the producers measure |
| Stabilizer | simulated (gain 0.85 and 40 ms latency by default, adjustable) | the real Module 1 controller |
| Faults | switched on by hand; injected at the producer-record level, so Digital Twin and Analytics handles them exactly as it would a real one | real ones only |
| OFF/ON comparison | identical input, both states computed per frame and streamed live | two recorded trials; base input will differ, so transmissibility is the fair figure |
| Origin label | `MOCK SIMULATION`, standing amber banner | `LIVE`, no banner |
| Select with | default, or `--waveform …` | `--live --m3 HOST:PORT [--m1 …] [--m2 …]` |

A third mode, **Replay**, plays a recorded file back with its original origin
preserved.

### What is ready for Live mode today

- Transport: newline-delimited JSON over TCP, with reconnect and backoff,
  half-line reassembly, a 1 MiB line cap, and a visible connection state per
  producer. This is M3's proposal; it is not yet a group decision.
- **M3 normalizer: ready.** It implements the record shape in M3's design
  document. Live M3 data flows end to end today (`tests/test_live.py`).
- **M1 and M2: connected and logged raw, not interpreted.** Every record is kept
  verbatim in the trial's `raw/` log and reported as "wire format not agreed".
  Nothing is guessed. Writing these two normalizers is the next integration step.
- Clock: no map is assumed for live producers, so every live stream is
  unsynchronized until one is approved, and stays out of cross-source analysis.
- Control mode reads `UNKNOWN` in Live until an agreed M1 status record exists.
- The dashboard hides the mock controls (waveform, faults, mock control, the
  identical-input OFF/ON view) in Live mode and shows a producer card instead.

### What Live mode still needs from the group

1. M1 and M2 wire formats (field names, units, frames, status codes).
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
| Fault handling: marker loss, reference loss, IMU dropout, IMU saturation, duplicates, out-of-order frames, unmapped clock | **verified** by the independent suite, 56 checks |
| OFF/ON comparison arithmetic and comparability warnings | **verified** by tests |
| Any physical measurement, sensor accuracy, latency or response | **not claimed** - no producer is connected |
| M1/M2/M3 live adapters | M3 **built and tested**; M1/M2 logged raw until wire formats are agreed |
| Measured rate, jitter, latency percentiles (V19) | **not measured** |

## 2. Assumptions this implementation makes

Each one is an assumption, not an agreement. They are all isolated in one file so
a correction is a small change.

| Assumption | Where | Correct it by |
|---|---|---|
| M3 record shape matches its PDF: `type/schema_version/source/trial_id/frame_id/t_ms/timing_basis/status/markers[]/events[]`, markers BASE/FLOOR_1/FLOOR_2/FLOOR_3 with `x_mm`, `confidence`, `valid`, `reason` | `app/adapters/cv.py` | confirming the final field names with M3 |
| M3 X is relative to the fixed support and trial zero; reference frame label `fixed_support_trial_zero` | `app/adapters/cv.py` | confirming the zeroing procedure with M3 |
| `status=reference_lost` invalidates every CV displacement | `app/adapters/cv.py` | confirming M3's module-state semantics |
| M1 exposes a relative stage position (`base_relative`) plus control state and limit flags | `app/adapters/synthetic.py` | M1 publishing its actual telemetry fields |
| `xs = xb + xr` is only derived when both are valid and on one approved clock map; it is labelled derived in the view | `app/web/app.js` | agreeing whether M1 or M3 owns the stage absolute position |
| Mock simulation puts one X accelerometer (`m/s²`) on every layer - base, stage, floors 1-3 - on one board with one clock; live mode uses whatever M2 reports | `app/adapters/synthetic.py` | M2 confirming which IMUs are physically installed and where (proposal: base, stage, floor 1, roof; see `contracts/M2_IMU_DIRECTIVE.md`) |
| Positive X means the same physical direction for every source | whole pipeline | a group-level sign convention, checked on hardware |
| Stale after 750 ms, max analysis gap 250 ms, minimum coverage 0.6 | `app/config.py` | pilot runs on the real rates; none of these is a measured value |

## 2b. Running the independent suite

```sh
python3 tools/run_verification.py            # writes verification/verification-report.{md,html}
python3 tools/run_verification.py --list
```

18 scenarios plus an OFF/ON pair, all deterministic, no hardware. The report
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
   placeholders; `M3-computer-vision/` holds only `.gitkeep`.
4. `Data_Interfaces.md` says no M2 software design has been uploaded. M2's PDF
   landed in commit `966b7c9` on 5 November, one commit after the stated
   baseline `a2a6a16`, and `docs/Strata_Input_Output.pdf` landed on 14 November.
   The M4 documents' baseline reference should be refreshed.
5. `tools/replay.py` rejects a decreasing timestamp, so it cannot feed the
   out-of-order case that verification item V06 requires. That case is covered
   by `tests/test_pipeline.py` instead.
6. Almost every commit is a GitHub web-UI "Add files via upload" on a single
   `STRATA` branch, with no branch protection, CODEOWNERS or CI. The README's
   rule that `shared/` changes go through review is not enforced by anything.
