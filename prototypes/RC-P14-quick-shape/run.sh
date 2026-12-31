#!/usr/bin/env bash
# One set, start to finish: solve, make the quick shapes, score them.
#   run.sh <set folder> <reference reconstruction id> <out folder> <docker context>
# Needs PYTHONPATH on the engine's src; PYTHON names its interpreter. 12 threads at most.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
set_dir=$1
reference=$1/recce/reconstructions/$2
out=$3
context=$4
python=${PYTHON:-python3}
mkdir -p "$out/tmp"
export RECCE_DATA_DIR="$out/data" TMPDIR="$out/tmp" PYTHONDONTWRITEBYTECODE=1
export RECCE_THREADS=12 OMP_NUM_THREADS=12 RECCE_MAX_MEMORY_GB=32
"$python" "$here/solve.py" "$set_dir" "$reference" "$out"
"$python" "$here/quick.py" "$out/sfm/sfm.tar" "$out/work" --docker-context "$context"
"$python" "$here/score.py" "$reference" "$out/work" "$out/sfm/cameras.json" "$out/results"
