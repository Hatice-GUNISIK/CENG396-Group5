# Example Module 3 records

Five-second runs in the current record format (with acceleration), for Module 4 and anyone reading
Module 3's output. What each file shows, and the record fields, are in `../INTEGRATION_M4.md`.

- `*_file.jsonl`: cut unchanged from the saved runs in `../results/` (measured on macOS).
- `Kat_Kaybi_live.jsonl`: the same frames as `Kat_Kaybi_file.jsonl`, measured with `--simulate-live`
  (live records carry `capture_unix_ms`).
- `mock_2Hz.jsonl`: `mock_records.py` records with a known 2 Hz sine.

Replay one in Module 4: `python -m app --replay ../M3-computer-vision/examples/Kat_Kaybi_file.jsonl`
(from `M4-digital-twin/`). Remake them: `python make_examples.py` (from `M3-computer-vision/`).
