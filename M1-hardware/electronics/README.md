# Strata — Module 1: Physical Stabilization & Control

ESP32 firmware for the **Strata** CENG 396 group project at Gebze Technical University. Strata is a one-axis active base-isolation demonstrator.

A motor shakes the base, as an earthquake would. A second motor moves the stage on top of the base in the opposite direction, so the small building on the stage stays nearly still relative to the world.

```
x_b : base position relative to the table   (base encoder)
x_r : stage position relative to the base   (stage motor encoder)
x_s = x_b + x_r  → stage position in the world
Goal (ON mode): x_r = −x_b  →  x_s ≈ 0
```

## Hardware
| Part | Role |
|---|---|
| ESP32-S3 (control board) | Reads both encoders, runs the 1 kHz control loop, drives the stage motor, streams data over USB |
| ESP32 DevKit 30-pin (shaker board) | Drives the shaker motor; pot = speed, button = start/stop |
| JGB37-520 12 V 530 RPM + encoder | Stage motor (GT2 belt, 40 mm/rev) |
| JGB37-520 12 V 319 RPM | Shaker motor (crank mechanism) |
| YT06 600 PPR encoder | Base position (60 counts/mm) |
| 2× BTS7960 | Motor drivers |
| E-stop (NC), fuse, rocker switch | Hardware safety. The e-stop cuts motor power only. |
| Voltage divider (4× 4.7 kΩ) | Lets the boards detect the e-stop through 12 V sensing |

Wiring diagrams are in `docs/images/`. Full notes (in Turkish) are in `docs/ELEKTRONIK_NOTLARI.md`.

## Firmware
| Folder | Board | Description |
|---|---|---|
| `firmware/Strata_M1_Kontrol_S3_Ivme` | ESP32-S3 | **Control board (in use).** Everything in `Kontrol_S3` plus the `ivme` mode: 2× MPU6050 (I2C SDA 10, SCL 14; upper floor 0x68, base 0x69), the stage reacts to the upper floor's acceleration |
| `firmware/Strata_M1_Kontrol_S3` | ESP32-S3 | Previous control code without accelerometers. PID + base-velocity feedforward + anti-windup, safety checks, serial commands, 100 Hz JSON output |
| `firmware/Strata_M1_Sallayici` | ESP32 (30-pin) | **Shaker board (in use).** |
| `firmware/Strata_M1_Kontrol` | ESP32 (38-pin) | Same control code with classic ESP32 pins (old board) |
| `firmware/Strata_M1_Sallayici_S3` | ESP32-S3 | Shaker code with S3 pins (alternative) |

**Arduino IDE settings**
- Upload Speed **115200**
- ESP32-S3 board: "ESP32S3 Dev Module", **USB CDC On Boot: Enabled**
- Library: **ESP32Encoder** (madhephaestus)
- Serial Monitor: 115200, line ending **New Line**

### Control board serial commands
| Command | Action |
|---|---|
| `on` | Isolation on (stage moves opposite to the base) |
| `lock` | Stage locked to the base ("system off" demo) |
| `off` | Motor released |
| `jog 10` | Move the stage to +10 mm |
| `sin 10 0.5` | Stage oscillates ±10 mm at 0.5 Hz |
| `tek 20 0.5` | Stage oscillates between 0 and +20 mm |
| `zero` | Zero both encoders |
| `reset` | Clear FAULT |
| `kp / ki / kd / kff / dead / max <value>` | Tuning |
| `mdir / mencdir / bencdir` | Reverse a direction |
| `out json / plot / off` | Output format |
| `kaydet` | Save settings to flash |
| `durum` | Print status |
| `ivme` | Acceleration mode: stage reacts to the upper floor's acceleration (MPU6050) |
| `ikal` | Accelerometer calibration (stage and base centred, shaker OFF; stage moves for 4 s) |
| `kv / kc / ifc <value>` | Acceleration-mode tuning |
| `ieksen / iyon` | Change accelerometer axis / sign |
| `tara` | I2C scan (should find 0x68 and 0x69) |

JSON output (100 Hz):
`{"t_ms":..,"src":"m1","x_b_mm":..,"x_s_mm":..,"u":..,"mode":"ON","limit":false,"a_s_ms2":..,"a_b_ms2":..,"fault":null}`

LEDs were removed from the perfboard (the board is inside a closed box); use `durum` instead.

## Current status (23 Dec 2026)
Electronics are on two perfboards inside a 3D-printed box (`hardware/`). Power wiring, fuse, rocker and e-stop are tested: the e-stop stops both motors.

Working: stage motor + encoder (`jog`, `sin`, `lock`), shaker (button + pot), 12 V sensing on both boards.

**Not working yet — read before testing:**
- **Base encoder is NOT connected.** It is powered from 12 V and its outputs reach ~12 V, which would damage the S3. A voltage divider (3× 4.7k in series + 4.7k to GND per signal) is being added: `docs/images/K1_Encoder_Bolucu.png`. Until then do **not** plug the white/green wires into A13/A12, and do **not** use `on` mode (the stage runs to the end stop).
- **Accelerometers:** the I2C scan currently finds no devices (SCL line problem, under investigation), so `ivme` mode cannot be used yet.
- When 12 V is on, the shaker ESP must also be powered (USB). Otherwise its D35 pin pulls the 12 V sense line down and the control board reads ~2.5 V and stays in ESTOP.

What other modules can test now: shaker running (pot = speed) with the stage in `lock` (building moves with the base) or `sin 10 0.5` (stage moves on its own).

Start-up order: rocker ON → both USBs → `reset` → `durum` (mode OFF, 12V ≈ 12). Shut-down: rocker OFF, then USBs.

## To do
- Base encoder voltage divider (`docs/images/K1_Encoder_Bolucu.png`), then test `on` mode
- Fix the accelerometer I2C (SCL) problem, mount the sensors flat on the plates, then `zero`, `ikal`, `kaydet`, `ivme`
- Raise the travel limit: `REF_LIMIT` 35 → 40, `SOFT_LIMIT` 38 → 42 (mechanical stops at ±43.5 mm)
- Limit switches (pins are already in the code) and their holders
