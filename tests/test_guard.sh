#!/usr/bin/env bash
# Tests for scripts/guard.sh against a fake disk tree (MACTUNE_TEST_ROOT), so nothing real is ever cleaned.
# Runs on macOS and Linux. Where sudo works without a password (CI runners), it also runs the guard as
# root to prove that user-writable folders are cleaned with their owner's privileges.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tests/lib.sh
. "$HERE/lib.sh"
SCRIPT="$HERE/../scripts/guard.sh"
# The cleanup below removes $T, so it is only set up once mktemp has really made a folder of our own.
T="$(mktemp -d)" && [ -n "$T" ] && [ -d "$T" ] || { echo "could not create a temporary folder" >&2; exit 1; }
T="$(cd "$T" && pwd -P)" || exit 1
trap 'sudo -n rm -rf "$T" 2>/dev/null || { chmod -R u+rwx "$T" 2>/dev/null; rm -rf "$T"; }' EXIT

R="$T/root"
JOURNALS="Pictures/Photos Library.photoslibrary/database/search/Spotlight/SpotlightKnowledgeEvents/index.V2/journals"
BIG=2097152 # 2 MB, above the 1 MB thresholds used below

build_tree() {
  sudo -n rm -rf "$R" "$T/outside" 2>/dev/null || rm -rf "$R" "$T/outside"
  mkdir -p "$R/private/var/db/accessoryupdater/uarpd/assets/nested" \
    "$R/private/var/root/.Trash" \
    "$R/opt/homebrew/var/log" "$R/usr/local/var/log" \
    "$R/Users/alice/$JOURNALS/12/cs_pc_c" \
    "$R/Users/bob/$JOURNALS/7/cs_pc_c" \
    "$R/Users/carol/$JOURNALS" \
    "$R/Users/alice/Library/Caches/com.example.app-updater/pending" \
    "$R/Users/alice/Library/Caches/com.example.other" \
    "$T/outside/journal/cs_pc_c"
  random_file "$R/private/var/db/accessoryupdater/uarpd/assets/nested/firmware.bin" "$BIG"
  echo "x" > "$R/private/var/db/accessoryupdater/uarpd/assets/.hidden"
  random_file "$R/private/var/root/.Trash/old.dmg" "$BIG"
  echo "x" > "$R/private/var/root/.Trash/.DS_Store"
  random_file "$R/Users/alice/$JOURNALS/12/cs_pc_c/journal.1" "$BIG"
  echo "small" > "$R/Users/bob/$JOURNALS/7/cs_pc_c/journal.1"
  # carol's journal folder is a link that leads outside the Photos library
  random_file "$T/outside/journal/cs_pc_c/keep.me" "$BIG"
  ln -s "$T/outside/journal" "$R/Users/carol/$JOURNALS/9"
  random_file "$R/opt/homebrew/var/log/big.log" "$BIG"
  echo "small" > "$R/opt/homebrew/var/log/small.log"
  random_file "$R/usr/local/var/log/intel.log" "$BIG"
  # a *.log link that points at an unrelated file
  random_file "$T/outside/database.sqlite" "$BIG"
  ln -s "$T/outside/database.sqlite" "$R/opt/homebrew/var/log/trap.log"
  # a *.log hard link to an unrelated file: truncating it would empty that file too
  random_file "$T/outside/linked.bin" "$BIG"
  ln "$T/outside/linked.bin" "$R/opt/homebrew/var/log/linked.log"
  echo "old" > "$R/Users/alice/Library/Caches/com.example.app-updater/pending/old.zip"
  touch -t 202001010000 "$R/Users/alice/Library/Caches/com.example.app-updater/pending/old.zip"
  echo "new" > "$R/Users/alice/Library/Caches/com.example.app-updater/pending/new.zip"
  echo "old" > "$R/Users/alice/Library/Caches/com.example.other/old.bin"
  touch -t 202001010000 "$R/Users/alice/Library/Caches/com.example.other/old.bin"
}

guard() {
  MACTUNE_TEST_ROOT="$R" MACTUNE_UARPD_MAX_KB=1024 MACTUNE_PHOTOS_MAX_KB=1024 \
    MACTUNE_BREWLOG_MAX_BYTES=1048576 MACTUNE_ROOT_TRASH_MAX_KB=1024 "$BASH" "$SCRIPT" "$@"
}

echo "options that must never start a clean"
build_tree
STATE="$(tree_state "$T")"
guard --dryrun >/dev/null 2>&1
check "a misspelt flag exits 2" [ "$?" -eq 2 ]
refuses "--interval without --install" guard --interval 300
refuses "--dry-run together with --install" guard --dry-run --install
refuses "--install together with --uninstall" guard --install --uninstall
OUT="$(guard --install --interval 30 2>&1)"
has "an interval under 60 s is rejected" "$OUT" "60 or more"
OUT="$(guard --install --interval 99999999999999999999 2>&1)"
has "an interval too long to compare is rejected" "$OUT" "60 or more"
refuses "--interval with no value" guard --install --interval
refuses "a non-numeric threshold override" env MACTUNE_TEST_ROOT="$R" MACTUNE_UARPD_MAX_KB=lots "$BASH" "$SCRIPT" --dry-run
check "--help exits 0" guard --help
check "none of them changed a single file" [ "$STATE" = "$(tree_state "$T")" ]

echo "--print-plist"
PLIST_XML="$("$BASH" "$SCRIPT" --print-plist --interval 900)"
check "is a valid property list with the expected job" python3 -c '
import plistlib, sys
job = plistlib.loads(sys.argv[1].encode())
assert job == {"Label": "com.mactune.guard", "StartInterval": 900, "RunAtLoad": True, "Nice": 10,
               "ProgramArguments": ["/Library/PrivilegedHelperTools/mac-tune-guard"]}, job
' "$PLIST_XML"
has "defaults to every 600 s" "$("$BASH" "$SCRIPT" --print-plist)" "<integer>600</integer>"
if command -v plutil >/dev/null 2>&1; then
  check "passes plutil -lint" plutil -lint - <<< "$PLIST_XML"
fi

echo "--dry-run"
OUT="$(guard --dry-run 2>&1)"
RC=$?
check "exits 0" [ "$RC" -eq 0 ]
has "announces uarpd" "$OUT" "[dry-run] would clean uarpd ("
has "announces the Photos journal" "$OUT" "[dry-run] would clean photos_spotlight ("
has "announces the Apple Silicon Homebrew log" "$OUT" "[dry-run] would clean brewlog:big.log ("
has "announces the Intel Homebrew log" "$OUT" "[dry-run] would clean brewlog:intel.log ("
has "announces the updater cache" "$OUT" "[dry-run] would clean updater:com.example.app-updater (1 files)"
has "announces the root Trash" "$OUT" "[dry-run] would clean root_trash ("
has "ends with the summary line" "$OUT" "Would clean:"
lacks "leaves small logs alone" "$OUT" "small.log"
lacks "does not follow the log link" "$OUT" "trap.log"
has "says it leaves the hard-linked log alone" "$OUT" "leaving brewlog:linked.log alone"
check "changed nothing" [ "$STATE" = "$(tree_state "$T")" ]

echo "real run"
OUT="$(guard 2>&1)"
RC=$?
UARP="$R/private/var/db/accessoryupdater/uarpd/assets"
CACHE="$R/Users/alice/Library/Caches"
check "exits 0" [ "$RC" -eq 0 ]
has "reports what it cleaned" "$OUT" "Cleaned:"
lacks "reports no failure" "$OUT" "FAILED"
check "uarpd folder kept" [ -d "$UARP" ]
check "uarpd emptied, hidden files included" [ -z "$(ls -A "$UARP")" ]
check "oversized Photos journal removed" [ ! -e "$R/Users/alice/$JOURNALS/12/cs_pc_c" ]
check "its parent folder kept" [ -d "$R/Users/alice/$JOURNALS/12" ]
check "small Photos journal kept" [ -f "$R/Users/bob/$JOURNALS/7/cs_pc_c/journal.1" ]
check "journal behind a link left alone" [ -s "$T/outside/journal/cs_pc_c/keep.me" ]
check "big log truncated in place" [ -f "$R/opt/homebrew/var/log/big.log" -a ! -s "$R/opt/homebrew/var/log/big.log" ]
check "Intel log is now empty" [ ! -s "$R/usr/local/var/log/intel.log" ]
check "small log kept" [ -s "$R/opt/homebrew/var/log/small.log" ]
check "file behind the log link left alone" [ -s "$T/outside/database.sqlite" ]
check "file behind the hard link left alone" [ -s "$T/outside/linked.bin" ]
check "old updater file removed" [ ! -e "$CACHE/com.example.app-updater/pending/old.zip" ]
check "recent updater file kept" [ -f "$CACHE/com.example.app-updater/pending/new.zip" ]
check "other caches not touched" [ -f "$CACHE/com.example.other/old.bin" ]
check "root Trash folder kept" [ -d "$R/private/var/root/.Trash" ]
check "root Trash emptied, hidden files included" [ -z "$(ls -A "$R/private/var/root/.Trash")" ]

echo "second run"
OUT="$(guard 2>&1)"
has "has nothing left to do" "$OUT" " OK | Free:"

if [ "$(id -u)" -ne 0 ]; then
  echo "a clean that cannot finish"
  build_tree
  chmod 555 "$R/private/var/db/accessoryupdater/uarpd/assets/nested"
  OUT="$(guard 2>&1)"
  RC=$?
  check "exits 1" [ "$RC" -eq 1 ]
  check "uarpd is marked FAILED in the summary" grep -Eq 'uarpd\([0-9]+KB,FAILED\)' <<< "$OUT"
  check "the other targets are still cleaned" grep -Eq 'root_trash\([0-9]+KB\)' <<< "$OUT"
fi

if [ "$(id -u)" -ne 0 ] && sudo -n true 2>/dev/null; then
  echo "as root: user folders are cleaned with their owner's privileges"
  as_root() {
    sudo -n env MACTUNE_TEST_ROOT="$R" MACTUNE_UARPD_MAX_KB=1024 MACTUNE_PHOTOS_MAX_KB=1024 \
      MACTUNE_BREWLOG_MAX_BYTES=1048576 MACTUNE_ROOT_TRASH_MAX_KB=1024 "$BASH" "$SCRIPT"
  }
  build_tree
  LOGS="$R/opt/homebrew/var/log"
  CACHE="$R/Users/alice/Library/Caches/com.example.app-updater"
  sudo -n chown -R 0 "$R/private" "$R/usr/local/var/log"
  # a root-owned log in the user's log folder, and a hard link there to a root-owned file
  sudo -n cp "$LOGS/big.log" "$LOGS/rootowned.log"
  sudo -n cp "$LOGS/big.log" "$T/outside/rootfile.bin"
  ln "$T/outside/rootfile.bin" "$LOGS/planted.log" 2>/dev/null || sudo -n ln "$T/outside/rootfile.bin" "$LOGS/planted.log"
  OUT="$(as_root 2>&1)"
  RC=$?
  check "exits 0" [ "$RC" -eq 0 ]
  lacks "reports no failure" "$OUT" "FAILED"
  check "system-owned targets emptied by root" [ -z "$(sudo -n ls -A "$R/private/var/db/accessoryupdater/uarpd/assets" "$R/private/var/root/.Trash" | grep -v ':$')" ]
  check "the user's big log truncated" [ ! -s "$LOGS/big.log" ]
  check "the user's Photos journal removed" [ ! -e "$R/Users/alice/$JOURNALS/12/cs_pc_c" ]
  check "the user's old updater file removed" [ ! -e "$CACHE/pending/old.zip" ]
  check "root-owned log in a user folder left alone" [ -s "$LOGS/rootowned.log" ]
  check "log folder owned by root left alone, since cleaning it would need root" [ -s "$R/usr/local/var/log/intel.log" ]
  check "root-owned file behind a planted hard link left alone" [ -s "$T/outside/rootfile.bin" ]
  check "file behind the symlink left alone" [ -s "$T/outside/database.sqlite" ]

  # An old file the folder's owner cannot delete but root could: it must survive, which shows the
  # delete ran without root's privileges.
  sudo -n mkdir "$CACHE/locked"
  sudo -n sh -c 'echo old > "$1/locked/root-only.zip" && touch -t 202001010000 "$1/locked/root-only.zip"' sh "$CACHE"
  OUT="$(as_root 2>&1)"
  RC=$?
  check "a file only root could delete survives" sudo -n test -e "$CACHE/locked/root-only.zip"
  check "and, not being the owner's, is not counted as work left to do" [ "$RC" -eq 0 -a -z "$(grep updater: <<< "$OUT")" ]

  # The owner's own old file in a folder they cannot write to: counted, attempted as the owner, FAILED.
  sudo -n sh -c 'echo old > "$1/locked/mine.zip" && touch -t 202001010000 "$1/locked/mine.zip" && chown "$2" "$1/locked/mine.zip"' sh "$CACHE" "$(id -u)"
  OUT="$(as_root 2>&1)"
  RC=$?
  check "a delete the owner cannot do is FAILED with exit 1, which shows it ran without root" [ "$RC" -eq 1 -a -n "$(grep -E 'updater:com.example.app-updater\(1 files,FAILED\)' <<< "$OUT")" ]
  check "and the file is still there" sudo -n test -e "$CACHE/locked/mine.zip"
fi

finish
