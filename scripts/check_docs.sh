#!/usr/bin/env bash
# Docs checklist. Exits non-zero if any check fails.
set -u
cd "$(dirname "$0")/.."

fail=0
pass() { echo "PASS  $1"; }
skip() { echo "SKIP  $1"; }
bad()  { echo "FAIL  $1"; sed 's/^/        /' <<<"$2"; fail=1; }

# No mapfile: macOS ships bash 3.2.
MD=()
while IFS= read -r f; do MD+=("$f"); done < <(find docs -name '*.md' -not -path 'docs/.*' | sort; [ -f README.md ] && echo README.md)

# (1) relative markdown links resolve
out=""
for f in "${MD[@]}"; do
  dir=$(dirname "$f")
  while IFS= read -r link; do
    target=${link%%#*}
    target=${target%%\?*}
    [ -z "$target" ] && continue
    case "$target" in http*|mailto:*|/*) continue ;; esac
    [ -e "$dir/$target" ] || out+="$f -> $link"$'\n'
  done < <(sed '/^```/,/^```/d' "$f" | grep -oE '\]\([^)[:space:]]+\)' | sed -E 's/^\]\((.*)\)$/\1/')
done
[ -z "$out" ] && pass "relative links resolve" || bad "broken relative links" "${out%$'\n'}"

# (2) voice spot-checks
out=$(grep -nIiE 'the user shall|in order to|it is worth noting|at this point in time' "${MD[@]}" 2>/dev/null)
[ -z "$out" ] && pass "voice phrases" || bad "banned voice phrases" "$out"

# (3) per-artifact checks
need() { # dir glob phrase...
  local dir=$1 glob=$2; shift 2
  local o="" f p
  for f in $dir/$glob; do
    [ -e "$f" ] || continue
    for p in "$@"; do grep -q "$p" "$f" || o+="$f: missing '$p'"$'\n'; done
  done
  echo -n "$o"
}
if [ -d docs/prd ]; then
  o=$(need docs/prd 'PRD-*.md' 'Why this is a PRD')
  [ -z "$o" ] && pass "PRD gating sentence" || bad "PRD gating sentence" "$o"
else skip "PRD checks (no docs/prd yet)"; fi
if [ -d docs/rfc ]; then
  o=$(need docs/rfc 'RFC-*.md' 'Why this is an RFC' 'Alternatives considered' 'Closing evidence')
  [ -z "$o" ] && pass "RFC sections" || bad "RFC sections" "$o"
else skip "RFC checks (no docs/rfc yet)"; fi
if [ -d docs/adr ]; then
  o=$(need docs/adr 'ADR-*.md' 'Status' 'Alternatives considered')
  for f in docs/adr/ADR-*.md; do
    [ -e "$f" ] || continue
    grep -qE 'Accepted|Superseded' "$f" || o+="$f: Status is not Accepted or Superseded"$'\n'
    grep -q 'Proposed' "$f" && o+="$f: contains 'Proposed'"$'\n'
  done
  [ -z "$o" ] && pass "ADR sections" || bad "ADR sections" "${o%$'\n'}"
else skip "ADR checks (no docs/adr yet)"; fi
if [ -d docs/uxs ]; then
  o=$(need docs/uxs 'UXS-*.md' 'Visual fidelity' 'Boundary note')
  [ -z "$o" ] && pass "UXS fields" || bad "UXS fields" "$o"
else skip "UXS checks (no docs/uxs yet)"; fi

# (3b) artifact content checks (the Phase 2 guide's scriptable items)
lacks() { # glob phrase-regex label: files matching glob that lack the phrase
  local f o=""
  for f in $1; do
    [ -e "$f" ] || continue
    grep -qE "$2" "$f" || o+="$f: missing $3"$'\n'
  done
  echo -n "$o"
}
if ls docs/prd/PRD-*.md >/dev/null 2>&1; then
  o=$(lacks 'docs/prd/PRD-*.md' 'PA §' "'PA §' anchor")$(lacks 'docs/prd/PRD-*.md' 'sharpest threat' "'sharpest threat'")$(lacks 'docs/prd/PRD-*.md' '^> \*?\*?Sources' "a Sources line")
  o+=$(grep -lE '^### FR[0-9]' docs/prd/PRD-*.md 2>/dev/null | sed 's/$/: numbered FR requirements/')
  [ -z "$o" ] && pass "PRD anchors and threat" || bad "PRD anchors and threat" "$o"
else skip "PRD anchor checks (no PRD-*.md yet)"; fi
if ls docs/rfc/RFC-*.md >/dev/null 2>&1; then
  o=$(lacks 'docs/rfc/RFC-*.md' 'TA §|TA anchor' "a TA anchor")$(lacks 'docs/rfc/RFC-*.md' 'Closes into|How this closes' "'Closes into' or 'How this closes'")
  [ -z "$o" ] && pass "RFC anchors and closure" || bad "RFC anchors and closure" "$o"
else skip "RFC anchor checks (no RFC-*.md yet)"; fi
if ls docs/adr/ADR-*.md >/dev/null 2>&1; then
  o=$(lacks 'docs/adr/ADR-*.md' 'TA anchor|TA §|RC-TA' "a reference to RC-TA")
  for f in docs/adr/ADR-*.md; do
    [ "$(wc -l <"$f")" -gt 100 ] && o+="$f: over 100 lines"$'\n'
  done
  [ -z "$o" ] && pass "ADR length and TA anchor" || bad "ADR length and TA anchor" "${o%$'\n'}"
else skip "ADR length checks (no ADR-*.md yet)"; fi
if ls docs/uxs/UXS-*.md >/dev/null 2>&1; then
  o=$(lacks 'docs/uxs/UXS-*.md' 'IA anchor' "'IA anchor'")$(lacks 'docs/uxs/UXS-*.md' 'Acceptance criteria' "acceptance criteria")
  for f in docs/uxs/UXS-*.md; do
    n=$(grep -oE 'Default|Hover|Active|Focus|Disabled|Loading|Empty|Error' "$f" | sort -u | wc -l)
    [ "$n" -lt 8 ] && o+="$f: only $n of 8 component states"$'\n'
  done
  [ -z "$o" ] && pass "UXS anchor, criteria, states" || bad "UXS anchor, criteria, states" "${o%$'\n'}"
else skip "UXS content checks (no UXS-*.md yet)"; fi

heads() { # file section... : sections (case-insensitive ## headings) the file lacks
  local f=$1 s o=""; shift
  [ -e "$f" ] || return 0
  for s in "$@"; do grep -qiE "^## $s" "$f" || o+="$f: missing section '$s'"$'\n'; done
  echo -n "$o"
}
if [ -e docs/prd/RC-PA.md ] || [ -e docs/uxs/RC-IA.md ] || [ -e docs/adr/RC-TA.md ]; then
  o=$(heads docs/prd/RC-PA.md Audiences Promises Principles)
  o+=$(heads docs/uxs/RC-IA.md Overview Surfaces 'Topbar patterns' Navigation 'URL structure' 'Shell regions' 'Shared tokens' 'State persistence' 'Entry points' 'Surface map')
  o+=$(heads docs/adr/RC-TA.md Components Contracts Constraints Stack Map)
  [ -z "$o" ] && pass "reference documents' sections" || bad "reference documents' sections" "${o%$'\n'}"
else skip "reference document checks (no RC-PA, RC-IA or RC-TA yet)"; fi

if [ -e docs/adr/RC-TA.md ] && [ -d docs/rfc ]; then
  files=$(ls docs/rfc/RFC-*.md 2>/dev/null | grep -oE 'RFC-[0-9]{4}' | sort -u)
  o=""
  d=$(diff <(echo "$files") <(grep -oE 'RFC-[0-9]{4}' docs/adr/RC-TA.md | sort -u)) || o+="RC-TA map vs docs/rfc files:"$'\n'"$d"$'\n'
  if [ -e docs/rfc/index.md ]; then
    d=$(diff <(echo "$files") <(grep -oE 'RFC-[0-9]{4}' docs/rfc/index.md | sort -u)) || o+="rfc/index.md vs docs/rfc files:"$'\n'"$d"$'\n'
  fi
  [ -z "$o" ] && pass "RFC ids mirror (files, index, RC-TA)" || bad "RFC ids mirror" "${o%$'\n'}"
else skip "RFC id mirror (no RC-TA or docs/rfc)"; fi
if [ -e docs/adr/RC-TA.md ] && ls docs/adr/ADR-*.md >/dev/null 2>&1; then
  files=$(ls docs/adr/ADR-*.md | grep -oE 'ADR-[0-9]{4}' | sort -u)
  o=""
  d=$(diff <(echo "$files") <(sed -n '/^### ADRs/,/^### Decisions awaiting/p' docs/adr/RC-TA.md | grep -oE 'ADR-[0-9]{4}' | sort -u)) || o+="RC-TA ADR table vs docs/adr files:"$'\n'"$d"$'\n'
  if [ -e docs/adr/index.md ]; then
    d=$(diff <(echo "$files") <(grep -oE 'ADR-[0-9]{4}' docs/adr/index.md | sort -u)) || o+="adr/index.md vs docs/adr files:"$'\n'"$d"$'\n'
  fi
  [ -z "$o" ] && pass "ADR ids mirror (files, RC-TA)" || bad "ADR ids mirror" "${o%$'\n'}"
else skip "ADR id mirror (no RC-TA or ADR files)"; fi

# (3c) RC-00's version table agrees with each document's header
rc00=docs/photogrammetry/concept/RC-00-introduction.md
if [ -e "$rc00" ]; then
  o=""
  for pair in 01:RC-01-vision 02:RC-02-project-concept 03:RC-03-data-catalog 04:RC-04-technical-architecture 05:RC-05-design-system; do
    n=${pair%%:*}; f=docs/photogrammetry/concept/${pair#*:}.md
    [ -e "$f" ] || continue
    hv=$(sed -n 's/^\*\*Version:\*\* \([0-9.]*\).*/\1/p' "$f" | head -1)
    tv=$(grep -E "^\| RC-$n " "$rc00" | head -1 | sed -n 's/^| [^|]*| v\([0-9.]*\) .*/\1/p')
    [ "$hv" = "$tv" ] || o+="RC-$n: header v$hv, RC-00 table v${tv:-none}"$'\n'
  done
  [ -z "$o" ] && pass "RC-00 version table matches headers" || bad "RC-00 version table" "${o%$'\n'}"
else skip "RC-00 version table (no RC-00)"; fi

# (3d) public pages link into docs/wip only to an allow-list of dated notes
if [ -d docs/wip ]; then
  allow='wip/(index|research-landscape-2026-11-23|research-metashape-underwater-2026-11-23|review-fable-2026-11-23|step0-status|visual-ideas)\.md'
  o=$(grep -rnoE '\]\([^)]*wip/[^)]*\)' README.md docs/index.md docs/photogrammetry 2>/dev/null | grep -vE "$allow")
  [ -z "$o" ] && pass "no links into docs/wip beyond the allow-list" || bad "links into docs/wip outside the allow-list" "$o"
else skip "wip link check (no docs/wip)"; fi

# (3e) no real ssh logins in docs: a login names a placeholder host, such as root@<rental-host>
out=$(grep -rnIE 'ssh [^ ]*@' docs README.md AGENTS.md apps/studio/README.md apps/ios/README.md 2>/dev/null | grep -vE 'ssh [a-z_]+@<[a-z-]+>')
[ -z "$out" ] && pass "no ssh logins in docs" || bad "ssh logins in docs" "$out"

# (4) no private-guide leak
out=$(grep -rnI 'Process Guide' docs README.md AGENTS.md CLAUDE.md 2>/dev/null)
[ -z "$out" ] && pass "no private-guide references" || bad "private-guide references" "$out"

# (5) no data files tracked
if git rev-parse --git-dir >/dev/null 2>&1; then
  out=$(git ls-files -- 'data/*' 'datasets/*' 'captures/*' 'outputs/*' 'runs/*' \
    '*.NEF' '*.ARW' '*.DNG' '*.dng' '*.nef' '*.arw' '*.HEIC' '*.heic' '*.7z' '*.zip' \
    '*.ply' '*.glb' '*.splat' '*.spz' '*.mcap')
  [ -z "$out" ] && pass "no data files tracked" || bad "data files tracked" "$out"
else skip "tracked-data check (not a git checkout)"; fi

echo ""
[ $fail -eq 0 ] && echo "DOCS CHECK: PASS" || echo "DOCS CHECK: FAIL"
exit $fail
