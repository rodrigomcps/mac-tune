#!/usr/bin/env bash
# Tests for `power.py --apply-safe` and `--undo` against a stub pmset that keeps its state in a file,
# so no real power setting is ever touched. Runs on macOS and Linux (bash 3.2 compatible).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tests/lib.sh
. "$HERE/lib.sh"
SCRIPT="$HERE/../scripts/power.py"
PY="${PYTHON:-python3}"
T="$(mktemp -d)" && [ -n "$T" ] && [ -d "$T" ] || { echo "could not create a temporary folder" >&2; exit 1; }
T="$(cd "$T" && pwd -P)" || exit 1
trap 'rm -rf "$T"' EXIT

STATE="$T/pmset-state"
STUB="$T/pmset"
STUB_LOG="$T/pmset.log"
BACKUPS="$T/state"
export STATE STUB_LOG

# Stub pmset: `-g custom` prints the battery profile from $STATE; `-b KEY VALUE` updates it unless
# "$STUB_IGNORE" names that exact write (to force a verify mismatch). Every call is logged.
cat > "$STUB" <<'STUBEOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_LOG"
if [ "${1:-}" = "-g" ]; then
  if [ "${2:-}" = "custom" ]; then
    echo "Battery Power:"
    while read -r k v; do printf ' %-20s %s\n' "$k" "$v"; done < "$STATE"
    echo "AC Power:"
    echo " powernap             1"
    echo " displaysleep         0"
    echo " tcpkeepalive         1"
  fi
  exit 0
fi
if [ "${1:-}" = "-b" ] && [ $# -eq 3 ]; then
  [ "${STUB_IGNORE:-}" = "$2 $3" ] && exit 0
  awk -v k="$2" -v v="$3" '$1 == k { $2 = v } { print $1, $2 }' "$STATE" > "$STATE.new" && mv "$STATE.new" "$STATE"
  exit 0
fi
exit 1
STUBEOF
chmod +x "$STUB"

reset_state() {
  printf '%s\n' "lowpowermode 0" "standby 1" "hibernatemode 3" "powernap 1" "proximitywake 1" \
    "displaysleep 60" "womp 0" "sleep 1" "tcpkeepalive 1" > "$STATE"
  : > "$STUB_LOG"
}

battery() {
  MACTUNE_TEST_ROOT="$T" MACTUNE_PMSET="$STUB" MACTUNE_STATE_DIR="$BACKUPS" "$PY" "$SCRIPT" "$@"
}

value() { awk -v k="$1" '$1 == k { print $2 }' "$STATE"; }
writes() { grep '^-b ' "$STUB_LOG" || true; }
backup_count() { find "$BACKUPS" -name 'pmset-backup-*.tsv' 2>/dev/null | wc -l | tr -d ' '; }

echo "battery --apply-safe / --undo"

reset_state
INITIAL="$(cat "$STATE")"

battery --apply-safe --json >/dev/null 2>&1
rc=$?
if [ "$rc" -eq 2 ]; then ok "--apply-safe with --json is refused (exit 2)"; else fail "--apply-safe --json exit $rc"; fi
if [ -z "$(writes)" ]; then ok "refused run wrote nothing"; else fail "refused run wrote settings"; fi

battery --apply-safe </dev/null >/dev/null 2>&1
rc=$?
if [ "$rc" -ne 0 ] && [ -z "$(writes)" ]; then ok "no --yes and no terminal: refuses, writes nothing"; else fail "non-interactive run without --yes (exit $rc)"; fi

out="$(battery --apply-safe --yes 2>&1)"
rc=$?
if [ "$rc" -eq 0 ]; then ok "--apply-safe --yes exits 0"; else fail "--apply-safe --yes exit $rc: $out"; fi
w="$(writes)"
has "sets powernap 0 on battery profile" "$w" "-b powernap 0"
has "sets proximitywake 0 on battery profile" "$w" "-b proximitywake 0"
has "sets displaysleep 5 on battery profile" "$w" "-b displaysleep 5"
lacks "never touches tcpkeepalive" "$w" "tcpkeepalive"
lacks "never touches hibernatemode" "$w" "hibernatemode"
lacks "never touches womp when already 0" "$w" "womp"
if [ "$(printf '%s\n' "$w" | grep -c .)" -eq 3 ]; then ok "exactly three writes"; else fail "write count: $w"; fi
if [ "$(value powernap)" = 0 ] && [ "$(value proximitywake)" = 0 ] && [ "$(value displaysleep)" = 5 ]; then ok "stub state changed"; else fail "stub state: $(cat "$STATE")"; fi
if [ "$(value tcpkeepalive)" = 1 ]; then ok "tcpkeepalive still 1"; else fail "tcpkeepalive changed"; fi
has "prints the undo command" "$out" "undo: sudo mac-tune battery --undo $BACKUPS/pmset-backup-"

if [ "$(backup_count)" -eq 1 ]; then ok "one backup written"; else fail "backups: $(backup_count)"; fi
BK="$(find "$BACKUPS" -name 'pmset-backup-*.tsv' | head -n 1)"
rows="$(grep -v '^#' "$BK" | cut -f1,2 | LC_ALL=C sort | tr '\t\n' ' ;')"
if [ "$rows" = "displaysleep 60;powernap 1;proximitywake 1;" ]; then ok "backup holds only changed keys with prior values"; else fail "backup rows: $rows"; fi
case "$(basename "$BK")" in
  pmset-backup-[0-9]*T[0-9]*Z*.tsv) ok "backup name has a UTC stamp" ;;
  *) fail "backup name $(basename "$BK")" ;;
esac

: > "$STUB_LOG"
out="$(battery --apply-safe --yes 2>&1)"
rc=$?
if [ "$rc" -eq 0 ] && [ -z "$(writes)" ] && [ "$(backup_count)" -eq 1 ]; then ok "second run: nothing to apply, no new backup"; else fail "second run (exit $rc): $out"; fi

: > "$STUB_LOG"
battery --undo latest >/dev/null 2>&1
rc=$?
if [ "$rc" -eq 0 ]; then ok "--undo latest exits 0"; else fail "--undo latest exit $rc"; fi
if [ "$(cat "$STATE")" = "$INITIAL" ]; then ok "--undo latest restores the exact prior values"; else fail "after undo: $(cat "$STATE")"; fi
lacks "undo never touches tcpkeepalive" "$(writes)" "tcpkeepalive"

battery --undo "$T/no-such-backup.tsv" >/dev/null 2>&1
rc=$?
if [ "$rc" -ne 0 ]; then ok "--undo with a missing file fails"; else fail "--undo missing file exit 0"; fi

# Forced verify mismatch: the stub ignores the displaysleep write, so power.py must roll back and exit 1.
reset_state
out="$(STUB_IGNORE="displaysleep 5" battery --apply-safe --yes 2>&1)"
rc=$?
if [ "$rc" -eq 1 ]; then ok "verify mismatch exits 1"; else fail "verify mismatch exit $rc: $out"; fi
has "verify mismatch explains the rollback" "$out" "restoring"
if [ "$(cat "$STATE")" = "$INITIAL" ]; then ok "verify mismatch restores every prior value"; else fail "after rollback: $(cat "$STATE")"; fi
has "rollback rewrote powernap 1" "$(writes)" "-b powernap 1"

# Without the test root the hooks are ignored: the real pmset is never reached through the stub, and
# off macOS the tool refuses before anything else; on macOS it needs root.
reset_state
if [ "$(id -u)" -ne 0 ]; then
  MACTUNE_PMSET="$STUB" MACTUNE_STATE_DIR="$BACKUPS" "$PY" "$SCRIPT" --apply-safe --yes >/dev/null 2>&1
  rc=$?
  if [ "$rc" -ne 0 ] && [ -z "$(writes)" ]; then ok "refuses without root outside test mode"; else fail "non-root run exit $rc"; fi
else
  ok "running as root: non-root refusal not testable here"
fi

finish
