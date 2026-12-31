#!/bin/sh
# Install a Recce server on a machine of its own and start it as a service. Linux (x86-64, ARM64;
# systemd user service) and macOS (Apple silicon; launchd). No root.
#
# Everything comes from a Studio or a Recce server that has a server build (`make dist`), nothing
# from outside: per platform a standalone Python, the wheels a server needs and their hashes, and
# the Recce wheel, installed offline and checked file by file. The source serves this script with
# its own address and certificate pin filled in:
#
#   curl -fsSL [--insecure --pinnedpubkey sha256//...] https://<source>/install/server.sh \
#     | sh -s -- [--host ADDRESS] [--port 8711] [--dir DATA] [--from URL] [--pin P] [--no-start]
#
# Without --host the server listens on 127.0.0.1 only; the script then lists this machine's
# addresses. The program goes to ~/.local/share/recce/server-app, built beside it and swapped in
# only when complete; the data folder (default ~/.local/share/recce/server-data) is apart and an
# update never touches its contents beyond what the new server does at its start. Run the line
# again to move to the source's current build: the data folder, certificate and pairings stay.
set -eu

STUDIO="__STUDIO__"
PIN="__PIN__"

usage() {
  echo "usage: server.sh [--host A] [--port N] [--dir D] [--from URL] [--pin P] [--no-start]" >&2
  exit 2
}
say() { printf '\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }

HOST="" PORT="" DATA="" START="--start" FROM="" GIVEN_PIN=""
while [ $# -gt 0 ]; do
  case $1 in
    --no-start) START=""; shift; continue ;;
    --host | --port | --dir | --from | --pin) [ $# -ge 2 ] || usage ;;
    *) usage ;;
  esac
  case $1 in
    --host) HOST=$2 ;;
    --port) PORT=$2 ;;
    --dir) DATA=$2 ;;
    --from) FROM=${2%/} ;;
    --pin) GIVEN_PIN=$2 ;;
  esac
  shift 2
done
# Whatever order they were given in: another source drops the filled-in pin, --pin sets one.
[ -z "$FROM" ] || { STUDIO=$FROM; PIN=""; }
[ -z "$GIVEN_PIN" ] || PIN=$GIVEN_PIN
case $STUDIO in http://* | https://*) ;; *) fail "name the source: --from https://<studio or server>" ;; esac
case $STUDIO in http://*) [ -z "$PIN" ] || fail "a pin protects only https://: drop --pin, or name an https source" ;; esac
# curl's form of a pin, from either form. The base64 is 44 long and may itself begin with a slash,
# so the length, not the second slash, says which form this is.
case $PIN in
  sha256/*)
    DIGEST=${PIN#sha256/}
    [ ${#DIGEST} -ne 44 ] || PIN="sha256//$DIGEST" ;;
esac
# The server's own options, kept for `check` and `install`; empty ones keep what was installed.
set --
[ -z "$HOST" ] || set -- "$@" --host "$HOST"
[ -z "$PORT" ] || set -- "$@" --port "$PORT"
[ -z "$DATA" ] || set -- "$@" --dir "$DATA"

fetch() {
  if [ -n "$PIN" ]; then
    # The source's certificate is its own, not a public CA's: trust is its key, pinned.
    curl -fsSL --insecure --pinnedpubkey "$PIN" "$STUDIO/install/server/$1" -o "$2"
  else
    curl -fsSL "$STUDIO/install/server/$1" -o "$2"
  fi
}
sha() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}
json() { sed -n "s/.*\"$1\": *\"\([^\"]*\)\".*/\1/p" "$2"; }
env_value() { sed -n "s/^$1=//p" "$2"; }
checked() {  # fetch a file and refuse it unless its sha256 is the expected one
  case $1 in "" | */* | .*) fail "the source names a file this cannot take: $1" ;; esac
  fetch "$1" "$WORK/$1"
  [ "$(sha "$WORK/$1")" = "$2" ] || fail "$1 does not match the source's build"
}

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) PLATFORM=linux-x86_64 ;;
  Linux-aarch64 | Linux-arm64) PLATFORM=linux-aarch64 ;;
  Darwin-arm64) PLATFORM=macos-arm64 ;;
  *) fail "no Recce server build for $(uname -s) $(uname -m)" ;;
esac

DIR="$HOME/.local/share/recce/server-app"
STAGE="$DIR.new"
mkdir -p "$HOME/.local/share/recce"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK" "$STAGE"' EXIT

case $STUDIO in http://*) say "plain HTTP: the download is not protected" ;; esac
say "1/3 the server build for $PLATFORM from $STUDIO"
fetch manifest.json "$WORK/manifest.json"
fetch "platform-$PLATFORM.env" "$WORK/platform.env"
[ "$(sha "$WORK/platform.env")" = "$(json "platform-$PLATFORM.env" "$WORK/manifest.json")" ] \
  || fail "the platform list does not match the source's manifest"
BUILD=$(json build "$WORK/manifest.json")
WHEEL=$(json wheel "$WORK/manifest.json")
case $WHEEL in recon-*.whl) ;; *) fail "the source's manifest names no Recce wheel" ;; esac
checked "$WHEEL" "$(json wheel_sha256 "$WORK/manifest.json")"
PY=$(env_value PYTHON "$WORK/platform.env")
WHEELS=$(env_value WHEELS "$WORK/platform.env")
REQ=$(env_value REQUIREMENTS "$WORK/platform.env")
checked "$PY" "$(env_value PYTHON_SHA256 "$WORK/platform.env")"
checked "$WHEELS" "$(env_value WHEELS_SHA256 "$WORK/platform.env")"
checked "$REQ" "$(env_value REQUIREMENTS_SHA256 "$WORK/platform.env")"
echo "   build $BUILD, every file checked"

say "2/3 Recce $BUILD into $DIR"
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
printf '#!/bin/sh\nexec "%s/python/bin/python3" -m recon.cli server "$@"\n' "$DIR" \
  > "$STAGE/recon-server"
chmod 755 "$STAGE/recon-server"
# Before the old program is replaced: a build too old for the database, a data folder or service
# this must not touch, or a port in use stops here.
"$PYTHON" -m recon.cli server check "$@" || fail "nothing was changed"
rm -rf "$DIR.old"
[ ! -d "$DIR" ] || mv "$DIR" "$DIR.old"
mv "$STAGE" "$DIR"
rm -rf "$DIR.old"

say "3/3 the service"
set -- "$@" --node-source "$STUDIO"
[ -z "$PIN" ] || set -- "$@" --node-source-pin "$PIN"
[ -z "$START" ] || set -- "$@" "$START"
"$DIR/python/bin/python3" -m recon.cli server install "$@"
say "Done: Recce server build $BUILD in $DIR; its commands: $DIR/recon-server"
