"""Make records/example_mock: one OFF and one ON run of the mock simulation.

It exists so "Load record" has something to show before Modules 2 and 3 are
connected. Both runs are labelled mock everywhere; they are not measurements.

    python3 tools/make_example_record.py            # 12 s per run
    python3 tools/make_example_record.py --seconds 20
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import AppConfig  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402

RECORD_ID = "example_mock"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seconds", type=float, default=12.0)
    parser.add_argument("--root", default=None, help="records folder (default: records/)")
    args = parser.parse_args()

    config = AppConfig(start_paused=False)
    if args.root:
        config.records_root = args.root
    pipeline = Pipeline(config)
    target = pipeline.records.root / RECORD_ID
    if target.exists():
        shutil.rmtree(target)
    pipeline.records.create(name=RECORD_ID, origin="simulated",
                            note="Mock simulation, not a measurement. Same input in both runs.")
    pipeline.active_record = RECORD_ID

    for run, control_on in (("off", False), ("on", True)):
        if pipeline._thread is None:
            pipeline.config.simulated_control_on = control_on
            pipeline.start(paused=False)
        else:
            pipeline.restart(simulated_control_on=control_on)
        pipeline.start_run(run, allow_mock=True)
        time.sleep(args.seconds)
        summary = pipeline.stop_run()
        # The raw source copies are not needed to replay the run.
        shutil.rmtree(target / run / "raw", ignore_errors=True)
        print(f"{run.upper()}: {summary['sample_count']} samples, "
              f"{(summary['duration_ms'] or 0) / 1000:.1f} s")
    pipeline.stop()
    pipeline.active_record = None

    result = pipeline.records.compare(RECORD_ID)
    for floor in result["floors"]:
        print(f"{floor['channel']}: {floor['change_pct']:+.1f} %")
    print(f"written to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
