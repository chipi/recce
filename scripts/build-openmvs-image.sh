#!/bin/sh
# Builds the OpenMVS image a render node runs its dense mesh from (infra/openmvs/Dockerfile).
#
#   scripts/build-openmvs-image.sh [--tag NAME] [--label KEY=VALUE]... [--jobs N] [-- DOCKER ARGS]
#
# --label adds labels to the image: a machine whose clean-up skips labelled images needs its own
# (a clean-up that removed this image left a node unable to make dense meshes, 2026-12-28).
# DOCKER_CONTEXT, if set, chooses the Docker engine as usual.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
tag=recce/openmvs:develop
jobs=24
labels=""
while [ $# -gt 0 ]; do
  case $1 in
    --tag) tag=$2; shift 2 ;;
    --label) labels="$labels --label $2"; shift 2 ;;
    --jobs) jobs=$2; shift 2 ;;
    --) shift; break ;;
    *) echo "usage: build-openmvs-image.sh [--tag NAME] [--label KEY=VALUE]... [--jobs N] [-- DOCKER ARGS]" >&2; exit 2 ;;
  esac
done
# shellcheck disable=SC2086  # the labels are separate words on purpose
docker build -t "$tag" --build-arg JOBS="$jobs" $labels "$@" "$here/infra/openmvs"
echo "built $tag: $(docker image inspect "$tag" --format '{{.Id}}')"
