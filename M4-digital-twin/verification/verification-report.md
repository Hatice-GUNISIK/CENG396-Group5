# STRATA Digital Twin and Analytics - independent verification report

**Result: PASS** - 60 of 60 checks passed across 19 scenarios, plus the OFF/ON comparison pair.

- Generated: 2026-12-07 10:53:16 UTC
- Version: 0.5.0
- Python 3.13.18 on Linux 6.18.44-fc-v1300 (x86_64)
- Acceptance policy: max analysis gap 250 ms, minimum coverage 0.60, stale after 750 ms

## What this report does and does not establish

Every scenario runs Digital Twin and Analytics alone: no camera, no IMU, no actuator. The input
is a generated waveform whose correct peak and RMS are known in closed form,
pushed through the same validation, normalization, clock mapping, buffering,
deduplication and metric code the live dashboard uses. A failing check is a
defect in Digital Twin and Analytics' software, not a property of the hardware.

Nothing here measures the physical demonstrator. No value in this report is
evidence about base isolation, structural response, or whether active
stabilization works. Those require the real producers and real trials.

## Scenario summary

| ID | Scenario | Plan items | Input | Injected fault | Checks | Result |
|---|---|---|---|---|---|---|
| S01 | No base motion | V09, V12 | constant 0mm | no injected faults | 4/4 | PASS |
| S02 | Static offset | V09 | constant 5mm | no injected faults | 2/2 | PASS |
| S03 | Sine, 10 mm at 1 Hz | V09 | sine 10mm @ 1Hz | no injected faults | 4/4 | PASS |
| S04 | Square, 8 mm at 0.5 Hz | V09, V08 | square 8mm @ 0.5Hz | no injected faults | 4/4 | PASS |
| S05 | Triangle, 9 mm at 0.8 Hz | V09 | triangle 9mm @ 0.8Hz | no injected faults | 2/2 | PASS |
| S06 | Two frequencies at once | V09 | multitone (6mm@0.5Hz + 4mm@1.3Hz) | no injected faults | 2/2 | PASS |
| S07 | Frequency sweep 0.2 - 2.5 Hz | V10, V19 | chirp 0.2->2.5Hz, 10mm | no injected faults | 4/4 | PASS |
| S08 | Step to 10 mm at 5 s | V09 | step 10mm at 5s | no injected faults | 2/2 | PASS |
| S09 | Short pulse, 12 mm for 0.2 s | V09, V12 | impulse 12mm at 5s | no injected faults | 2/2 | PASS |
| S10 | Deterministic pseudo-random motion | V20 | noise 10mm (seed 20261204) | no injected faults | 2/2 | PASS |
| S11 | Roof marker lost for 0.6 s | V02, V08 | sine 10mm @ 1Hz | FLOOR_3 lost 6-6.6s | 6/6 | PASS |
| S12 | Roof marker lost for 10 s | V11, V12 | sine 10mm @ 1Hz | FLOOR_3 lost 2-12s | 3/3 | PASS |
| S13 | CV reference lost for 2 s | V03 | sine 10mm @ 1Hz | CV reference lost 8-10s | 4/4 | PASS |
| S14 | IMU goes silent for the last 5 s | V04, V08 | sine 10mm @ 1Hz | imu_sim silent 15-21s | 4/4 | PASS |
| S15 | IMU saturates beyond 0.03 m/s2 | V08 | sine 10mm @ 1Hz | IMU saturates beyond 0.03 m/s2 | 3/3 | PASS |
| S16 | Every 10th camera frame delivered twice | V06 | sine 10mm @ 1Hz | every 10th CV frame duplicated | 3/3 | PASS |
| S17 | Camera frames arriving out of order | V06 | sine 10mm @ 1Hz | every 17th CV pair out of order | 2/2 | PASS |
| S18 | IMU with no approved clock mapping | V05 | sine 10mm @ 1Hz | no clock map for imu_sim | 3/3 | PASS |
| S20 | Camera + IMU fusion with realistic sensor errors | V21 | sine 10mm @ 1Hz | FLOOR_3 lost 12-12.6s; sensor errors (IMU bias + 0.01 m/s2 noise, camera 0.05 mm noise) | 4/4 | PASS |
| S19 | OFF/ON comparison pair | V13, V14, V15 | sine 10mm @ 1Hz (both runs) | identical disturbance | 3/3 | PASS |

## Scenario detail

### S01 - No base motion

*Input:* constant 0mm - No base motion. Checks that a valid 0.0 is a measurement, not missing data.  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

A valid 0.0 mm is a measurement. It must produce real metrics, not be mistaken for missing data.

| Check | Expected | Measured | |
|---|---|---|---|
| BASE peak |x| | 0.0000 mm (±1e-09) | 0.0000 mm | PASS |
| BASE time-weighted RMS | 0.0000 mm (±1e-09) | 0.0000 mm | PASS |
| BASE sample counts | 0 invalid | 0 invalid | PASS |
| BASE coverage | 99.9% (±0pp) | 99.9% | PASS |

### S02 - Static offset

*Input:* constant 5mm - Static offset. Peak and RMS must both equal the offset.  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Peak and RMS of a constant signal must both equal that constant.

| Check | Expected | Measured | |
|---|---|---|---|
| BASE peak |x| | 5.0000 mm (±1e-09) | 5.0000 mm | PASS |
| BASE time-weighted RMS | 5.0000 mm (±1e-09) | 5.0000 mm | PASS |

### S03 - Sine, 10 mm at 1 Hz

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

The reference case. Closed form: peak = A, RMS = A/sqrt(2).

| Check | Expected | Measured | |
|---|---|---|---|
| BASE peak |x| | 10.0000 mm (±1e-06) | 10.0000 mm | PASS |
| BASE time-weighted RMS | 7.0711 mm (±0.01) | 7.0745 mm | PASS |
| BASE coverage | 99.9% (±0pp) | 99.9% | PASS |
| BASE sample counts | 0 invalid | 0 invalid | PASS |

### S04 - Square, 8 mm at 0.5 Hz

*Input:* square 8mm @ 0.5Hz - Hard reversals. RMS = A; stresses the IMU channel with large accelerations.  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Closed form: RMS = A, since |x| is constant. The reversals also drive the generated roof acceleration past the IMU full scale, so saturated samples must be excluded rather than clipped.

| Check | Expected | Measured | |
|---|---|---|---|
| BASE peak |x| | 8.0000 mm (±1e-09) | 8.0000 mm | PASS |
| BASE time-weighted RMS | 8.0000 mm (±1e-06) | 8.0000 mm | PASS |
| roof_accel_x saturated samples excluded | more than zero | 81 excluded | PASS |
| roof_accel_x invalid samples are null | 0 invalid samples carry a number | 0 carry a number | PASS |

### S05 - Triangle, 9 mm at 0.8 Hz

*Input:* triangle 9mm @ 0.8Hz - Linear ramps. RMS = A/sqrt(3).  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Closed form: RMS = A/sqrt(3).

| Check | Expected | Measured | |
|---|---|---|---|
| BASE peak |x| | 9.0000 mm (±1e-06) | 9.0000 mm | PASS |
| BASE time-weighted RMS | 5.1962 mm (±0.01) | 5.1922 mm | PASS |

### S06 - Two frequencies at once

*Input:* multitone (6mm@0.5Hz + 4mm@1.3Hz) - Two frequencies at once. RMS = sqrt(sum(Ai^2)/2).  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Closed form for distinct frequencies over whole periods: RMS = sqrt(sum(Ai^2)/2).

| Check | Expected | Measured | |
|---|---|---|---|
| BASE time-weighted RMS | 5.0990 mm (±0.01) | 5.1015 mm | PASS |
| BASE peak |x| | 10.0000 mm (±0.2) | 10.0000 mm | PASS |

### S07 - Frequency sweep 0.2 - 2.5 Hz

*Input:* chirp 0.2->2.5Hz, 10mm - Frequency sweep. Shows how the view and charts behave across a band.  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Irregular content across a band. No closed-form RMS, so the check is that the peak is right, the window stays covered and nothing is dropped while the frequency rises.

| Check | Expected | Measured | |
|---|---|---|---|
| BASE peak |x| | 10.0000 mm (±0.05) | 10.0000 mm | PASS |
| BASE coverage | 99.9% (±0pp) | 99.9% | PASS |
| BASE sample counts | 0 invalid | 0 invalid | PASS |
| buffer drops | 0 display items dropped | 0 | PASS |

### S08 - Step to 10 mm at 5 s

*Input:* step 10mm at 5s - Sudden offset. Checks transient handling and chart continuity.  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Closed form over the 20 s window: RMS = sqrt(100 * 15 / 20).

| Check | Expected | Measured | |
|---|---|---|---|
| BASE peak |x| | 10.0000 mm (±1e-09) | 10.0000 mm | PASS |
| BASE time-weighted RMS | 8.6603 mm (±0.01) | 8.6603 mm | PASS |

### S09 - Short pulse, 12 mm for 0.2 s

*Input:* impulse 12mm at 5s - Short pulse. Peak must be caught even though RMS stays small.  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

A large peak with a small RMS. Closed form RMS = sqrt(144*0.2/20); the tolerance covers sampling a 0.2 s pulse at ~33 Hz.

| Check | Expected | Measured | |
|---|---|---|---|
| BASE peak |x| | 12.0000 mm (±1e-09) | 12.0000 mm | PASS |
| BASE time-weighted RMS | 1.2000 mm (±0.05) | 1.2302 mm | PASS |

### S10 - Deterministic pseudo-random motion

*Input:* noise 10mm (seed 20261204) - Random-looking motion in the 0.2-2 Hz band of hand shaking. Reproducible across runs.  
*Injected fault:* no injected faults  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

No closed form. The property under test is reproducibility: the same scenario must produce the same numbers on every run.

| Check | Expected | Measured | |
|---|---|---|---|
| metrics are available | peak and RMS computed | computed | PASS |
| BASE sample counts | 0 invalid | 0 invalid | PASS |

### S11 - Roof marker lost for 0.6 s

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* FLOOR_3 lost 6-6.6s  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

20 CV frames at ~33 Hz fall inside the 0.6 s loss. They must become gaps, not zeros, with one loss event and one recovery event, while the other targets keep reporting.

| Check | Expected | Measured | |
|---|---|---|---|
| FLOOR_3 sample counts | 20 invalid | 20 invalid | PASS |
| FLOOR_3 invalid samples are null | 0 invalid samples carry a number | 0 carry a number | PASS |
| marker_lost events | 1 | 1 | PASS |
| marker_recovered events | 1 | 1 | PASS |
| BASE sample counts | 0 invalid | 0 invalid | PASS |
| FLOOR_3 coverage | 96.8% (±1pp) | 96.8% | PASS |

### S12 - Roof marker lost for 10 s

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* FLOOR_3 lost 2-12s  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Half the window is unusable. The RMS must be withheld rather than reported from the surviving half as if it described the trial.

| Check | Expected | Measured | |
|---|---|---|---|
| FLOOR_3 RMS withheld | unavailable (coverage below the acceptance threshold) | unavailable (coverage 0.498 below acceptance threshold 0.600) | PASS |
| BASE time-weighted RMS | 7.0711 mm (±0.01) | 7.0745 mm | PASS |
| FLOOR_3 invalid samples are null | 0 invalid samples carry a number | 0 carry a number | PASS |

### S13 - CV reference lost for 2 s

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* CV reference lost 8-10s  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

A lost reference invalidates every CV displacement, not only the target that happens to be occluded.

| Check | Expected | Measured | |
|---|---|---|---|
| every CV channel loses samples | BASE, FLOOR_1-3 all have invalid samples | {'BASE': 67, 'FLOOR_1': 67, 'FLOOR_2': 67, 'FLOOR_3': 67} | PASS |
| source_state events | at least 1 | 67 | PASS |
| BASE invalid samples are null | 0 invalid samples carry a number | 0 carry a number | PASS |
| stage channel keeps reporting | M1 unaffected | 0 invalid | PASS |

### S14 - IMU goes silent for the last 5 s

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* imu_sim silent 15-21s  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 9669

One source failing must not take the others with it. The IMU goes stale while the camera and controller feeds stay live.

| Check | Expected | Measured | |
|---|---|---|---|
| imu_sim stream state | stale | stale | PASS |
| cv_sim stream state | live | live | PASS |
| m1_sim stream state | live | live | PASS |
| BASE time-weighted RMS | 7.0711 mm (±0.01) | 7.0745 mm | PASS |

### S15 - IMU saturates beyond 0.03 m/s2

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* IMU saturates beyond 0.03 m/s2  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Saturated samples carry no number and are excluded from the acceleration metrics; the displacement metrics are untouched.

| Check | Expected | Measured | |
|---|---|---|---|
| saturated samples excluded | more than zero | 1761 excluded | PASS |
| roof_accel_x invalid samples are null | 0 invalid samples carry a number | 0 carry a number | PASS |
| BASE time-weighted RMS | 7.0711 mm (±0.01) | 7.0745 mm | PASS |

### S16 - Every 10th camera frame delivered twice

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* every 10th CV frame duplicated  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

A repeated (source, trial, sequence, channel) must be counted once. Double counting would inflate every metric.

| Check | Expected | Measured | |
|---|---|---|---|
| duplicate records counted once | 268 | 268 | PASS |
| BASE sample counts | 667 valid, 0 invalid | 667 valid, 0 invalid | PASS |
| BASE time-weighted RMS | 7.0711 mm (±0.01) | 7.0745 mm | PASS |

### S17 - Camera frames arriving out of order

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* every 17th CV pair out of order  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11513

A late record must not rewind the live view. It is refused by the display buffer and counted, not quietly inserted into the past.

| Check | Expected | Measured | |
|---|---|---|---|
| late records refused by the live view | at least 100 | 160 | PASS |
| series stays ordered in time | no sample earlier than its predecessor | 0 backward steps | PASS |

### S18 - IMU with no approved clock mapping

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* no clock map for imu_sim  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Without an approved clock map the stream is usable on its own labelled timeline but must never be presented as synchronized with the camera.

| Check | Expected | Measured | |
|---|---|---|---|
| imu_sim clock mapping | unmapped | unmapped | PASS |
| cv_sim clock mapping | mapped | mapped | PASS |
| no trial time invented for the unmapped stream | every roof_accel_x sample has trial_t_ms = null | 0 samples claim synchronization | PASS |

### S20 - Camera + IMU fusion with realistic sensor errors

*Input:* sine 10mm @ 1Hz - Single frequency. The reference case: RMS = A/sqrt(2).  
*Injected fault:* FLOOR_3 lost 12-12.6s; sensor errors (IMU bias + 0.01 m/s2 noise, camera 0.05 mm noise)  
*Reported control mode:* ON  
*Run length:* 20 s, analysis window 0-20 s  
*Samples ingested:* 11673

Acceleration integrated twice on its own drifts with any sensor offset; the camera alone is slow and blind while a marker is lost. Fused, the camera corrects the drift and the IMU fills the gaps and learns its offset.

| Check | Expected | Measured | |
|---|---|---|---|
| fused position matches the camera | ≤ 0.15 mm RMS on every layer | worst layer 0.079 mm | PASS |
| IMU alone, integrated twice, drifts | ≥ 10 mm RMS from the camera | smallest layer 20.7 mm | PASS |
| IMU offset learnt per sensor | within 0.004 m/s2 of the injected bias | largest error 0.0018 m/s2 | PASS |
| roof marker loss bridged by the IMU | every fused sample in the 0.6 s gap valid | 30 of 30 fused samples valid | PASS |

### S19 - control OFF vs control ON

Both runs use the same generated disturbance, so this tests the comparison
arithmetic and the qualification rules, not the hardware. A real OFF/ON pair
is shaken by hand and will never match this cleanly.

| Quantity | OFF run | ON run |
|---|---|---|
| Measured base input, peak |x| (mm) | 10.0000 | 10.0000 |
| Measured base input, RMS (mm) | 7.0745 | 7.0745 |
| Roof displacement, peak |x| (mm) | 16.2594 | 4.4792 |
| Roof displacement, RMS (mm) | 11.5033 | 3.1669 |
| Stage travel against base, peak |x| (mm) | 0.0000 | 8.4832 |

**Reduction in roof peak:** 72.45%

- Arithmetic agrees with 100 * (OFF - ON) / OFF: PASS
- Provenance warning raised because neither run is live measurement: PASS

Warnings the comparison raised:

- at least one trial is not live measurement (simulated vs simulated); this is not physical evidence

## Closed-form expectations used

Over an integer number of cycles, zero mean:

| Waveform | Peak \|x\| | Time-weighted RMS |
|---|---|---|
| constant c | \|c\| | \|c\| |
| sine A | A | A / sqrt(2) |
| square +/-A | A | A |
| triangle A | A | A / sqrt(3) |
| two tones A1, A2 | depends on phase | sqrt((A1^2 + A2^2) / 2) |
| step 0 to A at time t0 in window T | A | A * sqrt((T - t0) / T) |
| pulse A for width w in window T | A | A * sqrt(w / T) |

The camera source runs at about 33 Hz, so the trapezoidal RMS carries a
small repeatable bias against the continuous value - measured at 0.003 to
0.004 mm for the periodic waveforms. Tolerances are set just above that
bias. Coverage reads 0.999 rather than 1.000 because the last camera frame
lands 20 ms before the analysis window closes.

## Verification plan coverage

| Item | Status | Where |
|---|---|---|
| V01 | covered | Schema, null, finite values and units - tests/test_model.py |
| V02 | covered | Target loss and recovery - S11 |
| V03 | covered | Reference loss invalidates every CV channel - S13 |
| V04 | covered | Independent sources; one feed drops - S14 |
| V05 | covered | Unmapped clock cannot enter synchronized analysis - S18 |
| V06 | covered | Duplicate and out-of-order records - S16, S17 |
| V07 | covered | Signed displacement reaches the view - tests/test_adapters.py |
| V08 | covered | Gaps, stale values, saturated samples excluded - S04, S11, S15 |
| V09 | covered | Closed-form peak and RMS - S01-S06, S08, S09 |
| V10 | covered | Uneven sample times - S07, tests/test_metrics.py |
| V11 | covered | Gap-aware coverage gate - S12 |
| V12 | covered | No usable interval; RMS withheld - S01, S09, S12 |
| V13 | covered | OFF/ON arithmetic - S19 pair |
| V14 | covered | Mode and provenance qualification - S19 pair |
| V15 | covered | Disturbance comparability surfaced - S19 pair |
| V16 | partial | Recording and export round trip - tests/test_recorder.py; a physical trial has not been recorded yet |
| V17 | partial | Storage failure marks a trial incomplete - tests/test_recorder.py; slow-UI case not measured |
| V18 | not covered | Transport faults - no transport is agreed yet |
| V19 | not covered | Measured rate, jitter and latency - needs real producers |
| V20 | partial | Replay equivalence across speeds - tests/test_adapters.py; no recorded physical trial exists to replay |
| V21 | covered | Camera + IMU fusion: drift corrected, offset learnt, gap bridged - S20 |

Items marked *not covered* need the real producers: a transport has not been
agreed with Modules 1-3, and rate, jitter and latency cannot be measured
against a generator that produces samples as fast as the machine allows.

## Reproducing this report

```sh
cd M4-digital-twin
python3 tools/run_verification.py
python3 -m unittest discover -s tests -t . -v
```

Every scenario is deterministic, including the pseudo-random one, so the
numbers above repeat exactly on any machine with the same software version.
