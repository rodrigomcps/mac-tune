#!/usr/bin/env bash
# Verified cold-data archive offload with Spotlight-searchable plain-text index.
# Never deletes your source folder automatically — verifies integrity first.
set -euo pipefail

INDEX_DIR="${MACTUNE_INDEX_DIR:-$HOME/Documents}"

usage() {
  cat <<EOF
Usage:
  $(basename "$0") pack <source_dir> <dest_dir> [label]   Archive + verify + write Spotlight index
  $(basename "$0") search <query>                         Search all archive indexes in ${INDEX_DIR}
EOF
}

cmd_pack() {
  local src="${1:?Missing source_dir}" dst="${2:?Missing dest_dir}"
  local label="${3:-$(basename "$src")-$(date +%Y-%m-%d)}"
  [ -d "$src" ] || { echo "Source not found: $src"; exit 1; }
  mkdir -p "$dst" "$INDEX_DIR"

  local idx="${INDEX_DIR}/archive-index-${label}.txt"
  local parent base arch
  parent="$(cd "$(dirname "$src")" && pwd)"
  base="$(basename "$src")"

  if command -v zstd >/dev/null 2>&1; then
    arch="${dst}/${label}.tar.zst"
    echo "Packing $src -> $arch (zstd)..."
    tar -C "$parent" -cf - "$base" | zstd -T0 -3 -q -o "$arch"
    echo "Verifying archive integrity..."
    zstd -t -q "$arch"
    zstd -dc -q "$arch" | tar -tf - > "$idx"
  else
    arch="${dst}/${label}.tar.gz"
    echo "Packing $src -> $arch (gzip; install zstd for faster/smaller archives)..."
    tar -C "$parent" -czf "$arch" "$base"
    echo "Verifying archive integrity..."
    gzip -t "$arch"
    tar -tzf "$arch" > "$idx"
  fi

  local count sz_src sz_arc
  count=$(wc -l < "$idx" | tr -d ' ')
  sz_src=$(du -sh "$src" | awk '{print $1}')
  sz_arc=$(du -sh "$arch" | awk '{print $1}')
  echo "Verified OK: ${count} entries | ${sz_src} -> ${sz_arc}"
  echo "Spotlight index: ${idx}"
  echo "Source was NOT deleted. Once satisfied, remove it manually: rm -rf \"$src\""
}

cmd_search() {
  local q="${1:?Missing search query}"
  shopt -s nullglob
  local files=("${INDEX_DIR}"/archive-index-*.txt)
  [ "${#files[@]}" -gt 0 ] || { echo "No archive indexes found in ${INDEX_DIR}"; exit 1; }
  grep -inH "$q" "${files[@]}" | head -n 50 || echo "No matches for: $q"
}

case "${1:-}" in
  pack)   shift; cmd_pack "$@" ;;
  search) shift; cmd_search "$@" ;;
  *)      usage; exit 1 ;;
esac
