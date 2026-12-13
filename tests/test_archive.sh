#!/usr/bin/env bash
# Round-trip and refusal tests for scripts/archive-offload.sh.
# Runs on macOS and Linux and only ever writes inside its own temporary folder.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tests/lib.sh
. "$HERE/lib.sh"
SCRIPT="$HERE/../scripts/archive-offload.sh"
# The cleanup below removes $T, so it is only set up once mktemp has really made a folder of our own.
T="$(mktemp -d)" && [ -n "$T" ] && [ -d "$T" ] || { echo "could not create a temporary folder" >&2; exit 1; }
T="$(cd "$T" && pwd -P)" || exit 1
trap 'chmod -R u+rwx "$T" 2>/dev/null; rm -rf "$T"' EXIT
export MACTUNE_INDEX_DIR="$T/index"

extract() { # extract ARCHIVE INTO
  mkdir -p "$2"
  case "$1" in
    *.tar.zst) zstd -dc "$1" | tar -xf - -C "$2" ;;
    *) tar -xzf "$1" -C "$2" ;;
  esac
}

make_source() {
  mkdir -p "$1/sub/deep" "$1/.hidden dir"
  echo "alpha" > "$1/a.txt"
  echo "accented" > "$1/sub/ação é útil.txt"
  echo "bravo" > "$1/sub/invoice 2022.pdf"
  echo "charlie" > "$1/sub/deep/c.bin"
  echo "delta" > "$1/.hidden dir/.dotfile"
  ln -s a.txt "$1/link-to-a"
}

# A PATH with only the listed tools, to run the script as if the others were not installed.
tools_dir() { # tools_dir NAME TOOL...
  local dir="$T/$1" tool
  shift
  mkdir -p "$dir"
  for tool in "$@"; do ln -s "$(command -v "$tool")" "$dir/$tool"; done
  echo "$dir"
}
BASE_TOOLS="bash tar gzip find tr wc du awk date dirname basename mkdir mv rm rmdir cat grep mktemp chmod"

# A tar that does MACTUNE_TEST_AFTER_PACK once it has written the archive: the folder changes mid-run.
REAL_TAR="$(command -v tar)"
mkdir -p "$T/faketar"
cat > "$T/faketar/tar" <<EOF
#!/usr/bin/env bash
"$REAL_TAR" "\$@"
rc=\$?
case " \$* " in *" -cf "* | *" -czf "*) eval "\$MACTUNE_TEST_AFTER_PACK" ;; esac
exit \$rc
EOF
chmod +x "$T/faketar/tar"

echo "pack: round trip"
SRC="$T/old stuff"
make_source "$SRC"
BEFORE="$(tree_state "$SRC")"
OUT="$("$BASH" "$SCRIPT" pack "$SRC" "$T/dest" round 2>&1)"
RC=$?
ARCH="$(find "$T/dest" -name 'round.tar.*')"
IDX="$T/index/archive-index-round.txt"
check "exits 0" [ "$RC" -eq 0 ]
check "archive and index exist" [ -f "$ARCH" -a -f "$IDX" ]
has "reports entries and files compared with the source" "$OUT" "Verified OK: 10 entries, 5 files identical to the source"
has "says the source was kept" "$OUT" "Source was NOT deleted"
check "index lists every entry" [ "$(wc -l < "$IDX" | tr -d ' ')" -eq 10 ]
check "no temporary files left" [ -z "$(find "$T" -name '*.partial*')" ]
check "source untouched" [ "$BEFORE" = "$(tree_state "$SRC")" ]
extract "$ARCH" "$T/restored"
check "restored copy is identical to the source" same_tree "$SRC" "$T/restored/old stuff"

echo "pack: refuses instead of overwriting or guessing"
SUM="$(cksum < "$ARCH")"
refuses "same label twice" "$BASH" "$SCRIPT" pack "$SRC" "$T/dest" round
check "existing archive left as it was" [ "$SUM" = "$(cksum < "$ARCH")" ]
refuses "destination inside the source" "$BASH" "$SCRIPT" pack "$SRC" "$SRC/backup" inside
check "nothing created inside the source" [ ! -e "$SRC/backup" ]
OUT="$(MACTUNE_INDEX_DIR="$SRC/newidx" "$BASH" "$SCRIPT" pack "$SRC" "$T/newdest" idxin 2>&1)"
has "index folder inside the source" "$OUT" "is inside the source folder"
check "and the folders that run created are gone again" [ ! -e "$SRC/newidx" -a ! -e "$T/newdest" ]
refuses "a folder name with a line break" "$BASH" "$SCRIPT" pack "$SRC
" "$T/dest" nl
refuses "missing source" "$BASH" "$SCRIPT" pack "$T/nope" "$T/dest" nope
refuses "label with a slash" "$BASH" "$SCRIPT" pack "$SRC" "$T/dest" "a/b"
refuses "no arguments" "$BASH" "$SCRIPT" pack
refuses "unknown command" "$BASH" "$SCRIPT" explode

echo "pack: a folder that changes while it is being packed"
LIVE="$T/live"
make_source "$LIVE"
export MACTUNE_TEST_AFTER_PACK="echo changed >> '$LIVE/sub/deep/c.bin'"
OUT="$(PATH="$T/faketar:$PATH" "$BASH" "$SCRIPT" pack "$LIVE" "$T/dest" live1 2>&1)"
RC=$?
check "a file edited mid-run fails the pack" [ "$RC" -ne 0 ]
has "and names the file" "$OUT" "differs from the source: live/sub/deep/c.bin"
export MACTUNE_TEST_AFTER_PACK="echo new > '$LIVE/sub/late.txt'"
OUT="$(PATH="$T/faketar:$PATH" "$BASH" "$SCRIPT" pack "$LIVE" "$T/dest" live2 2>&1)"
has "a file added mid-run is caught" "$OUT" "in the source but not in the archive: live/sub/late.txt"
ln "$LIVE/a.txt" "$LIVE/hardlink-to-a"
rm -f "$LIVE/sub/late.txt"
export MACTUNE_TEST_AFTER_PACK="rm '$LIVE/hardlink-to-a' && echo other > '$LIVE/hardlink-to-a'"
OUT="$(PATH="$T/faketar:$PATH" "$BASH" "$SCRIPT" pack "$LIVE" "$T/dest" live3 2>&1)"
has "a hard link replaced mid-run is caught" "$OUT" "differs from the source: live/"
check "none of the three runs kept an archive or an index" [ -z "$(find "$T/dest" "$T/index" -name '*live*')" ]

echo "pack: another run takes the same label first"
export MACTUNE_TEST_AFTER_PACK="echo theirs > '$T/dest/race.tar.zst'; echo theirs > '$T/dest/race.tar.gz'"
refuses "the run that loses is refused" env PATH="$T/faketar:$PATH" "$BASH" "$SCRIPT" pack "$SRC" "$T/dest" race
unset MACTUNE_TEST_AFTER_PACK
check "and leaves the other run's archive alone" [ "$(cat "$T/dest/race.tar.zst")" = "theirs" -a "$(cat "$T/dest/race.tar.gz")" = "theirs" ]
check "without leaving an index or temporary file" [ -z "$(find "$T/dest" "$T/index" -name '*.partial*' -o -name 'archive-index-race*')" ]
rm -f "$T/dest/race.tar.zst" "$T/dest/race.tar.gz"

echo "pack: folder names that tar or the shell could misread"
mkdir -p "$T/odd/-dash dir" "$T/odd/@at dir" "$T/odd/.hidden"
echo "x" > "$T/odd/-dash dir/file"
echo "y" > "$T/odd/@at dir/file"
echo "z" > "$T/odd/.hidden/file"
check "relative name starting with a dash" "$BASH" -c 'cd "$1" && "$BASH" "$2" pack "-dash dir" "$3" dash' _ "$T/odd" "$SCRIPT" "$T/dest"
check "name starting with @" "$BASH" "$SCRIPT" pack "$T/odd/@at dir" "$T/dest" at
check "hidden folder with its default label" "$BASH" "$SCRIPT" pack "$T/odd/.hidden" "$T/dest"
check "all three indexes were written" [ "$(find "$T/index" -name 'archive-index-dash.txt' -o -name 'archive-index-at.txt' -o -name 'archive-index-.hidden-*' | wc -l | tr -d ' ')" -eq 3 ]

echo "pack: without zstd, and without python3"
# shellcheck disable=SC2086
OUT="$(PATH="$(tools_dir bin-gz $BASE_TOOLS python3)" "$BASH" "$SCRIPT" pack "$SRC" "$T/dest" gz 2>&1)"
has "gzip run verified against the source" "$OUT" "Verified OK: 10 entries, 5 files identical to the source"
extract "$T/dest/gz.tar.gz" "$T/restored-gz"
check "gzip copy is identical to the source" same_tree "$SRC" "$T/restored-gz/old stuff"
# shellcheck disable=SC2086
OUT="$(PATH="$(tools_dir bin-nopy $BASE_TOOLS)" "$BASH" "$SCRIPT" pack "$SRC" "$T/dest" nopy 2>&1)"
has "without python3 it says the contents were not compared" "$OUT" "file contents were NOT compared"
lacks "and does not call that run verified" "$OUT" "Verified OK"

if [ "$(id -u)" -ne 0 ]; then
  echo "pack: a failed run leaves nothing behind"
  BAD="$T/unreadable"
  make_source "$BAD"
  chmod 000 "$BAD/sub/deep/c.bin"
  refuses "unreadable file fails the run" "$BASH" "$SCRIPT" pack "$BAD" "$T/dest" bad
  check "no archive, index or temporary file kept" [ -z "$(find "$T/dest" "$T/index" -name '*bad*' -o -name '*.partial*')" ]
fi

echo "search"
has "finds a file by name, ignoring case" "$("$BASH" "$SCRIPT" search "INVOICE" 2>&1)" "invoice 2022.pdf"
has "finds an accented name as typed" "$("$BASH" "$SCRIPT" search "ação" 2>&1)" "ação é útil.txt"
has "says so when nothing matches" "$("$BASH" "$SCRIPT" search "zzz-not-there" 2>&1)" "No matches for: zzz-not-there"
has "accepts a query starting with a dash" "$("$BASH" "$SCRIPT" search "-dash" 2>&1)" "-dash dir/file"
# enough matches to overflow a pipe buffer, which is what made the old grep | head report "No matches"
awk 'BEGIN { for (i = 0; i < 20000; i++) print "bulk/a-long-enough-name-to-fill-the-pipe-buffer-match-" i ".txt" }' \
  > "$T/index/archive-index-bulk.txt"
OUT="$("$BASH" "$SCRIPT" search "buffer-match-" 2>&1)"
check "shows at most 50 matches" [ "$(grep -c 'buffer-match-' <<< "$OUT")" -eq 50 ]
has "counts the matches it did not show" "$OUT" "19950 more matches not shown"
lacks "a long result is not reported as no matches" "$OUT" "No matches for"
OUT="$("$BASH" "$SCRIPT" search "[unclosed" 2>&1)"
check "an invalid pattern is an error" [ "$?" -ne 0 ]
lacks "and is not reported as no matches" "$OUT" "No matches"
refuses "empty query" "$BASH" "$SCRIPT" search ""
refuses "search with no indexes" env MACTUNE_INDEX_DIR="$T/empty" "$BASH" "$SCRIPT" search x

finish
