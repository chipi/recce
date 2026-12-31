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
# While this node runs a task, or holds a result the server has not taken, an update waits before it
# changes anything, for up to 6 hours; `--now` installs at once: a running task starts over, and a
# kept result is sent after the update. The node is told to take no more
# work meanwhile (`agent.drain` beside agent.toml, removed however this ends). An agent from before
# that goes on taking work: with a queue for it, the update gets in only between two tasks, or with
# `--now`.
#
# Every other option after the code goes to `recon agent pair`. The install goes to
# ~/.local/share/recce-agent, built beside it and swapped in only when complete; a failed pairing
# puts the old one back. Verified downloads are kept in ~/.cache/recce-agent-download for the next
# run. Settings stay in ~/.config/recce. Run the line again to move the node to the Studio's
# current build.
set -eu

STUDIO="__STUDIO__"
PIN="__PIN__"

if [ $# -lt 2 ]; then
  echo "usage: agent.sh <server> <pairing code> [--now] [--name NAME] [--max-memory-gb N] ..." >&2
  exit 2
fi
SERVER=$1
CODE=$2
shift 2
NOW=""
left=$#
while [ "$left" -gt 0 ]; do  # --now is the installer's own; the rest keep their order
  a=$1
  shift
  if [ "$a" = --now ]; then NOW=1; else set -- "$@" "$a"; fi
  left=$((left - 1))
done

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
checked() {  # fetch a file, unless one kept from before has the expected sha256, and refuse another
  case $1 in "" | */* | .*) fail "the Studio names a file this cannot take: $1" ;; esac
  case $2 in "" | *[!0-9a-f]*) fail "the Studio gives no sha256 for $1" ;; esac
  if [ -f "$KEPT/$2" ] && [ "$(sha "$KEPT/$2")" = "$2" ]; then
    cp "$KEPT/$2" "$WORK/$1"
    return
  fi
  fetch "$1" "$WORK/$1"
  [ "$(sha "$WORK/$1")" = "$2" ] || fail "$1 does not match the Studio's build"
  cp "$WORK/$1" "$KEPT/$2.part" && mv "$KEPT/$2.part" "$KEPT/$2"
}
reserve() {  # keep the pairing code valid while the build downloads; an older server has no such route
  SERVER_PIN=""
  previous=""
  for a in "$@"; do
    [ "$previous" != "--pin" ] || SERVER_PIN=$a
    previous=$a
  done
  [ -z "$SERVER_PIN" ] || SERVER_PIN="sha256//${SERVER_PIN#sha256/}"
  status=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
    ${SERVER_PIN:+--insecure --pinnedpubkey "$SERVER_PIN"} \
    -d "{\"code\": \"$CODE\"}" "${SERVER%/}/server/v1/pair/reserve") || status=""
  # A node that is paired already is being updated: its code may well be spent.
  [ ! -f "${RECCE_AGENT_CONFIG:-$HOME/.config/recce/agent.toml}" ] || return 0
  case $status in
    403 | 429) fail "the server refuses this pairing code: get a new one from the Render nodes page" ;;
  esac
}

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) PLATFORM=linux-x86_64 ;;
  Linux-aarch64 | Linux-arm64) PLATFORM=linux-aarch64 ;;
  Darwin-arm64) PLATFORM=macos-arm64 ;;
  *) fail "no Recce agent build for $(uname -s) $(uname -m)" ;;
esac

DIR="$HOME/.local/share/recce-agent"
STAGE="$DIR.new"
KEPT="$HOME/.cache/recce-agent-download"
mkdir -p "$KEPT"
WORK=$(mktemp -d)
DRAIN="$(dirname "${RECCE_AGENT_CONFIG:-$HOME/.config/recce/agent.toml}")/agent.drain"
trap 'rm -rf "$WORK" "$STAGE"; rm -f "$DRAIN"' EXIT
# A signal ends the script through the trap above, which a plain sh runs only on exit.
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

case $STUDIO in
  http://*)
    [ -z "$PIN" ] || fail "a pin protects only https://: take the line from the Studio again"
    say "plain HTTP: the download is not protected" ;;
esac

case $CODE in *[!0-9A-Za-z_-]*) fail "that is not a pairing code" ;; esac
reserve "$@"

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
# What this build carries and on what terms, with the GPL text where a part asks for it.
"$PYTHON" -I -B -m recon.licences "$STAGE/licenses" > /dev/null 2>&1 ||
  echo "   the list of licences could not be written"
# The restart below would cut off a task, and a new pairing would refuse its result.
if [ -z "$NOW" ] && [ -d "$DIR" ]; then
  limit=${RECCE_INSTALL_WAIT_S:-21600}
  waited=0
  mkdir -p "$(dirname "$DRAIN")"
  : > "$DRAIN"
  # The agent says itself that it is asking for work; one from before that needs a moment to make
  # its task's folder.
  sleep 2
  while :; do
    state=0
    "$PYTHON" -m recon.cli agent busy || state=$?
    case $state in
      0) break ;;
      3) ;;
      *) fail "cannot tell whether a task is running here: nothing was changed (--now installs anyway)" ;;
    esac
    [ "$waited" -lt "$limit" ] || fail "a task is still running or its result is not sent yet: nothing was changed. Run the line again later, or with --now"
    [ "$waited" != 0 ] || echo "   a task is running here or its result is not sent yet: waiting (--now installs at once, and a running task starts over)"
    sleep 10
    waited=$((waited + 10))
  done
fi
# pip writes the staging path into launchers; Recce runs as `python -m recon.cli`, never through them.
rm -rf "$DIR.old"
[ ! -d "$DIR" ] || mv "$DIR" "$DIR.old"
mv "$STAGE" "$DIR"

say "3/4 pairing with $SERVER"
paired=0
"$DIR/python/bin/python3" -m recon.cli agent pair "$SERVER" "$CODE" "$@" || paired=$?
if [ "$paired" != 0 ]; then
  rm -rf "$DIR"
  [ ! -d "$DIR.old" ] || mv "$DIR.old" "$DIR"
  fail "pairing failed: nothing on this machine was changed"
fi
rm -rf "$DIR.old"

say "4/4 the service"
"$DIR/python/bin/python3" -m recon.cli agent install --start
say "Done: this machine is a render node on build $BUILD. The Studio's Render nodes page shows it within a few seconds."
