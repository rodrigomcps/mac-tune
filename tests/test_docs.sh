#!/usr/bin/env bash
# Verify README, assets, and benchmark JSON stay honest and in sync with the CLI.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

PASS=0
FAIL=0
ok()   { echo "  ok    $1"; PASS=$((PASS + 1)); }
fail() { echo "  FAIL  $1"; FAIL=$((FAIL + 1)); }

# 1. Banned misleading claims must never reappear in README or SVGs
BANNED_FILES=(README.md assets/*.svg)
for pat in "15,501" "27926" "VERIFIED JSON" "280×" "27\.2%"; do
  if grep -En "$pat" "${BANNED_FILES[@]}" >/dev/null 2>&1; then
    fail "banned pattern found: $pat"
  else
    ok "no banned pattern: $pat"
  fi
done

# 2. Every top-level CLI subcommand documented in README appears in mac-tune help
HELP_OUT="$(bash bin/mac-tune help)"
for cmd in audit battery benchmark compare guard archive doctor report; do
  if grep -qw "$cmd" <<< "$HELP_OUT"; then
    ok "mac-tune help documents: $cmd"
  else
    fail "mac-tune help missing: $cmd"
  fi
done

# 3. Every guard target in scripts/guard.sh is registered in scripts/paths.tsv with guard=yes
for gid in uarpd_assets photos_spotlight homebrew_logs_arm homebrew_logs_intel updater_caches root_trash; do
  if awk -F'\t' -v id="$gid" '$1 == id && $5 == "yes" { found=1 } END { exit !found }' scripts/paths.tsv; then
    ok "paths.tsv registers guard target: $gid"
  else
    fail "paths.tsv missing guard=yes target: $gid"
  fi
done

# 4. VERSION matches .claude-plugin/marketplace.json
VER="$(tr -d '[:space:]' < VERSION)"
if python3 -c 'import json, sys; d=json.load(open(".claude-plugin/marketplace.json")); sys.exit(0 if d["metadata"]["version"] == sys.argv[1] else 1)' "$VER"; then
  ok "marketplace.json version matches VERSION ($VER)"
else
  fail "marketplace.json version mismatch"
fi

# 4b. Portable plugin.json (Codex and other Agent Plugins hosts) matches VERSION and points at real files
if python3 -c '
import json, os, sys
d = json.load(open("plugin.json"))
ui = d["extensions"]["com.openai"]["interface"]
assert d["version"] == sys.argv[1] and d["name"] == "mac-tune" and d["license"] == "MIT"
for key in ("composerIcon", "logo"):
    assert ui[key].startswith("./") and os.path.isfile(ui[key]), key
assert os.path.isfile("skills/mac-tune/SKILL.md")
' "$VER"; then
  ok "plugin.json version matches VERSION and its icon and skill exist"
else
  fail "plugin.json is out of date or points at missing files"
fi

# 5. Root SKILL.md and skills/mac-tune/SKILL.md stay in sync on frontmatter name/description
if python3 -c '
def fm(p):
    lines = open(p, encoding="utf-8").read().splitlines()
    return [ln for ln in lines[:10] if ln.startswith(("name:", "description:"))]
import sys
sys.exit(0 if fm("SKILL.md") == fm("skills/mac-tune/SKILL.md") else 1)
'; then
  ok "SKILL.md and skills/mac-tune/SKILL.md frontmatter match"
else
  fail "SKILL.md frontmatter mismatch"
fi

echo "  ${PASS} passed, ${FAIL} failed"
[ "$FAIL" -eq 0 ]
