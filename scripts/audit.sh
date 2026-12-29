#!/usr/bin/env bash
# Read-only macOS disk forensics: what filled System Data, sorted by size, with the next step for each.
# It never changes or deletes anything. Bash 3.2 compatible (the /bin/bash that ships with macOS).
set -uo pipefail
# Apple's Command Line Tools Python saves bytecode under ~/Library/Caches. The audit writes no files.
export PYTHONDONTWRITEBYTECODE=1

usage() {
  cat <<EOF
Usage: $(basename "$0") [--json] [--fast] [--deep] [--strict] [--min-size MB]
  --json          Print one schema-v2 JSON document instead of text (needs python3)
  --fast          Skip the slow home-wide du and the SQLite scan
  --deep          Also scan folders macOS protects (Photos, Mail, backups); macOS may prompt
  --strict        Exit 10 when any Tier 1 finding is at or above its threshold
  --min-size MB   Smallest finding to report, in MB (default: 500)
  -h, --help      Show this help
Exit codes: 0 ran · 2 usage · 3 not macOS · 10 --strict and a Tier 1 finding.
Read-only: nothing is changed or deleted.
EOF
}

JSON=0
FAST=0
DEEP=0
STRICT=0
MIN_MB=500
while [ $# -gt 0 ]; do
  case "$1" in
    -h | --help) usage; exit 0 ;;
    --json) JSON=1 ;;
    --fast) FAST=1 ;;
    --deep) DEEP=1 ;;
    --strict) STRICT=1 ;;
    --min-size | --min-size=*)
      if [ "$1" = "--min-size" ]; then
        [ $# -ge 2 ] || { echo "$(basename "$0"): --min-size needs a value in MB." >&2; exit 2; }
        MIN_MB="$2"
        shift
      else
        MIN_MB="${1#--min-size=}"
      fi
      case "$MIN_MB" in
        '' | *[!0-9]* | ?????????*) echo "$(basename "$0"): --min-size must be a positive whole number of MB." >&2; exit 2 ;;
      esac
      [ "$MIN_MB" -gt 0 ] || { echo "$(basename "$0"): --min-size must be a positive whole number of MB." >&2; exit 2; }
      ;;
    *) echo "$(basename "$0"): unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

# Test hook (mirrors guard.sh): MACTUNE_TEST_ROOT stands in for / and $HOME stays the user's home,
# so tests/test_audit.sh runs on Linux with the stubs in tests/stubs.
ROOT="${MACTUNE_TEST_ROOT:-}"
if [ -n "$ROOT" ]; then
  ROOT="$(cd "$ROOT" 2>/dev/null && pwd -P)" || { echo "$(basename "$0"): MACTUNE_TEST_ROOT is not a directory." >&2; exit 2; }
elif [ "$(uname -s)" != "Darwin" ]; then
  echo "$(basename "$0"): mac-tune audit runs on macOS only." >&2
  exit 3
fi
HOME_DIR="${HOME:?HOME is not set}"
HOME_DIR="${HOME_DIR%/}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REGISTRY="${MACTUNE_PATHS_TSV:-$SCRIPT_DIR/paths.tsv}"
[ -r "$REGISTRY" ] || { echo "$(basename "$0"): cannot read the path registry: $REGISTRY" >&2; exit 2; }
TOOL_VERSION="$(head -n 1 "$SCRIPT_DIR/../VERSION" 2>/dev/null || echo unknown)"
TAB="$(printf '\t')"
NL='
'

if [ "$JSON" -eq 1 ] && ! command -v python3 >/dev/null 2>&1; then
  echo "$(basename "$0"): --json needs python3 (xcode-select --install); text mode works without it." >&2
  exit 2
fi

progress() { if [ "$FAST" -eq 0 ] && [ "$JSON" -eq 0 ]; then echo "mac-tune audit: $*" >&2; fi; }

# Full Disk Access probe: only a process with FDA can read the TCC database.
if [ -n "$ROOT" ]; then
  case "${MACTUNE_FAKE_FDA:-0}" in 1) FDA=1 ;; *) FDA=0 ;; esac
elif [ -r "${HOME_DIR}/Library/Application Support/com.apple.TCC/TCC.db" ]; then
  FDA=1
else
  FDA=0
fi
SCAN_TCC=0
if [ "$FDA" -eq 1 ] || [ "$DEEP" -eq 1 ]; then SCAN_TCC=1; fi

# fmt_kb KB: 1.5 GB / 512 MB.
fmt_kb() { awk -v k="$1" 'BEGIN { if (k >= 1048576) printf "%.1f GB", k / 1048576; else printf "%d MB", k / 1024 }'; }

# show_path PATH: ~ for the home folder, and the test root stripped from system paths.
show_path() {
  case "$1" in
    "$HOME_DIR"/*) printf '~%s' "${1#"$HOME_DIR"}" ;;
    *) if [ -n "$ROOT" ]; then printf '%s' "${1#"$ROOT"}"; else printf '%s' "$1"; fi ;;
  esac
}

# Records: group \t kb \t tier \t id \t path \t hint \t threshold_mb \t guard \t note
# group 0 finding, 1 info, 2 skipped. Kept in memory: the audit writes no files at all.
RECORDS=""
add_record() {
  RECORDS="${RECORDS}$1${TAB}$2${TAB}$3${TAB}$4${TAB}$5${TAB}$6${TAB}$7${TAB}$8${TAB}$9${NL}"
}
SKIPPED=0
CHECKS=0
STRICT_HIT=0
T1_KB=0
T2_KB=0
N_FIND=0

# blocked_reason PATH SCOPE: prints a reason when PATH, or the nearest folder above it that exists,
# cannot be read. A path we cannot see into is "not checked", never "none detected".
blocked_reason() {
  local p="$1" scope="$2" why
  if [ "$scope" = "system" ]; then why="needs sudo"; else why="needs Full Disk Access"; fi
  while [ -n "$p" ] && [ "$p" != "/" ] && [ ! -e "$p" ] && [ ! -L "$p" ]; do p="$(dirname "$p")"; done
  if [ -d "$p" ]; then
    if [ ! -r "$p" ] || [ ! -x "$p" ]; then printf '%s' "$why"; return 0; fi
  elif [ -e "$p" ] && [ ! -r "$p" ]; then
    printf '%s' "$why"; return 0
  fi
  return 1
}

scan_row() {
  local id="$1" tier="$2" thr="$3" scope="$4" guard="$5" tcc="$6" glob="$7" hint="$8"
  local pat show m kb total=0 matched=0 old_ifs reason first=""
  case "$glob" in
    \~/*) pat="${HOME_DIR}/${glob#\~/}" ;;
    /*) pat="${ROOT}${glob}" ;;
    *) return 0 ;;
  esac
  show="$(show_path "$pat")"
  CHECKS=$((CHECKS + 1))
  if [ "$tcc" = "yes" ] && [ "$SCAN_TCC" -eq 0 ]; then
    SKIPPED=$((SKIPPED + 1))
    add_record 2 0 "$tier" "$id" "$show" "$hint" "$thr" "$guard" "not checked: needs Full Disk Access (pass --deep or grant FDA)"
    return 0
  fi
  old_ifs="$IFS"
  IFS="$NL"
  # Word splitting on newlines only, then pathname expansion of the registry glob.
  # shellcheck disable=SC2086
  set -- $pat
  IFS="$old_ifs"
  for m in "$@"; do
    [ -e "$m" ] || [ -L "$m" ] || continue
    matched=$((matched + 1))
    [ -n "$first" ] || first="$m"
    if [ ! -r "$m" ] || { [ -d "$m" ] && [ ! -x "$m" ]; }; then
      reason="needs Full Disk Access"
      [ "$scope" = "system" ] && reason="needs sudo"
      SKIPPED=$((SKIPPED + 1))
      add_record 2 0 "$tier" "$id" "$(show_path "$m")" "$hint" "$thr" "$guard" "not checked: $reason"
      continue
    fi
    if kb="$(du -sk "$m" 2>/dev/null | awk 'END { print $1 + 0 }')"; then
      total=$((total + kb))
    else
      reason="needs Full Disk Access"
      [ "$scope" = "system" ] && reason="needs sudo"
      SKIPPED=$((SKIPPED + 1))
      add_record 2 "${kb:-0}" "$tier" "$id" "$(show_path "$m")" "$hint" "$thr" "$guard" "not fully checked: $reason (at least $(fmt_kb "${kb:-0}") readable)"
    fi
  done
  if [ "$matched" -eq 0 ]; then
    if reason="$(blocked_reason "$pat" "$scope")"; then
      SKIPPED=$((SKIPPED + 1))
      add_record 2 0 "$tier" "$id" "$show" "$hint" "$thr" "$guard" "not checked: $reason"
    fi
    return 0
  fi
  [ "$matched" -eq 1 ] && show="$(show_path "$first")"
  [ "$total" -gt 0 ] || return 0
  if [ "$tier" = "info" ]; then
    add_record 1 "$total" info "$id" "$show" "$hint" "$thr" "$guard" ""
    return 0
  fi
  local floor="$MIN_MB"
  [ "$thr" -lt "$floor" ] && floor="$thr"
  [ "$total" -ge $((floor * 1024)) ] || return 0
  add_record 0 "$total" "$tier" "$id" "$show" "$hint" "$thr" "$guard" ""
  N_FIND=$((N_FIND + 1))
  if [ "$tier" = "1" ]; then
    T1_KB=$((T1_KB + total))
    [ "$total" -ge $((thr * 1024)) ] && STRICT_HIT=1
  else
    T2_KB=$((T2_KB + total))
  fi
}

# --- run -----------------------------------------------------------------------------------------
[ "$JSON" -eq 1 ] || echo "mac-tune audit · read-only · nothing is changed or deleted"

progress "measuring $(($(wc -l < "$REGISTRY") - 1)) known culprit paths..."
while IFS="$TAB" read -r r_id r_tier r_thr r_scope r_guard r_tcc r_glob r_hint <&3; do
  case "$r_id" in '' | id | '#'*) continue ;; esac
  case "$r_thr" in '' | *[!0-9]*) r_thr=0 ;; esac
  scan_row "$r_id" "$r_tier" "$r_thr" "$r_scope" "$r_guard" "$r_tcc" "$r_glob" "$r_hint"
done 3< "$REGISTRY"

SNAPS="$(tmutil listlocalsnapshots / 2>/dev/null | grep -c "com.apple.TimeMachine" || true)"
case "$SNAPS" in '' | *[!0-9]*) SNAPS=0 ;; esac
if [ "$SNAPS" -gt 0 ]; then
  add_record 1 0 info local_snapshots "tmutil listlocalsnapshots /" "$SNAPS local Time Machine snapshot(s); macOS thins them on demand" 0 no "count=$SNAPS"
fi

# Overview lists (text and JSON): "kb \t path" lines, biggest first.
PROTECTED="Desktop Documents Downloads Pictures Library"
TOP_HOME=""
LARGE_DB=""
if [ "$FAST" -eq 0 ]; then
  progress "measuring top-level home folders (pass --fast to skip)..."
  shopt -s nullglob dotglob
  for d in "$HOME_DIR"/*; do
    b="$(basename "$d")"
    case " $PROTECTED " in *" $b "*) [ "$SCAN_TCC" -eq 1 ] || continue ;; esac
    k="$(du -sk "$d" 2>/dev/null | awk 'END { print $1 + 0 }')"
    TOP_HOME="${TOP_HOME}${k:-0}${TAB}$(show_path "$d")${NL}"
  done
  shopt -u nullglob dotglob
  TOP_HOME="$(printf '%s' "$TOP_HOME" | sort -t "$TAB" -k1,1nr | head -n 12)"
  progress "looking for SQLite databases over 100 MB..."
  DB_ROOTS="$HOME_DIR/Library/Application Support"
  [ "$SCAN_TCC" -eq 1 ] && DB_ROOTS="${DB_ROOTS}${NL}$HOME_DIR/Library/Containers"
  old_ifs="$IFS"
  IFS="$NL"
  for r in $DB_ROOTS; do
    [ -d "$r" ] || continue
    while IFS= read -r f; do
      k="$(du -sk "$f" 2>/dev/null | awk 'END { print $1 + 0 }')"
      LARGE_DB="${LARGE_DB}${k:-0}${TAB}$(show_path "$f")${NL}"
    done <<EOF
$(find "$r" -maxdepth 4 -type f \( -name "*.sqlite" -o -name "*.sqlite3" -o -name "*.db" \) -size +100M 2>/dev/null)
EOF
  done
  IFS="$old_ifs"
  LARGE_DB="$(printf '%s' "$LARGE_DB" | sort -t "$TAB" -k1,1nr | head -n 10)"
fi

MACOS="$(sw_vers -productVersion 2>/dev/null || echo '?')"
BUILD="$(sw_vers -buildVersion 2>/dev/null || echo '?')"
ARCH="$(uname -m)"
CPU="$(sysctl -n machdep.cpu.brand_string 2>/dev/null || sysctl -n hw.model 2>/dev/null || echo '?')"
MEM="$(sysctl -n hw.memsize 2>/dev/null || echo 0)"
case "$MEM" in '' | *[!0-9]*) MEM=0 ;; esac
RAM_GB=$((MEM / 1073741824))
ELAPSED=$SECONDS
SORTED="$(printf '%s' "$RECORDS" | sort -t "$TAB" -k1,1n -k2,2nr)"

if [ "$JSON" -eq 1 ]; then
  # Embedded JSON writer: reads tab-separated lines on stdin, so the shell never builds JSON by hand.
  JSON_PY='
import json, sys
meta, recs, home, dbs = {}, [], [], []
for line in sys.stdin.read().split("\n"):
    if not line:
        continue
    f = line.split("\t")
    if f[0] == "M":
        meta[f[1]] = f[2] if len(f) > 2 else ""
    elif f[0] == "R" and len(f) >= 10:
        recs.append(f[1:10])
    elif f[0] in ("H", "Q") and len(f) >= 3:
        (home if f[0] == "H" else dbs).append({"size_mb": round(int(f[1]) / 1024, 1), "path": f[2]})
def tier(t):
    return int(t) if t.isdigit() else t
findings, info, skipped = [], [], []
for g, kb, t, i, p, hint, thr, guard, note in recs:
    kb = int(kb or 0)
    if g == "0":
        findings.append({"id": i, "tier": tier(t), "size_mb": round(kb / 1024, 1), "size_gb": round(kb / 1048576, 2),
                         "threshold_mb": int(thr or 0), "over_threshold": kb >= int(thr or 0) * 1024,
                         "guarded": guard == "yes", "path": p, "next_step": hint})
    elif g == "1":
        item = {"id": i, "path": p, "note": hint}
        if note.startswith("count="):
            item["count"] = int(note[6:])
        else:
            item["size_mb"] = round(kb / 1024, 1)
        info.append(item)
    else:
        skipped.append({"id": i, "tier": tier(t), "path": p, "reason": note})
num = lambda k: int(meta.get(k, "0") or 0)
doc = {
    "schema_version": 2,
    "tool": "mac-tune audit",
    "tool_version": meta.get("tool_version"),
    "read_only": True,
    "system": {"macos": meta.get("macos"), "build": meta.get("build"), "arch": meta.get("arch"),
               "cpu": meta.get("cpu"), "ram_gb": num("ram_gb"),
               "full_disk_access": meta.get("fda") == "1"},
    "options": {"fast": meta.get("fast") == "1", "deep": meta.get("deep") == "1",
                "strict": meta.get("strict") == "1", "min_size_mb": num("min_mb")},
    "findings": findings,
    "info": info,
    "skipped": skipped,
    "top_home": None if meta.get("fast") == "1" else home,
    "large_sqlite": None if meta.get("fast") == "1" else dbs,
    "summary": {"total_gb": round(num("total_kb") / 1048576, 2), "findings": len(findings),
                "tier1_gb": round(num("t1_kb") / 1048576, 2), "tier2_gb": round(num("t2_kb") / 1048576, 2),
                "checks": num("checks"), "skipped": len(skipped), "seconds": num("seconds"),
                "strict_triggered": meta.get("strict_hit") == "1"},
}
json.dump(doc, sys.stdout, indent=2, ensure_ascii=False)
sys.stdout.write("\n")
'
  {
    printf 'M\t%s\t%s\n' tool_version "$TOOL_VERSION" macos "$MACOS" build "$BUILD" arch "$ARCH" cpu "$CPU" \
      ram_gb "$RAM_GB" fda "$FDA" fast "$FAST" deep "$DEEP" strict "$STRICT" min_mb "$MIN_MB" \
      total_kb "$((T1_KB + T2_KB))" t1_kb "$T1_KB" t2_kb "$T2_KB" checks "$CHECKS" seconds "$ELAPSED" \
      strict_hit "$STRICT_HIT"
    [ -z "$SORTED" ] || printf '%s\n' "$SORTED" | sed 's/^/R	/'
    [ -z "$TOP_HOME" ] || printf '%s\n' "$TOP_HOME" | sed 's/^/H	/'
    [ -z "$LARGE_DB" ] || printf '%s\n' "$LARGE_DB" | sed 's/^/Q	/'
  } | python3 -c "$JSON_PY" || exit 1
  if [ "$STRICT" -eq 1 ] && [ "$STRICT_HIT" -eq 1 ]; then exit 10; fi
  exit 0
fi

# --- text report -----------------------------------------------------------------------------------
if [ "$FDA" -eq 1 ]; then
  FDA_TXT="Full Disk Access: yes"
elif [ "$DEEP" -eq 1 ]; then
  FDA_TXT="Full Disk Access: no (--deep: protected folders scanned, macOS may prompt; ${SKIPPED} checks skipped)"
else
  FDA_TXT="Full Disk Access: no (${SKIPPED} checks skipped; pass --deep or grant FDA)"
fi
echo "macOS ${MACOS} (${BUILD}) · ${ARCH} · ${CPU} · ${RAM_GB} GB · ${FDA_TXT}"

sec() { printf '\n=== %s ===\n' "$1"; }
list_kb() { printf '%s\n' "$1" | while IFS="$TAB" read -r k p; do [ -n "$k" ] && printf '%10s  %s\n' "$(fmt_kb "$k")" "$p"; done; }

sec "STORAGE & APFS"
DATA_VOL="${ROOT}/System/Volumes/Data"
[ -d "$DATA_VOL" ] || DATA_VOL="${ROOT:-/}"
df -h "$DATA_VOL" 2>/dev/null || true
diskutil info "${DATA_VOL#"$ROOT"}" 2>/dev/null | grep -E "Container (Total|Free) Space|Volume Free Space|FileVault" || true
echo "Local Time Machine snapshots: ${SNAPS}"

if [ "$FAST" -eq 0 ]; then
  sec "TOP HOME FOLDERS"
  if [ -n "$TOP_HOME" ]; then list_kb "$TOP_HOME"; else echo "(home folder is empty or unreadable)"; fi
  [ "$SCAN_TCC" -eq 1 ] || echo "(not measured without Full Disk Access: ${PROTECTED}; pass --deep to include)"
  sec "LARGE SQLITE DATABASES (>100 MB, VACUUM CANDIDATES)"
  if [ -n "$LARGE_DB" ]; then list_kb "$LARGE_DB"; else echo "(no database over 100 MB in the folders checked)"; fi
fi

sec "MEMORY, SWAP & BACKGROUND LOAD"
echo "Swap: $(sysctl -n vm.swapusage 2>/dev/null || echo '?')"
memory_pressure -Q 2>/dev/null | grep "System-wide" || true
echo "Mounted DMGs: $(hdiutil info 2>/dev/null | grep -c '^image-path' || true)"
echo "3rd-party launchd jobs: $(launchctl list 2>/dev/null | awk 'NR>1 && $3 !~ /^com\.apple\./' | wc -l | tr -d ' ')"
echo "Spotlight: $(mdutil -s / 2>/dev/null | tr '\n' ' ')"

sec "FINDINGS (sorted by size)"
printf '%-5s %-9s %-22s %s\n' TIER SIZE WHAT "PATH → NEXT STEP"
if [ -n "$SORTED" ]; then
  printf '%s\n' "$SORTED" | while IFS="$TAB" read -r g k t i p hint thr guard note; do
    case "$g" in
      0) printf '%-5s %-9s %-22s %s\n      → %s\n' "$t" "$(fmt_kb "$k")" "$i" "$p" "$hint" ;;
      1)
        case "$note" in
          count=*) printf '%-5s %-9s %-22s %s\n' info "${note#count=}" "$i" "$p · $hint" ;;
          *) printf '%-5s %-9s %-22s %s\n' info "$(fmt_kb "$k")" "$i" "$p · $hint" ;;
        esac
        ;;
      *) printf '%-5s %s %-22s %s\n      %s\n' skip "—        " "$i" "$p" "$note" ;;
    esac
  done
fi
[ "$N_FIND" -gt 0 ] || echo "(no finding at or above ${MIN_MB} MB among the ${CHECKS} paths checked$([ "$SKIPPED" -gt 0 ] && printf '; %s not checked, see skip rows' "$SKIPPED"))"
printf 'SUMMARY: %s in %s findings (Tier 1: %s, Tier 2: %s) · %s checks skipped · %ss\n' \
  "$(awk -v k="$((T1_KB + T2_KB))" 'BEGIN { printf "%.1f GB", k / 1048576 }')" "$N_FIND" \
  "$(awk -v k="$T1_KB" 'BEGIN { printf "%.1f GB", k / 1048576 }')" \
  "$(awk -v k="$T2_KB" 'BEGIN { printf "%.1f GB", k / 1048576 }')" "$SKIPPED" "$ELAPSED"

if [ "$STRICT" -eq 1 ] && [ "$STRICT_HIT" -eq 1 ]; then exit 10; fi
exit 0
