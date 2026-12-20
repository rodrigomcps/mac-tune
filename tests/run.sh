#!/usr/bin/env bash
# Runs every check in one go: syntax, unit tests, script tests, asset sync, docs checks, and ShellCheck.
# The default run writes only to temporary folders, on macOS or Linux.
# --live adds a smoke run of the real CLI and scripts on this Mac; it deletes nothing.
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
  for f in bin/mac-tune scripts/*.sh tests/*.sh tests/stubs/*; do
    [ -f "$f" ] || continue
    "$BASH" -n "$f" || return 1
  done
  python3 -c 'import ast, sys; [ast.parse(open(p, encoding="utf-8").read(), p) for p in sys.argv[1:]]' \
    scripts/benchmark.py scripts/power.py tools/build_assets.py tests/test_benchmark.py tests/test_power.py
}

live() {
  local out
  out="$(mktemp -d)" || return 1
  "$BASH" bin/mac-tune doctor --json > "$out/doctor.json" || { rm -rf "$out"; return 1; }
  python3 -c 'import json, sys; json.load(open(sys.argv[1]))' "$out/doctor.json" || { rm -rf "$out"; return 1; }
  "$BASH" bin/mac-tune battery --json > "$out/battery.json" || { rm -rf "$out"; return 1; }
  python3 -c 'import json, sys; json.load(open(sys.argv[1]))' "$out/battery.json" || { rm -rf "$out"; return 1; }
  "$BASH" bin/mac-tune audit --fast > "$out/audit.txt" || { rm -rf "$out"; return 1; }
  grep -q "Full Disk Access:" "$out/audit.txt" || { rm -rf "$out"; return 1; }
  grep -q "=== MEMORY, SWAP & BACKGROUND LOAD ===" "$out/audit.txt" || { rm -rf "$out"; return 1; }
  "$BASH" bin/mac-tune audit --fast --json > "$out/audit.json" || { rm -rf "$out"; return 1; }
  python3 -c 'import json, sys; json.load(open(sys.argv[1]))' "$out/audit.json" || { rm -rf "$out"; return 1; }
  "$BASH" bin/mac-tune guard --dry-run || { rm -rf "$out"; return 1; }
  python3 -B scripts/benchmark.py --size-mb 8 --out "$out/bench.json" || { rm -rf "$out"; return 1; }
  python3 -c 'import json, sys; d=json.load(open(sys.argv[1])); assert d.get("schema_version") == 2 and "power" in d' "$out/bench.json" \
    || { rm -rf "$out"; return 1; }
  # on a real Mac the write must have used F_FULLFSYNC and the read must have bypassed the cache
  "$BASH" bin/mac-tune compare "$out/bench.json" "$out/bench.json" > "$out/compare.txt" || { rm -rf "$out"; return 1; }
  cat "$out/compare.txt"
  "$BASH" bin/mac-tune check --since "$out/bench.json" --out "$out/check" || { rm -rf "$out"; return 1; }
  test -s "$out/check/share.svg" && test -s "$out/check/report.html" || { rm -rf "$out"; return 1; }
  grep -q "SSD Seq Write (F_FULLFSYNC)" "$out/compare.txt" && grep -q "SSD Seq Read (uncached)" "$out/compare.txt" \
    || { rm -rf "$out"; return 1; }
  rm -rf "$out"
}

step "syntax" syntax
step "python unit tests" python3 -B -m unittest discover -s tests -p "test_*.py"
step "audit.sh" "$BASH" tests/test_audit.sh
step "bin/mac-tune CLI" "$BASH" tests/test_cli.sh
step "battery --apply-safe / --undo" "$BASH" tests/test_battery_apply.sh
step "archive-offload.sh" "$BASH" tests/test_archive.sh
step "guard.sh" "$BASH" tests/test_guard.sh
step "generated SVG assets" "$BASH" tests/test_assets.sh
step "docs & honesty checks" "$BASH" tests/test_docs.sh
if command -v shellcheck >/dev/null 2>&1; then
  step "shellcheck" shellcheck -x -S warning bin/mac-tune scripts/*.sh tests/*.sh tests/stubs/*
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
