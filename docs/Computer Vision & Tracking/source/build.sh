#!/bin/sh
# Rebuild the Module 3 PDFs from these HTML sources (headless Chrome). The work is done by build.py,
# which also runs on Windows: python build.py
# Usage: ./build.sh [NAME ...]   (writes the PDFs one folder up)
cd "$(dirname "$0")" && exec python3 build.py "$@"
