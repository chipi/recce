#!/bin/sh
# Install a Recce render agent on this machine, pair it with a Recce server, and start it as a
# service (RFC-0020). Linux (systemd user service) and macOS (launchd agent).
#
#   curl -fsSL https://raw.githubusercontent.com/chipi/recce/main/scripts/install-agent.sh \
#     | sh -s -- <server> <pairing code> [--name NAME] [--max-memory-gb N] [--threads N] [--ref REF]
#
# The Studio's Render nodes page gives the line with the server and a fresh code filled in. Every
# option after the code except --ref goes to `recon agent pair` (see `recon agent pair --help`).
# What it does: installs uv if it is missing, makes ~/.local/share/recce-agent with Recce from
# GitHub (main, or --ref), pairs, and installs and starts the service. Run it again to update.
set -eu

if [ $# -lt 2 ]; then
  echo "usage: install-agent.sh <server> <pairing code> [--name NAME] [--max-memory-gb N] ..." >&2
  exit 2
fi
SERVER=$1
CODE=$2
shift 2
REF=main
PASS=""
while [ $# -gt 0 ]; do
  case $1 in
    --ref) REF=$2; shift 2 ;;
    *) PASS="$PASS $1"; shift ;;
  esac
done

say() { printf '\033[1m%s\033[0m\n' "$*"; }
DIR="$HOME/.local/share/recce-agent"
SRC="recon @ git+https://github.com/chipi/recce@$REF"

say "1/4 uv"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
PATH="$HOME/.local/bin:$PATH"
export PATH

say "2/4 Recce ($REF) into $DIR"
uv venv --quiet --allow-existing --python 3.12 "$DIR"
if ! uv pip install --quiet --python "$DIR" --upgrade "$SRC"; then
  # A platform without a wheel for one package (pycolmap on ARM Linux): install the rest and say
  # what is missing; the agent offers only the stages it can run.
  say "   some packages have no build here; installing the rest one by one"
  uv pip install --quiet --python "$DIR" --upgrade --no-deps "$SRC"
  for dep in $("$DIR/bin/python" -c "import importlib.metadata as m; print(' '.join(r.split(';')[0].replace(' ', '') for r in m.requires('recon') or [] if 'extra ==' not in r))"); do
    uv pip install --quiet --python "$DIR" "$dep" 2>/dev/null || echo "   skipped $dep (no build for this machine)"
  done
fi

say "3/4 pairing with $SERVER"
# shellcheck disable=SC2086
"$DIR/bin/recon" agent pair "$SERVER" "$CODE" $PASS

say "4/4 the service"
"$DIR/bin/recon" agent install --start
say "Done: this machine is a render node. The Studio's Render nodes page shows it within a few seconds."
