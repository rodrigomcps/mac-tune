#!/usr/bin/env bash
# Tests scripts/audit.sh v2 on a fake tree (MACTUNE_TEST_ROOT + fake HOME) with the stubs in tests/stubs.
# Runs on macOS and Linux and writes only to a temporary folder.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
# shellcheck source=tests/lib.sh
. tests/lib.sh

AUDIT="$PWD/scripts/audit.sh"
REG="$PWD/scripts/paths.tsv"
T="$(mktemp -d)" || exit 1
cleanup() { chmod -R u+rwx "$T" 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT
R="$T/root"
H="$T/home"
OUT="$T/out" # results live outside the audited trees
mkdir -p "$R" "$H" "$OUT"
export PATH="$PWD/tests/stubs:$PATH"
export STUB_LOG="$OUT/stub.log"

# mkfile PATH MB: real (non-sparse) bytes so du sees them.
mkfile() { mkdir -p "$(dirname "$1")" && head -c "$(($2 * 1048576))" /dev/zero > "$1"; }

run_audit() { HOME="$H" MACTUNE_TEST_ROOT="$R" MACTUNE_FAKE_FDA="${FDA:-0}" "$BASH" "$AUDIT" "$@"; }

echo "registry"
check "every row has 8 tab-separated columns" awk -F '\t' 'NF != 8 { exit 1 }' "$REG"
check "header is the documented one" grep -qx "$(printf 'id\ttier\tthreshold_mb\tscope\tguard\ttcc\tpath_glob\taction_hint')" "$REG"
for g in uarpd_assets photos_spotlight homebrew_logs_arm homebrew_logs_intel updater_caches root_trash; do
  check "guard target $g is in the registry with guard=yes" awk -F '\t' -v id="$g" '$1 == id && $5 == "yes" { f = 1 } END { exit !f }' "$REG"
done
for id in claude_debug claude_versions codex_logs codex_cache cursor_cache; do
  check "$id is review-only" awk -F '\t' -v id="$id" '$1 == id && $2 == 2 && $5 == "no" { f = 1 } END { exit !f }' "$REG"
done
for id in cloudkit_bird idleassetsd docker_raw orbstack ollama_models lmstudio_models claude_vm_bundles \
  xcode_derived xcode_archives xcode_devicesupport coresimulator sim_runtimes homebrew_cache huggingface_cache \
  npm_cache pnpm_store yarn_cache pip_cache uv_cache gobuild_cache cargo_registry gradle_cache m2_repo \
  ios_backups macos_installers mail_downloads syncthing_index; do
  check "registry has $id" awk -F '\t' -v id="$id" '$1 == id { f = 1 } END { exit !f }' "$REG"
done
check "cloudkit_bird is never guarded" awk -F '\t' '$1 == "cloudkit_bird" && $5 == "no" { f = 1 } END { exit !f }' "$REG"
check "ios_backups and mail_downloads are TCC rows" awk -F '\t' '($1 == "ios_backups" || $1 == "mail_downloads") && $6 == "yes" { n++ } END { exit n != 2 }' "$REG"
check "every tier is 1, 2 or info" awk -F '\t' 'NR > 1 && $2 != "1" && $2 != "2" && $2 != "info" { exit 1 }' "$REG"

# The fake machine: known sizes across registry paths.
mkfile "$R/private/var/db/accessoryupdater/uarpd/assets/blob" 3       # Tier 1, under its 512 MB threshold
mkfile "$R/Applications/Install macOS Tahoe.app/Contents/pkg" 4       # Tier 2, system glob with spaces
mkfile "$H/.ollama/models/blobs/m1" 6                                 # Tier 2, the biggest
mkfile "$H/Library/Caches/Homebrew/downloads/x.tar.gz" 2              # Tier 1
mkfile "$H/.npm/_cacache/content/a" 1                                 # Tier 1
mkfile "$H/Library/Caches/Electron-updater/pending/old.zip" 1         # Tier 1 glob ~/Library/Caches/*-updater
mkfile "$H/Library/Application Support/Syncthing/index-v2/db" 1       # info row
mkfile "$H/Library/Application Support/MobileSync/Backup/dev/f" 2     # TCC row: skipped without FDA
mkfile "$H/.cargo/registry/tiny" 0                                    # exists but below --min-size
mkfile "$H/Library/Developer/Xcode/DerivedData/Proj/big" 5            # made unreadable below
mkdir -p "$R/private/var/root/.Trash"
chmod 000 "$H/Library/Developer/Xcode/DerivedData"
chmod 000 "$R/private/var/root"
AS_ROOT=0
[ "$(id -u)" -eq 0 ] && AS_ROOT=1

touch "$OUT/marker"
sleep 1
BEFORE="$({ tree_state "$T/root"; tree_state "$T/home"; } 2>/dev/null)"

echo "text mode"
run_audit --min-size 1 > "$OUT/text" 2> "$OUT/err"
RC=$?
TXT="$(cat "$OUT/text")"
check "exit 0 without --strict" [ "$RC" -eq 0 ]
check "first line is the read-only banner" [ "$(head -n 1 "$OUT/text")" = "mac-tune audit · read-only · nothing is changed or deleted" ]
has "header reports Full Disk Access: no" "$TXT" "Full Disk Access: no ("
has "header says how to include skipped checks" "$TXT" "checks skipped; pass --deep or grant FDA)"
has "findings section" "$TXT" "=== FINDINGS (sorted by size) ==="
has "progress hint goes to stderr" "$(cat "$OUT/err")" "mac-tune audit: measuring"
lacks "progress hint is not on stdout" "$TXT" "mac-tune audit: measuring"
lacks "never says none detected" "$TXT" "none detected"

# Findings rows in order: tier, size, id.
ROWS="$(awk '/^=== FINDINGS/ { f = 1; next } f && /^[12] / { print $1, $4 }' "$OUT/text")"
check "findings sorted by size, biggest first" [ "$ROWS" = "$(printf '2 ollama_models\n2 macos_installers\n1 uarpd_assets\n1 homebrew_cache\n1 npm_cache\n1 updater_caches')" ]
has "ollama finding carries its next step" "$TXT" "→ Ollama models; ollama list, ollama rm MODEL"
has "system paths are shown without the test root" "$TXT" "/private/var/db/accessoryupdater/uarpd/assets"
has "home paths are shown with ~" "$TXT" " ~/.ollama/models"
has "glob with spaces resolves to the installer app" "$TXT" "/Applications/Install macOS Tahoe.app"
has "info row for Syncthing" "$TXT" "syncthing_index"
has "Time Machine snapshots as info" "$TXT" "local_snapshots"
lacks "rows under --min-size are left out" "$TXT" "cargo_registry"
has "TCC row listed as skipped" "$TXT" "ios_backups"
has "TCC skip says why" "$TXT" "not checked: needs Full Disk Access (pass --deep or grant FDA)"
if [ "$AS_ROOT" -eq 0 ]; then
  check "unreadable DerivedData is a skip row" grep -A1 -E '^skip .*xcode_derived' "$OUT/text"
  has "unreadable user folder: needs Full Disk Access" "$(grep -A1 -E '^skip .*xcode_derived' "$OUT/text")" "not checked: needs Full Disk Access"
  has "unreadable system folder: needs sudo" "$(grep -A1 -E '^skip .*root_trash' "$OUT/text")" "not checked: needs sudo"
  lacks "unreadable folder is never a finding" "$ROWS" "xcode_derived"
  SKIPS=5 # photos_spotlight, ios_backups, mail_downloads (TCC) + xcode_derived, root_trash (unreadable)
else
  echo "  (running as root: chmod 000 cannot hide folders, unreadable checks skipped)"
  SKIPS=3
fi
has "summary counts findings and skips" "$TXT" "in 6 findings (Tier 1: "
has "summary skip count" "$TXT" "· ${SKIPS} checks skipped · "
has "header skip count matches" "$TXT" "Full Disk Access: no (${SKIPS} checks skipped"

echo "json mode"
run_audit --min-size 1 --json > "$OUT/json" 2> "$OUT/jerr"
check "--json exits 0" [ $? -eq 0 ]
check "--json is valid JSON" python3 -m json.tool "$OUT/json"
check "--json prints nothing on stderr" [ ! -s "$OUT/jerr" ]
J='import json,sys; d=json.load(open(sys.argv[1]))'
check "schema_version 2 and read_only" python3 -c "$J"'; assert d["schema_version"] == 2 and d["read_only"] is True' "$OUT/json"
check "json findings sorted by size" python3 -c "$J"'; s=[f["size_mb"] for f in d["findings"]]; assert s == sorted(s, reverse=True) and len(s) == 6' "$OUT/json"
check "json tiers are right" python3 -c "$J"'; t={f["id"]: f["tier"] for f in d["findings"]}; assert t["ollama_models"] == 2 and t["npm_cache"] == 1 and t["uarpd_assets"] == 1' "$OUT/json"
check "json summary totals add up" python3 -c "$J"'; s=d["summary"]; assert abs(s["total_gb"] - s["tier1_gb"] - s["tier2_gb"]) < 0.02 and abs(s["total_gb"] - sum(f["size_gb"] for f in d["findings"])) < 0.05' "$OUT/json"
check "json lists skipped checks with a reason" python3 -c "$J"'; r={x["id"]: x["reason"] for x in d["skipped"]}; assert r["ios_backups"].startswith("not checked")' "$OUT/json"
check "json skip count matches text" python3 -c "$J"'; assert len(d["skipped"]) == int(sys.argv[2])' "$OUT/json" "$SKIPS"
check "json reports FDA false" python3 -c "$J"'; assert d["system"]["full_disk_access"] is False' "$OUT/json"
check "json info has snapshot count" python3 -c "$J"'; assert [i for i in d["info"] if i.get("count") == 2]' "$OUT/json"
run_audit --min-size 1 --json --fast > "$OUT/jfast"
check "--fast --json leaves out the home overview" python3 -c "$J"'; assert d["top_home"] is None and d["options"]["fast"]' "$OUT/jfast"

echo "Full Disk Access and --deep"
FDA=1 run_audit --min-size 1 --fast > "$OUT/fda"
has "fake FDA reports yes" "$(cat "$OUT/fda")" "Full Disk Access: yes"
has "with FDA the TCC row is measured" "$(awk '/^=== FINDINGS/ { f = 1 } f' "$OUT/fda")" "ios_backups"
lacks "with FDA no TCC skip" "$(cat "$OUT/fda")" "pass --deep or grant FDA)"
run_audit --min-size 1 --fast --deep > "$OUT/deep"
has "--deep scans TCC rows" "$(grep -E '^2 .*ios_backups' "$OUT/deep")" "ios_backups"
run_audit --fast > "$OUT/default"
has "default --min-size 500 hides small finds without hiding skips" "$(cat "$OUT/default")" "(no finding at or above 500 MB"
lacks "default run never says none detected" "$(cat "$OUT/default")" "none detected"

echo "exit codes"
run_audit --min-size 1 --fast --strict > /dev/null
check "--strict exits 0 when no Tier 1 finding is over its threshold" [ $? -eq 0 ]
awk -F '\t' 'BEGIN { OFS = "\t" } $1 == "uarpd_assets" { $3 = 2 } { print }' "$REG" > "$OUT/paths.tsv"
MACTUNE_PATHS_TSV="$OUT/paths.tsv" run_audit --min-size 1 --fast --strict > /dev/null
check "--strict exits 10 on a Tier 1 finding over its threshold" [ $? -eq 10 ]
MACTUNE_PATHS_TSV="$OUT/paths.tsv" run_audit --min-size 1 --fast --strict --json > "$OUT/jstrict"
check "--strict --json exits 10 too" [ $? -eq 10 ]
check "--strict --json is still valid" python3 -c "$J"'; assert d["summary"]["strict_triggered"] is True' "$OUT/jstrict"
run_audit --bogus > /dev/null 2>&1
check "unknown flag exits 2" [ $? -eq 2 ]
for bad in 0 -5 abc 1.5 ""; do
  run_audit --min-size "$bad" > /dev/null 2>&1
  check "--min-size '$bad' exits 2" [ $? -eq 2 ]
done
run_audit --min-size > /dev/null 2>&1
check "--min-size without a value exits 2" [ $? -eq 2 ]
run_audit --help > "$OUT/help"
check "--help exits 0" [ $? -eq 0 ]
has "--help lists --strict" "$(cat "$OUT/help")" "--strict"
if [ "$(uname -s)" != "Darwin" ]; then
  env -u MACTUNE_TEST_ROOT HOME="$H" "$BASH" "$AUDIT" > /dev/null 2>&1
  check "not macOS and no test root exits 3" [ $? -eq 3 ]
fi
check "stubs were used" grep -q "^sw_vers" "$STUB_LOG"

echo "read-only"
AFTER="$({ tree_state "$T/root"; tree_state "$T/home"; } 2>/dev/null)"
check "the audited trees are byte-for-byte unchanged" [ "$BEFORE" = "$AFTER" ]
check "nothing newer than the marker in the audited trees" [ -z "$(find "$R" "$H" -newer "$OUT/marker" 2>/dev/null)" ]

finish
