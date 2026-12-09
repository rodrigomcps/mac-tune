# Minimal assertions shared by the shell tests. Sourced, not executed.
# shellcheck shell=bash
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); printf '  ok    %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); printf '  FAIL  %s\n' "$1"; }

# check NAME CMD...: passes when CMD succeeds.
check() {
  local name="$1"
  shift
  if "$@" >/dev/null 2>&1; then ok "$name"; else fail "$name"; fi
}

# refuses NAME CMD...: passes when CMD exits non-zero.
refuses() {
  local name="$1"
  shift
  if "$@" >/dev/null 2>&1; then fail "$name"; else ok "$name"; fi
}

# has NAME HAYSTACK NEEDLE: passes when NEEDLE is a substring of HAYSTACK.
has() {
  case "$2" in
    *"$3"*) ok "$1" ;;
    *) fail "$1 (missing: $3)" ;;
  esac
}

# lacks NAME HAYSTACK NEEDLE: passes when NEEDLE is not in HAYSTACK.
lacks() {
  case "$2" in
    *"$3"*) fail "$1 (unexpected: $3)" ;;
    *) ok "$1" ;;
  esac
}

# A fingerprint of every path, type, size and content under DIR, to prove a tree did not change.
tree_state() {
  (cd "$1" && find . -print0 | LC_ALL=C sort -z | xargs -0 ls -ld 2>/dev/null | awk '{print $1, $5, $NF}' \
    && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 cksum 2>/dev/null)
}

random_file() { head -c "$2" /dev/urandom > "$1"; }

# same_tree A B: both have the same number of entries and every file in A has the same bytes in B.
# Names are looked up, not compared, because macOS tar restores accented names in another Unicode form.
same_tree() {
  local f
  [ "$(find "$1" | wc -l | tr -d ' ')" -eq "$(find "$2" | wc -l | tr -d ' ')" ] || return 1
  (cd "$1" && find . -type f -print0) | while IFS= read -r -d '' f; do
    cmp -s "$1/$f" "$2/$f" || exit 1
  done
}

finish() {
  echo "  ${PASS} passed, ${FAIL} failed"
  [ "$FAIL" -eq 0 ]
}
