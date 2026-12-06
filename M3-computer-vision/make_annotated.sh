#!/bin/zsh
# Make annotated videos (plus CSV/JSONL and plot.png) from phone videos.
#
#   ./make_annotated.sh                      every *_Module3.MOV in videos/ (else in ~/Downloads)
#   ./make_annotated.sh ~/Downloads/X.MOV    only the videos you name
#
# Settings below can be changed with environment variables, e.g.
#   REF_MM=299 ZERO_AT=1 ./make_annotated.sh
# Each run goes to trials/<video name>_<date-time>/ so nothing is overwritten.

cd "$(dirname "$0")" || exit 1
PY=.venv/bin/python
REF_MM=${REF_MM:-299}
ZERO_AT=${ZERO_AT:-1}

if [[ ! -x $PY ]]; then
  echo "No .venv here. Set it up first (see README.md)."
  exit 1
fi

if (( $# )); then
  videos=("$@")
else
  videos=(videos/*_Module3.MOV(N))
  (( ${#videos} )) || videos=(~/Downloads/*_Module3.MOV(N))
fi
if (( ${#videos} == 0 )); then
  echo "No videos found. Give a path: ./make_annotated.sh ~/Downloads/IMG_1234.MOV"
  exit 1
fi

stamp=$(date +%Y%m%d_%H%M%S)
done_dirs=()
for v in $videos; do
  if [[ ! -f $v ]]; then
    echo "Skipped (not found): $v"
    continue
  fi
  id="${${v:t}:r}_$stamp"
  echo
  echo "=== $v  ->  trials/$id"
  if $PY track.py "$v" --ref-mm $REF_MM --zero-at $ZERO_AT --save-video --no-window --trial-id "$id"; then
    $PY plot.py "trials/$id" | head -1
    done_dirs+=("trials/$id")
  else
    echo "FAILED: $v (see the message above)"
  fi
done

echo
echo "Finished. Annotated videos:"
for d in $done_dirs; do echo "  $d/annotated.mp4"; done
(( ${#done_dirs} )) && open "${done_dirs[1]}"
