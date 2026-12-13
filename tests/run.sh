#!/usr/bin/env bash
# Runs every check in one go: syntax, unit tests, script tests, and ShellCheck when it is installed.
# The default run writes only to temporary folders, on macOS or Linux.
# --live adds a smoke run of the real scripts on this Mac: audit.sh, guard.sh --dry-run and a small
# benchmark. It deletes nothing; the benchmark writes and removes its own temporary files.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

LIVE=0
case "${1:-}" in
  "") ;;
  --live) LIVE=1 ;;
  *) echo "Usage: bash tests/run.sh [--live]" >&2; exit 2 ;;
esac

RC=0
step() {
  echo
  echo "== $1"
  shift
  if ! "$@"; then
    echo "== FAILED"
    RC=1
  fi
}

syntax() {
  local f
  for f in scripts/*.sh tests/*.sh; do "$BASH" -n "$f" || return 1; done
  python3 -c 'import ast, sys; [ast.parse(open(p, encoding="utf-8").read(), p) for p in sys.argv[1:]]' \
    scripts/benchmark.py tests/test_benchmark.py
}

live() {
  local out
  out="$(mktemp -d)" || return 1
  "$BASH" scripts/audit.sh > "$out/audit.txt" || { rm -rf "$out"; return 1; }
  grep -q "=== MEMORY, SWAP & BACKGROUND LOAD ===" "$out/audit.txt" || { rm -rf "$out"; return 1; }
  "$BASH" scripts/guard.sh --dry-run || { rm -rf "$out"; return 1; }
  python3 -B scripts/benchmark.py --size-mb 8 --out "$out/bench.json" || { rm -rf "$out"; return 1; }
  # on a real Mac the write must have used F_FULLFSYNC and the read must have bypassed the cache
  python3 -B scripts/benchmark.py --compare "$out/bench.json" "$out/bench.json" > "$out/compare.txt" || { rm -rf "$out"; return 1; }
  cat "$out/compare.txt"
  grep -q "SSD Seq Write (F_FULLFSYNC)" "$out/compare.txt" && grep -q "SSD Seq Read (uncached)" "$out/compare.txt" \
    || { rm -rf "$out"; return 1; }
  rm -rf "$out"
}

step "syntax" syntax
step "benchmark.py" python3 -B -m unittest discover -s tests -p "test_*.py"
step "archive-offload.sh" "$BASH" tests/test_archive.sh
step "guard.sh" "$BASH" tests/test_guard.sh
if command -v shellcheck >/dev/null 2>&1; then
  step "shellcheck" shellcheck -x -S warning scripts/*.sh tests/*.sh
else
  echo
  echo "== shellcheck not installed, skipped (brew install shellcheck)"
fi
if [ "$LIVE" -eq 1 ]; then
  if [ "$(uname -s)" = "Darwin" ]; then
    step "live smoke run on this Mac" live
  else
    echo
    echo "== --live needs macOS, skipped"
  fi
fi

echo
if [ "$RC" -eq 0 ]; then echo "All checks passed."; else echo "Some checks failed."; fi
exit "$RC"
