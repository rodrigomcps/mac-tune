#!/usr/bin/env bash
# Verified cold-data archive offload with Spotlight-searchable plain-text index.
# Never deletes your source folder automatically — verifies integrity first.
set -euo pipefail
unset CDPATH

INDEX_DIR="${MACTUNE_INDEX_DIR:-$HOME/Documents}"

usage() {
  cat <<EOF
Usage:
  $(basename "$0") pack <source_dir> <dest_dir> [label]   Archive + verify + write Spotlight index
  $(basename "$0") search <query>                         Search all archive indexes in ${INDEX_DIR}
EOF
}

die() { echo "$(basename "$0"): $*" >&2; exit 1; }

# Nothing half-done keeps a final name. The archive and index are built in temporary files of their
# own, and whatever this run created is removed again unless the run reaches the end.
TMP_ARCH="" TMP_IDX="" TMP_NFC="" NEW_ARCH="" NEW_IDX="" DONE=0
cleanup() {
  local f
  for f in "$TMP_ARCH" "$TMP_IDX" "$TMP_NFC"; do [ -z "$f" ] || rm -f "$f"; done
  if [ "$DONE" -eq 0 ]; then
    for f in "$NEW_ARCH" "$NEW_IDX"; do [ -z "$f" ] || rm -f "$f"; done
  fi
}
trap cleanup EXIT

# Physical path of a directory. A relative name gets ./ first so one starting with - is not read as an option.
real_dir() {
  local d="$1"
  case "$d" in /*) ;; *) d="./$d" ;; esac
  (cd -P "$d" && pwd -P)
}

# Everything tar can store. Sockets are left out because both bsdtar and GNU tar skip them.
count_entries() { find "$1" ! -type s -print0 | tr -dc '\0' | wc -c | tr -d ' '; }

# publish TMP FINAL VAR: give TMP its final name without ever replacing a file that is already there.
# The name is first claimed with an empty file (noclobber fails if anything, even a dangling link, has
# it), and only then recorded in VAR for cleanup: a name this run did not create is never removed.
publish() {
  (set -o noclobber; : > "$2") 2>/dev/null || die "already exists: $2 (pick another label or move it first)."
  eval "$3=\$2"
  mv -f "$1" "$2"
}

# Reads the tar stream on stdin and compares every member with the source folder byte for byte, then
# checks that nothing in the source is missing from the archive. Prints the number of files compared.
read -r -d '' VERIFY_PY <<'PY' || true
import os, stat, sys, tarfile

parent, base = sys.argv[1], sys.argv[2]
problems, seen, compared, stamps = [], set(), 0, {}


def same_bytes(member_file, path):
    with open(path, "rb") as src:
        while True:
            a = member_file.read(1 << 20)
            if a != src.read(len(a) or 1):
                return False
            if not a:
                return True


with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tar:
    for m in tar:
        name = (m.name[2:] if m.name.startswith("./") else m.name).rstrip("/")
        path = os.path.join(parent, name)
        if os.path.basename(name).startswith("._") and not os.path.lexists(path):
            continue  # macOS metadata that bsdtar stores next to the file it belongs to
        seen.add(name)
        try:
            st = os.lstat(path)
        except OSError:
            problems.append("in the archive but no longer in the source: " + name)
            continue
        if m.isreg():
            compared += 1
            stamps[path] = (st.st_size, st.st_mtime_ns)
            if not stat.S_ISREG(st.st_mode) or st.st_size != m.size or not same_bytes(tar.extractfile(m), path):
                problems.append("differs from the source: " + name)
        elif m.issym():
            if not stat.S_ISLNK(st.st_mode) or os.readlink(path) != m.linkname:
                problems.append("link differs from the source: " + name)
        elif m.islnk():
            # a hard link carries no bytes of its own: it must still be the same file as its target
            target = os.path.join(parent, (m.linkname[2:] if m.linkname.startswith("./") else m.linkname))
            try:
                other = os.lstat(target)
            except OSError:
                other = None
            if other is None or not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != (other.st_dev, other.st_ino):
                problems.append("hard link differs from the source: " + name)
        elif m.isfifo() and not stat.S_ISFIFO(st.st_mode):
            problems.append("differs from the source: " + name)
        elif m.isdir() and not stat.S_ISDIR(st.st_mode):
            problems.append("differs from the source: " + name)

def unreadable(exc):
    problems.append("could not read this part of the source: " + str(exc.filename))


in_source = {base}
for folder, dirs, files in os.walk(os.path.join(parent, base), onerror=unreadable):
    in_source.update(os.path.relpath(os.path.join(folder, n), parent) for n in dirs + files)
for name in sorted(in_source - seen):
    if not stat.S_ISSOCK(os.lstat(os.path.join(parent, name)).st_mode):
        problems.append("in the source but not in the archive: " + name)

# a file that was written to after it had been compared
for path, stamp in stamps.items():
    try:
        st = os.lstat(path)
    except OSError:
        st = None
    if st is None or (st.st_size, st.st_mtime_ns) != stamp:
        problems.append("changed while the archive was being checked: " + os.path.relpath(path, parent))

for line in problems[:10]:
    print("  " + line, file=sys.stderr)
if len(problems) > 10:
    print("  ... and %d more" % (len(problems) - 10), file=sys.stderr)
print(compared)
sys.exit(1 if problems else 0)
PY

cmd_pack() {
  { [ $# -ge 2 ] && [ $# -le 3 ]; } || { usage >&2; exit 1; }
  local src="$1" dst="$2" made_dst=0 made_idx=0 label ext arch idx idx_dir parent base operand expected count compared sz_src sz_arc
  case "${src}${dst}${INDEX_DIR}" in
    *$'\n'*) die "folder names with a line break in them are not supported." ;;
  esac
  [ -d "$src" ] || die "source folder not found: $src"
  src="$(real_dir "$src")"
  [ "$src" != "/" ] || die "refusing to archive the whole disk."
  parent="$(dirname "$src")"
  base="$(basename "$src")"
  label="${3:-${base}-$(date +%Y-%m-%d)}"
  case "$label" in
    '' | */*) die "label must be a file name without slashes: $label" ;;
  esac

  [ -d "$dst" ] || { mkdir -p -- "$dst"; made_dst=1; }
  dst="$(real_dir "$dst")"
  [ -d "$INDEX_DIR" ] || { mkdir -p -- "$INDEX_DIR"; made_idx=1; }
  idx_dir="$(real_dir "$INDEX_DIR")"
  # A folder this run had to create is taken away again when the run is refused.
  refuse() {
    [ "$made_idx" -eq 0 ] || rmdir "$idx_dir" 2>/dev/null || true
    [ "$made_dst" -eq 0 ] || rmdir "$dst" 2>/dev/null || true
    die "$1"
  }
  case "${dst}/" in
    "${src}"/*) refuse "destination is inside the source folder, so the archive would try to swallow itself." ;;
  esac
  case "${idx_dir}/" in
    "${src}"/*) refuse "the index folder (${idx_dir}) is inside the source folder, so the index would be lost with it. Set MACTUNE_INDEX_DIR to a folder you are keeping." ;;
  esac

  if command -v zstd >/dev/null 2>&1; then ext="tar.zst"; else ext="tar.gz"; fi
  arch="${dst}/${label}.${ext}"
  idx="${idx_dir}/archive-index-${label}.txt"
  [ ! -e "$arch" ] && [ ! -L "$arch" ] || die "archive already exists: $arch (pick another label or move it first)."
  [ ! -e "$idx" ] && [ ! -L "$idx" ] || die "index already exists: $idx (pick another label or move it first)."

  # bsdtar reads an operand starting with @ as another archive, and one starting with - as an option.
  operand="$base"
  case "$base" in -* | @*) operand="./$base" ;; esac
  expected="$(count_entries "$src")"
  TMP_ARCH="$(mktemp "${dst}/.mactune.partial.XXXXXX")"
  TMP_IDX="$(mktemp "${idx_dir}/.mactune.partial.XXXXXX")"

  if [ "$ext" = "tar.zst" ]; then
    echo "Packing $src -> $arch (zstd)..."
    tar -C "$parent" -cf - "$operand" | zstd -T0 -3 -q -c > "$TMP_ARCH"
    echo "Verifying archive integrity..."
    zstd -t -q "$TMP_ARCH"
    zstd -dc "$TMP_ARCH" | tar -tf - > "$TMP_IDX"
  else
    echo "Packing $src -> $arch (gzip; install zstd for faster/smaller archives)..."
    tar -C "$parent" -czf "$TMP_ARCH" "$operand"
    echo "Verifying archive integrity..."
    gzip -t "$TMP_ARCH"
    tar -tzf "$TMP_ARCH" > "$TMP_IDX"
  fi

  # macOS tar lists accented names in decomposed form (a + combining accent). The index keeps them
  # composed, the way they are typed, so that `search` finds them. Other systems have no UTF-8-MAC.
  TMP_NFC="$(mktemp "${idx_dir}/.mactune.partial.XXXXXX")"
  if iconv -f UTF-8-MAC -t UTF-8 "$TMP_IDX" > "$TMP_NFC" 2>/dev/null; then
    mv -f "$TMP_NFC" "$TMP_IDX"
  else
    rm -f "$TMP_NFC"
  fi
  TMP_NFC=""

  count=$(wc -l < "$TMP_IDX" | tr -d ' ')
  [ "$count" -ge "$expected" ] \
    || die "verification failed: the archive lists ${count} entries but the source has ${expected}. Nothing was kept; check for unreadable files or a folder that changed while packing, then run again."

  compared=""
  if python3 -c 'import tarfile' >/dev/null 2>&1; then
    echo "Comparing every archived file with the source..."
    if [ "$ext" = "tar.zst" ]; then
      compared="$(zstd -dc "$TMP_ARCH" | python3 -c "$VERIFY_PY" "$parent" "$base")" \
        || die "verification failed: the archive does not match the source (see above). Nothing was kept; if the folder changed while packing, run again."
    else
      compared="$(gzip -dc "$TMP_ARCH" | python3 -c "$VERIFY_PY" "$parent" "$base")" \
        || die "verification failed: the archive does not match the source (see above). Nothing was kept; if the folder changed while packing, run again."
    fi
  fi

  chmod "$(printf '%o' $((0666 & ~$(umask))))" "$TMP_ARCH" "$TMP_IDX" 2>/dev/null || true
  publish "$TMP_ARCH" "$arch" NEW_ARCH
  TMP_ARCH=""
  publish "$TMP_IDX" "$idx" NEW_IDX
  TMP_IDX=""
  DONE=1

  sz_src="$(du -sh "$src" 2>/dev/null | awk '{print $1}')" || true
  sz_arc="$(du -sh "$arch" 2>/dev/null | awk '{print $1}')" || true
  if [ -n "$compared" ]; then
    echo "Verified OK: ${count} entries, ${compared} files identical to the source | ${sz_src:-?} -> ${sz_arc:-?}"
    echo "Compared: file contents, names and links. Extended attributes and resource forks are archived by tar but not compared."
  else
    echo "Archive OK: ${count} entries, integrity and entry count checked | ${sz_src:-?} -> ${sz_arc:-?}"
    echo "python3 is not available, so file contents were NOT compared with the source."
  fi
  echo "Spotlight index: ${idx}"
  printf 'Source was NOT deleted. Once satisfied, remove it manually: rm -rf -- %q\n' "$src"
}

cmd_search() {
  [ $# -eq 1 ] && [ -n "$1" ] || { usage >&2; exit 1; }
  local q="$1" rc shown
  shopt -s nullglob
  local files=("${INDEX_DIR}"/archive-index-*.txt)
  [ "${#files[@]}" -gt 0 ] || die "no archive indexes found in ${INDEX_DIR}"
  # awk reads every line, so grep never gets cut off mid-write and a long result is not reported as "no matches".
  set +e
  grep -inH -e "$q" -- "${files[@]}" | awk '
    NR <= 50 { print }
    END { if (NR > 50) print "... " (NR - 50) " more matches not shown" }'
  rc="${PIPESTATUS[0]}" shown="${PIPESTATUS[1]}"
  set -e
  [ "$shown" -eq 0 ] || die "could not print the results."
  case "$rc" in
    0) ;;
    1) echo "No matches for: $q" ;;
    *) die "grep could not run this search (see the message above)." ;;
  esac
}

case "${1:-}" in
  pack)   shift; cmd_pack "$@" ;;
  search) shift; cmd_search "$@" ;;
  -h | --help) usage ;;
  *)      usage >&2; exit 1 ;;
esac
