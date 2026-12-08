#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
[[ $# -ge 2 ]] || die "Usage: bash scripts/benchmark.sh DATA_DIR --split held-out --output REPORT.json [options]"
export PYTHONPATH="$ROOT/backend" OPENBLAS_NUM_THREADS=1 NUMBA_NUM_THREADS=1
"${CHORDLAB_PYTHON:-python3.11}" evaluation/benchmark.py "$@"
