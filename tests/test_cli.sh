#!/usr/bin/env bash
# Tests bin/mac-tune: dispatch, help, exit codes, doctor --json, and symlink resolution (Homebrew layout).
# Runs on macOS and Linux with the stubs in tests/stubs and writes only to a temporary folder.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
# shellcheck source=tests/lib.sh
. tests/lib.sh

REPO="$PWD"
CLI="$REPO/bin/mac-tune"
VER="$(head -n 1 VERSION)"
T="$(mktemp -d)" || exit 1
trap 'rm -rf "$T"' EXIT
export PATH="$REPO/tests/stubs:$PATH"
export MACTUNE_TEST_ROOT="$T/root"
mkdir -p "$MACTUNE_TEST_ROOT" "$T/home"
export HOME="$T/home"

echo "version and help"
check "bin/mac-tune is executable" [ -x "$CLI" ]
check "--version matches VERSION" [ "$("$CLI" --version)" = "mac-tune $VER" ]
check "-v matches VERSION" [ "$("$CLI" -v)" = "mac-tune $VER" ]
for h in "" help --help -h; do
  # shellcheck disable=SC2086 # empty $h means no argument at all
  OUT="$("$CLI" $h 2>&1)"
  check "mac-tune ${h:-(no args)} exits 0" [ $? -eq 0 ]
  has "mac-tune ${h:-(no args)} shows usage" "$OUT" "Usage: mac-tune"
done
check "help is 13 lines" [ "$("$CLI" help | wc -l | tr -d ' ')" -eq 13 ]
HELP="$("$CLI" help)"
for c in check audit battery benchmark compare guard archive doctor report --version; do
  has "help lists $c" "$HELP" "$c"
done

echo "unknown input"
ERR="$("$CLI" frobnicate 2>&1 >/dev/null)"
"$CLI" frobnicate > /dev/null 2>&1
check "unknown subcommand exits 2" [ $? -eq 2 ]
has "unknown subcommand says so on stderr" "$ERR" "unknown command: frobnicate"
check "unknown subcommand prints nothing on stdout" [ -z "$("$CLI" frobnicate 2>/dev/null)" ]
"$CLI" help frobnicate > /dev/null 2>&1
check "help for an unknown command exits 2" [ $? -eq 2 ]
"$CLI" doctor --bogus > /dev/null 2>&1
check "doctor with an unknown flag exits 2" [ $? -eq 2 ]
"$CLI" audit --bogus > /dev/null 2>&1
check "audit with an unknown flag exits 2" [ $? -eq 2 ]

echo "subcommand help"
for c in check audit guard archive compare doctor report; do
  check "mac-tune $c --help exits 0" "$CLI" "$c" --help
  check "mac-tune help $c exits 0" "$CLI" help "$c"
done
has "compare --help shows its usage" "$("$CLI" compare --help)" "mac-tune compare BEFORE.json AFTER.json"
has "compare -h works after arguments" "$("$CLI" compare a.json -h)" "mac-tune compare"
"$CLI" compare only-one.json > /dev/null 2>&1
check "compare with one file exits 2" [ $? -eq 2 ]
if command -v python3 >/dev/null 2>&1; then
  check "benchmark --help exits 0" "$CLI" benchmark --help
  CASE="$REPO/benchmarks/case-study-m4-air.json"
  if python3 -B scripts/benchmark.py --compare "$CASE" "$CASE" > "$T/direct" 2>&1; then
    "$CLI" compare "$CASE" "$CASE" > "$T/via" 2>&1
    check "compare output equals benchmark.py --compare" cmp -s "$T/direct" "$T/via"
  fi
  if [ -f scripts/power.py ]; then
    check "battery --help exits 0" "$CLI" battery --help
    check "power --help exits 0" "$CLI" power --help
  else
    "$CLI" battery > /dev/null 2>&1
    check "battery without power.py fails cleanly (exit 1)" [ $? -eq 1 ]
  fi
fi

echo "doctor"
DOC="$("$CLI" doctor)"
has "doctor shows macOS from sw_vers" "$DOC" "27.0.1 (26A434)"
has "doctor shows SIP from csrutil" "$DOC" "enabled"
has "doctor shows FDA" "$DOC" "full_disk_access"
has "doctor shows guard state" "$DOC" "not installed"
if command -v python3 >/dev/null 2>&1; then
  "$CLI" doctor --json > "$T/doctor.json"
  check "doctor --json exits 0" [ $? -eq 0 ]
  check "doctor --json is valid JSON" python3 -m json.tool "$T/doctor.json"
  check "doctor --json has the expected fields" python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
assert d["mac_tune_version"] == sys.argv[2], d
assert d["full_disk_access"] is False and d["sip"] == "enabled"
for k in ("macos", "arch", "python3", "zstd", "homebrew_prefix", "battery", "guard"):
    assert k in d, k' "$T/doctor.json" "$VER"
  MACTUNE_FAKE_FDA=1 "$CLI" doctor --json > "$T/doctor-fda.json"
  check "doctor --json reports fake FDA" python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["full_disk_access"] is True' "$T/doctor-fda.json"
fi
mkdir -p "$MACTUNE_TEST_ROOT/Library/PrivilegedHelperTools"
cp scripts/guard.sh "$MACTUNE_TEST_ROOT/Library/PrivilegedHelperTools/mac-tune-guard"
has "doctor: installed guard matches" "$("$CLI" doctor)" "installed, matches mac-tune $VER"
echo "# older build" >> "$MACTUNE_TEST_ROOT/Library/PrivilegedHelperTools/mac-tune-guard"
has "doctor: installed guard version mismatch is flagged" "$("$CLI" doctor)" "installed, differs from mac-tune $VER"
rm -rf "$MACTUNE_TEST_ROOT/Library"

echo "report"
REP="$("$CLI" report --fast 2>&1)"
check "report --fast exits 0" "$CLI" report --fast
has "report is Markdown" "$REP" "## mac-tune report"
has "report has the doctor section" "$REP" "### doctor"
has "report has the audit section" "$REP" "mac-tune audit · read-only"
lacks "report hides the home folder path" "$REP" "$HOME"

echo "symlinks"
# A multi-hop chain: absolute -> relative -> relative -> the real file.
mkdir -p "$T/a" "$T/b" "$T/c"
ln -s "$CLI" "$T/c/hop3"
ln -s ../c/hop3 "$T/b/hop2"
ln -s "$T/b/hop2" "$T/a/mac-tune"
check "runs through a 3-hop symlink chain" [ "$("$T/a/mac-tune" --version)" = "mac-tune $VER" ]
check "audit --help through the chain" "$T/a/mac-tune" audit --help
# Homebrew layout: prefix/bin/mac-tune -> ../Cellar/mac-tune/V/libexec/bin/mac-tune
CELLAR="$T/brew/Cellar/mac-tune/$VER/libexec"
mkdir -p "$CELLAR" "$T/brew/bin"
cp -R bin scripts VERSION "$CELLAR/"
ln -s "../Cellar/mac-tune/$VER/libexec/bin/mac-tune" "$T/brew/bin/mac-tune"
check "Homebrew layout: --version" [ "$("$T/brew/bin/mac-tune" --version)" = "mac-tune $VER" ]
check "Homebrew layout: guard --help" "$T/brew/bin/mac-tune" guard --help
check "Homebrew layout: archive --help" "$T/brew/bin/mac-tune" archive --help
has "Homebrew layout: doctor reports the libexec folder" "$("$T/brew/bin/mac-tune" doctor)" "Cellar/mac-tune/$VER/libexec"
(cd "$T/brew/bin" && ./mac-tune --version > /dev/null)
check "relative invocation from the symlink folder" [ $? -eq 0 ]

echo "formula template"
F="packaging/homebrew/mac-tune.rb.tmpl"
check "formula template exists" [ -f "$F" ]
for s in __VERSION__ __SHA256__ 'libexec.install "bin", "scripts", "benchmarks", "VERSION", "AGENTS.md", "SKILL.md"' 'bin.install_symlink libexec/"bin/mac-tune"'; do
  check "formula template has $s" grep -qF "$s" "$F"
done

echo "bash 3.2 hygiene"
for f in bin/mac-tune scripts/audit.sh tests/stubs/*; do
  check "$f avoids bash 4+ features" sh -c '! grep -nE "declare -A|mapfile|readarray|\\$\\{[A-Za-z_]+,,\\}|\\$\\{[A-Za-z_]+\\^\\^\\}|\\|&" "$1"' _ "$f"
done

finish
