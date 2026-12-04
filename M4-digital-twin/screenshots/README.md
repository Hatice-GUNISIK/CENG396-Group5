# Screenshots for the presentation

Taken from the running dashboard on 4 December 2026, mock simulation, sine input
10 mm at 0.7 Hz, default mock controller (gain 0.85, latency 40 ms). Every number in
them is **simulated**, not measured; the screens say so with the `MOCK SIMULATION`
and `SIMULATED` labels.

## 01_dashboard_mock_simulation.png

![Dashboard, mock simulation](01_dashboard_mock_simulation.png)

The main view (presentation mode, settings column hidden).

- **Measured front view:** table, base, the stage / floor 1 layer (floor 1 on the
  wider stage, one rigid layer), floor 2 and roof. Positions are magnified
  (6 px per mm, written in the title); the dashed line is the fixed zero.
- **Displacement:** base displacement over the last 20 s, mm. Here only the base is
  ticked; the other layers can be switched on from the legend.
- **Acceleration:** base acceleration, m/s².
- **Now:** the current position of every layer, the stage relative to the base, and
  the roof acceleration.
- **This window:** peak and RMS of the base input (10.00 mm peak, 7.07 mm RMS,
  exactly A and A/√2 for a sine) and of the roof, plus the share of the window
  that has data (coverage).

## 02_stabilizer_off_vs_on.png

![Stabilizer OFF vs ON](02_stabilizer_off_vs_on.png)

The same base motion computed twice in every frame: stabilizer OFF (stage fixed to
the base) and ON (stage counter-moves).

- Left and right: the two structures side by side; the roof moves 13.6 mm with the
  stabilizer OFF and 2.0 mm with it ON at that instant.
- **−77.9 % roof vibration reduction:** roof RMS with the stabilizer ON compared
  with OFF.
- Table: RMS per layer, OFF and ON, over the last few seconds (NOW) and over the
  whole run (RUN). Transmissibility (roof ÷ base) drops from 1.36 to 0.30.
- Bottom chart: roof OFF (red), roof ON (green) and the base input (dashed grey).

The reduction is an ideal-case figure from a simple gain-and-delay model of the
stabilizer; a real system is expected to do noticeably worse.

Below this picture the section continues with the "reduction over time" chart (one
line per floor, plus the dashed "ideal reduction" line from the closed-form
formula). The layer shown in the bottom OFF/ON chart (roof here) can be changed in
the "OFF vs ON details" card of the settings column.
