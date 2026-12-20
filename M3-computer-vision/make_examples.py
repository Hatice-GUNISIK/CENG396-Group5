"""Strata Module 3: make the short example runs in examples/ (records for Module 4).

  python make_examples.py            all of them; the live one plays a video in real time (~25 s)
  python make_examples.py --no-live  only the file and mock examples (a few seconds)

File examples: 5 s cut from each saved run in results/ (measured on macOS), records unchanged.
Live example: the same 5 s of LIVE_VIDEO measured with --simulate-live on this computer, so its
records carry capture_unix_ms and timing_basis "host_clock_fitted".
Mock example: mock_records.py's known sine with a target and a reference lost for a while.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import core
import mock_records
import sources
import track

HERE = Path(__file__).resolve().parent
OUT = HERE / "examples"
# video -> (first video frame, number of records): 5 s at 30 fps where something happens.
# The saved runs start at video frame 60 (zero from 1 s, 30 frames).
WINDOWS = {
    "Durgun_Module3": (60, 150),            # everything still: the noise floor
    "Bilinen_Hareket_Module3": (400, 150),  # pushes to ruler marks, with the run's largest acceleration
    "Hizli_Hareket_Module3": (510, 150),    # fast motion: blurred frames leave gaps
    "Kat_Kaybi_Module3": (205, 150),        # a floor marker, then both references, lost and back
    "Referans_Kaybi_Module3": (140, 150),   # a reference covered: every target null
}
LIVE_VIDEO = "Kat_Kaybi_Module3"
LIVE = "Kat_Kaybi_live.jsonl"
MOCK = "mock_2Hz.jsonl"
REF_MM, ZERO_AT = 299.0, 1.0           # as results/ was made


def file_example(video):
    return video.replace("_Module3", "") + "_file.jsonl"


FILES = [file_example(v) for v in WINDOWS] + [LIVE, MOCK]


def cut(path, first_video_frame, count):
    """The record lines of video frames first .. first + count - 1, unchanged."""
    end = first_video_frame + count
    return [s for s in Path(path).read_text(encoding="utf-8").splitlines()
            if first_video_frame <= json.loads(s)["video_frame"] < end]


def mock_lines():
    cfg = core.load_config(HERE / "config.json")
    records = core.make_mock_records(cfg, "mock_example", 5.0, 30.0, mock_records.DEFAULT_AMP_MM, 2.0,
                                     [("FLOOR_3", 1.0, 2.0), ("REF_RIGHT", 3.5, 4.0)])
    return [json.dumps(r, allow_nan=False) for r in records]


def live_lines():
    """LIVE_VIDEO through --simulate-live, cut to its window."""
    sources.FRAME_QUEUE = 100000      # a busy computer then lags instead of dropping frames
    trial = LIVE_VIDEO + "_live"
    with tempfile.TemporaryDirectory() as d:
        code = track.main(["--simulate-live", str(HERE / "videos" / f"{LIVE_VIDEO}.MOV"), "--ref-mm", str(REF_MM),
                           "--zero-at", str(ZERO_AT), "--no-window", "--no-raw", "--out", d, "--trial-id", trial])
        if code != 0:
            raise core.SetupError("The live run failed (see above).")
        folder = Path(d) / trial
        summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        if summary["source"]["frames_dropped"]:
            raise core.SetupError("Frames were dropped; run again on a quieter computer.")
        return cut(folder / "measurements.jsonl", *WINDOWS[LIVE_VIDEO])


def write(name, lines):
    path = OUT / name
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.writelines(s + "\n" for s in lines)
    print(f"{len(lines)} records -> {path}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--no-live", action="store_true", help="keep the live example as it is")
    args = p.parse_args(argv)
    OUT.mkdir(exist_ok=True)
    try:
        for video, window in WINDOWS.items():
            write(file_example(video), cut(HERE / "results" / video / "measurements.jsonl", *window))
        write(MOCK, mock_lines())
        if not args.no_live:
            write(LIVE, live_lines())
    except core.SetupError as e:
        print("STOPPED:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
