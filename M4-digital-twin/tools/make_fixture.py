#!/usr/bin/env python3
"""Write a longer synthetic fixture in M4's internal sample schema.

The short 0-500 ms fixtures in examples/ exercise record shape and missing-data
behavior but are too short for coverage and RMS checks. This generates a longer
deterministic sequence instead of committing a large file to the repository.

    python3 tools/make_fixture.py --seconds 30 --out /tmp/long_sine.jsonl
    python3 tools/make_fixture.py --seconds 30 --control off --out /tmp/off.jsonl

Every record is invented. Nothing here is a measurement.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.adapters import SyntheticAdapter          # noqa: E402
from app.clockmap import ClockMap, ClockRegistry   # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=30.0)
    parser.add_argument("--amplitude", type=float, default=10.0, help="base amplitude in mm")
    parser.add_argument("--frequency", type=float, default=0.7, help="shake frequency in Hz")
    parser.add_argument("--control", choices=("on", "off"), default="on")
    parser.add_argument("--loss-start", type=float, default=None,
                        help="start of a simulated FLOOR_3 marker loss, in seconds")
    parser.add_argument("--loss-seconds", type=float, default=0.6)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.seconds <= 0:
        parser.error("--seconds must be positive")

    loss_window = None
    if args.loss_start is not None:
        loss_window = (args.loss_start * 1000.0,
                       (args.loss_start + args.loss_seconds) * 1000.0)

    clocks = ClockRegistry([
        ClockMap(map_id="synthetic_identity", sources=("cv_sim", "imu_sim", "m1_sim"),
                 scale=1.0, offset_ms=0.0,
                 method="generator-controlled common synthetic time", uncertainty_ms=0.0)
    ])
    adapter = SyntheticAdapter(
        clocks, trial_id=f"fixture_{args.control}", base_amplitude_mm=args.amplitude,
        frequency_hz=args.frequency, control_on=args.control == "on",
        duration_ms=args.seconds * 1000.0, loss_window_ms=loss_window, paced=False,
    )

    count = 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as handle:
        for record in adapter.records():
            for sample in record.samples:
                handle.write(json.dumps(sample.to_record(), ensure_ascii=False,
                                        allow_nan=False) + "\n")
                count += 1
    print(f"wrote {count} synthetic samples to {args.out}")
    print("origin=synthetic; this file is software test data, not a measurement")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
