# Screenshots for the presentation

Taken from the running dashboard on 7 December 2026, mock simulation, sine input
10 mm at 0.7 Hz, default mock controller (gain 0.85, latency 40 ms). Every number in
them is **simulated**, not measured; the dashboard says so with the `MOCK SIMULATION`
and `SIMULATED` labels.

## 01_dashboard_mock_simulation.png

![Dashboard, mock simulation](01_dashboard_mock_simulation.png)

The main view (presentation mode, settings column hidden).

- **3D structure view:** a 3D model of the rig that can be turned through 360° and
  zoomed (drag, scroll or pinch). Fixed wooden table, the lower base on its rails
  and red carriages, the motorised upper stage, floor 1 (resting on the stage),
  floor 2 and roof: square white plates with a centre hole, on black corner columns.
  M3's ArUco markers (DICT_4X4_50: 0 and 1 fixed references, 10 base, 21-23 floors)
  are drawn with their real patterns, and the IMU positions as green boxes. Each
  layer moves with its camera + IMU fused X position and the columns lean as the
  floors move apart. Geometry and travel limits are illustrative until the rig is
  measured; when motion passes a drawn limit the title says "visual travel limited".
- **Displacement:** displacement of every layer over the last 20 s, mm, relative to
  the fixed support.
- **Acceleration:** acceleration of every IMU position, m/s².
- **Now:** the current position of every layer, the stage relative to the base, and
  the roof acceleration.
- **This window:** peak and RMS of the base input (10.00 mm peak, about 7.1 mm RMS,
  A and A/√2 for a sine) and of the roof, plus the share of the window that has
  data (coverage).

## 02_stabilizer_off_vs_on.png

![Stabilizer OFF vs ON](02_stabilizer_off_vs_on.png)

The same base motion computed twice in every frame: stabilizer OFF (stage fixed to
the base) and ON (stage counter-moves).

- Left and right: the two structures as 3D models sharing one camera (turning one
  turns both). With the stabilizer OFF the columns lean and the roof moves about
  13 mm; with it ON the structure stays almost upright.
- **−77.9 % roof vibration reduction:** roof RMS with the stabilizer ON compared
  with OFF.
- Table: RMS per layer, OFF and ON, over the last few seconds (NOW) and over the
  whole run (RUN). Transmissibility (roof ÷ base) drops from 1.37 to 0.30.
- Middle chart: roof OFF (red), roof ON (green) and the base input (dashed grey).
- **Reduction over time:** the reduction of every floor over a sliding window, with
  the dashed "ideal reduction" line the closed-form formula gives for a sine input.

The reduction is an ideal-case figure from a simple gain-and-delay model of the
stabilizer; a real system is expected to do noticeably worse.

## 03_camera_imu_fusion.png

![Camera + IMU fusion](03_camera_imu_fusion.png)

The roof's displacement three ways, with the mock's **realistic sensor errors**
switched on (a constant offset and noise on every IMU, noise on the camera).

- **Grey, camera (M3):** position measured directly, 30 times a second, no drift.
- **Dashed orange, IMU only (M2):** the roof's acceleration integrated twice. A
  0.02 m/s² offset makes it settle about 50 mm away from the true position; with no
  camera at all it would keep drifting (the comparison line uses a 0.1 Hz leak to
  stay on the chart).
- **Purple, fused:** the IMU integrated between camera frames, every camera frame
  correcting the position and the IMU offset. It lies on the camera line (0.068 mm
  RMS apart) and the learnt offset is +0.0198 m/s² against the 0.02 injected.
  This is the position the 3D view uses; with a marker lost it carries on for 1 s
  on the IMU alone.

