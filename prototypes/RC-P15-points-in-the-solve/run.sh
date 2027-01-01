#!/bin/sh
# Every run of RC-P15, one process at a time, one part (about a minute) each; then the tables.
# From the repository: sh prototypes/RC-P15-points-in-the-solve/run.sh
set -eu
cd "$(dirname "$0")"
export GLOG_minloglevel=2
for scene in lens dome corridor orbit; do
  uv run --frozen python experiment.py methods "$scene" 0 10
done
for part in grid wrong; do
  for seed in 0 1 2 3 4 5 6 7; do
    for scene in lens dome corridor orbit; do
      uv run --frozen python experiment.py "$part" "$scene" "$seed" "$((seed + 1))"
    done
  done
done
uv run --frozen python report.py
