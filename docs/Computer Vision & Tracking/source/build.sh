#!/bin/zsh
# Rebuild the Module 3 PDFs from these HTML sources with headless Google Chrome.
# Usage: ./build.sh            (writes the PDFs one folder up)
set -e
cd "${0:A:h}"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
for f in Strata_Module3_Documentation Module3_Progress_Report_Rev2; do
  "$CHROME" --headless --disable-gpu --no-pdf-header-footer --allow-file-access-from-files \
    --print-to-pdf="../$f.pdf" "file://$PWD/$f.html" 2>/dev/null
  echo "wrote ../$f.pdf"
done
