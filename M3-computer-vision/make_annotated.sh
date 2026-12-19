#!/bin/sh
# Kept for old habits on macOS/Linux; the work is done by batch.py (also runs on Windows).
#
#   ./make_annotated.sh                      every *_Module3.MOV in videos/ (else in ~/Downloads)
#   ./make_annotated.sh ~/Downloads/X.MOV    only the videos you name
#   REF_MM=299 ZERO_AT=1 ./make_annotated.sh
#
# Same as: .venv/bin/python batch.py --ref-mm 299 --zero-at 1 [videos...]

cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "No .venv here. Set it up first (see README.md)."
  exit 1
fi
exec .venv/bin/python batch.py --ref-mm "${REF_MM:-299}" --zero-at "${ZERO_AT:-1}" "$@"
