#!/bin/sh
# Install a Recce render agent on this machine, pair it with a Recce server, and start it as a
# service (RFC-0020). Linux (systemd user service) and macOS (launchd agent).
#
# A Studio serves this script with its own address and certificate pin filled in, beside the build
# it runs (`make dist`): the Recce wheel, the requirements pinned to uv.lock with their hashes, and
# a manifest with the sha256 of both. The node installs exactly that build, never the repository's
# latest. The Render nodes page gives the line:
#
#   curl -fsSL [--pinnedpubkey sha256//...] https://<studio>/install/agent.sh \
#     | sh -s -- <server> <pairing code> [--name NAME] [--max-memory-gb N] [--threads N] ...
#
# Every option after the code goes to `recon agent pair`. What it does: installs uv if it is
# missing, checks and installs the Studio's build into ~/.local/share/recce-agent, pairs, and
# installs and (re)starts the service. Run it again to move the node to the Studio's current build.
set -eu

STUDIO="__STUDIO__"
PIN="__PIN__"

if [ $# -lt 2 ]; then
  echo "usage: agent.sh <server> <pairing code> [--name NAME] [--max-memory-gb N] ..." >&2
  exit 2
fi
SERVER=$1
CODE=$2
shift 2

say() { printf '\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }
fetch() {
  if [ -n "$PIN" ]; then
    # The Studio's certificate is its own, not a public CA's: trust is its key, pinned.
    curl -fsSL --insecure --pinnedpubkey "$PIN" "$STUDIO/install/agent/$1" -o "$2"
  else
    curl -fsSL "$STUDIO/install/agent/$1" -o "$2"
  fi
}
sha() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}
field() { sed -n "s/.*\"$1\": *\"\([^\"]*\)\".*/\1/p" "$2"; }

DIR="$HOME/.local/share/recce-agent"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

say "1/5 the build from $STUDIO"
fetch manifest.json "$WORK/manifest.json"
BUILD=$(field build "$WORK/manifest.json")
WHEEL=$(field wheel "$WORK/manifest.json")
case $WHEEL in recon-*.whl) ;; *) fail "the Studio's manifest names no Recce wheel" ;; esac
fetch "$WHEEL" "$WORK/$WHEEL"
fetch requirements.txt "$WORK/requirements.txt"
[ "$(sha "$WORK/$WHEEL")" = "$(field wheel_sha256 "$WORK/manifest.json")" ] \
  || fail "the wheel does not match the Studio's manifest"
[ "$(sha "$WORK/requirements.txt")" = "$(field requirements_sha256 "$WORK/manifest.json")" ] \
  || fail "the requirements do not match the Studio's manifest"
echo "   build $BUILD, checked"

say "2/5 uv"
PATH="$HOME/.local/bin:$PATH"
export PATH
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

say "3/5 Recce $BUILD into $DIR"
uv venv --quiet --allow-existing --python 3.12 "$DIR"
if ! uv pip install --quiet --python "$DIR" --require-hashes -r "$WORK/requirements.txt"; then
  # A package with no build for this machine (pycolmap on ARM Linux): install the others one by
  # one and say what is missing; the agent offers only the stages it can run.
  say "   some packages have no build here; installing the others one by one"
  "$DIR/bin/python" - "$WORK/requirements.txt" "$WORK" <<'PY'
import pathlib, sys
text = pathlib.Path(sys.argv[1]).read_text().replace("\\\n", " ")
entries = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
for i, entry in enumerate(entries):
    pathlib.Path(sys.argv[2], f"req-{i:03d}.txt").write_text(entry + "\n")
PY
  for req in "$WORK"/req-*.txt; do
    uv pip install --quiet --python "$DIR" --require-hashes --no-deps -r "$req" 2>/dev/null \
      || echo "   skipped $(cut -d' ' -f1 "$req") (no build for this machine)"
  done
fi
uv pip install --quiet --python "$DIR" --no-deps --reinstall "$WORK/$WHEEL"
cp "$WORK/manifest.json" "$DIR/recce-build.json"

say "4/5 pairing with $SERVER"
# shellcheck disable=SC2068
"$DIR/bin/recon" agent pair "$SERVER" "$CODE" $@

say "5/5 the service"
"$DIR/bin/recon" agent install --start
say "Done: this machine is a render node on build $BUILD. The Studio's Render nodes page shows it within a few seconds."
