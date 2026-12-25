#!/bin/sh
# Install a Recce render agent on this machine, pair it with a Recce server, and start it as a
# service (RFC-0020). Linux (x86-64, ARM64; systemd user service) and macOS (Apple silicon; launchd).
#
# Everything comes from the Studio, nothing from outside (owner, 2026-12-24): a Studio serves this
# script with its own address and certificate pin filled in, beside its agent build (`make dist`):
# per platform a standalone Python, every wheel Recce needs and their hashes, and the Recce wheel.
# The node installs exactly that build, offline, checked file by file. The Render nodes page gives:
#
#   curl -fsSL [--insecure --pinnedpubkey sha256//...] https://<studio>/install/agent.sh \
#     | sh -s -- <server> <pairing code> [--pin sha256/...] [--name NAME] [--max-memory-gb N] ...
#
# A server that serves TLS is named https:// and its line ends with `--pin sha256/...`, the key the
# node holds it to. A Recce server serves this script too, with its own address and pin.
#
# Every option after the code goes to `recon agent pair`. The install goes to
# ~/.local/share/recce-agent, built beside it and swapped in only when complete; settings stay in
# ~/.config/recce. Run the line again to move the node to the Studio's current build.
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
json() { sed -n "s/.*\"$1\": *\"\([^\"]*\)\".*/\1/p" "$2"; }
env_value() { sed -n "s/^$1=//p" "$2"; }
checked() {  # fetch a file and refuse it unless its sha256 is the expected one
  case $1 in "" | */* | .*) fail "the Studio names a file this cannot take: $1" ;; esac
  fetch "$1" "$WORK/$1"
  [ "$(sha "$WORK/$1")" = "$2" ] || fail "$1 does not match the Studio's build"
}

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) PLATFORM=linux-x86_64 ;;
  Linux-aarch64 | Linux-arm64) PLATFORM=linux-aarch64 ;;
  Darwin-arm64) PLATFORM=macos-arm64 ;;
  *) fail "no Recce agent build for $(uname -s) $(uname -m)" ;;
esac

DIR="$HOME/.local/share/recce-agent"
STAGE="$DIR.new"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK" "$STAGE"' EXIT

case $STUDIO in
  http://*)
    [ -z "$PIN" ] || fail "a pin protects only https://: take the line from the Studio again"
    say "plain HTTP: the download is not protected" ;;
esac

say "1/4 the build for $PLATFORM from $STUDIO"
fetch manifest.json "$WORK/manifest.json"
fetch "platform-$PLATFORM.env" "$WORK/platform.env"
[ "$(sha "$WORK/platform.env")" = "$(json "platform-$PLATFORM.env" "$WORK/manifest.json")" ] \
  || fail "the platform list does not match the Studio's manifest"
BUILD=$(json build "$WORK/manifest.json")
WHEEL=$(json wheel "$WORK/manifest.json")
case $WHEEL in recon-*.whl) ;; *) fail "the Studio's manifest names no Recce wheel" ;; esac
checked "$WHEEL" "$(json wheel_sha256 "$WORK/manifest.json")"
PY=$(env_value PYTHON "$WORK/platform.env")
WHEELS=$(env_value WHEELS "$WORK/platform.env")
REQ=$(env_value REQUIREMENTS "$WORK/platform.env")
checked "$PY" "$(env_value PYTHON_SHA256 "$WORK/platform.env")"
checked "$WHEELS" "$(env_value WHEELS_SHA256 "$WORK/platform.env")"
checked "$REQ" "$(env_value REQUIREMENTS_SHA256 "$WORK/platform.env")"
echo "   build $BUILD, every file checked"
SKIPPED=$(env_value SKIPPED "$WORK/platform.env")
[ -z "$SKIPPED" ] || echo "   not built for this platform: $SKIPPED (the stages that need it are not offered)"

say "2/4 Recce $BUILD into $DIR"
rm -rf "$STAGE"
mkdir -p "$STAGE" "$WORK/wheels"
tar -xzf "$WORK/$PY" -C "$STAGE"
tar -xf "$WORK/$WHEELS" -C "$WORK/wheels"
cp "$WORK/$REQ" "$WORK/wheels/requirements.txt"
PYTHON="$STAGE/python/bin/python3"
(cd "$WORK/wheels" && "$PYTHON" -m pip install --quiet --disable-pip-version-check --no-index \
  --no-deps --require-hashes -r requirements.txt)
"$PYTHON" -m pip install --quiet --disable-pip-version-check --no-index --no-deps "$WORK/$WHEEL"
cp "$WORK/manifest.json" "$STAGE/python/recce-build.json"
# pip writes the staging path into launchers; Recce runs as `python -m recon.cli`, never through them.
rm -rf "$DIR.old"
[ ! -d "$DIR" ] || mv "$DIR" "$DIR.old"
mv "$STAGE" "$DIR"
rm -rf "$DIR.old"

say "3/4 pairing with $SERVER"
"$DIR/python/bin/python3" -m recon.cli agent pair "$SERVER" "$CODE" "$@"

say "4/4 the service"
"$DIR/python/bin/python3" -m recon.cli agent install --start
say "Done: this machine is a render node on build $BUILD. The Studio's Render nodes page shows it within a few seconds."
