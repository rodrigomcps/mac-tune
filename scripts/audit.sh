#!/usr/bin/env bash
# Read-only macOS storage, memory, and runaway-leak diagnostic audit (Intel & Apple Silicon).
set -uo pipefail

[ "$(uname -s)" = "Darwin" ] || { echo "audit.sh must run on macOS."; exit 1; }

sec() { printf "\n=== %s ===\n" "$1"; }
sz()  { [ -e "$1" ] && du -sh "$1" 2>/dev/null; }

sec "SYSTEM"
printf "macOS %s (%s) | %s | %s | RAM %s GB\n" \
  "$(sw_vers -productVersion)" "$(sw_vers -buildVersion)" "$(uname -m)" \
  "$(sysctl -n machdep.cpu.brand_string 2>/dev/null || sysctl -n hw.model)" \
  "$(( $(sysctl -n hw.memsize) / 1073741824 ))"
uptime

sec "STORAGE & APFS"
DATA_VOL="/System/Volumes/Data"; [ -d "$DATA_VOL" ] || DATA_VOL="/"
df -h "$DATA_VOL"
diskutil info "$DATA_VOL" | grep -E "Container (Total|Free) Space|Volume Free Space|FileVault" || true
SNAPS=$(tmutil listlocalsnapshots / 2>/dev/null | grep -c "com.apple.TimeMachine" || true)
echo "Local Time Machine snapshots: ${SNAPS}"

sec "KNOWN RUNAWAY LEAKS & HEAVY SYSTEM PATHS"
FOUND=0
for p in \
  "/private/var/db/accessoryupdater/uarpd/assets" \
  "/private/var/root/.Trash" \
  "/opt/homebrew/var/log" \
  "/usr/local/var/log" \
  "$HOME/Pictures/Photos Library.photoslibrary/database/search/Spotlight/SpotlightKnowledgeEvents" \
  "$HOME/Library/Application Support/Claude/vm_bundles" \
  "$HOME/Library/Developer/Xcode/DerivedData" \
  "$HOME/Library/Developer/Xcode/Archives" \
  "$HOME/Library/Developer/CoreSimulator/Devices" \
  "$HOME/Library/Caches/Homebrew" \
  "$HOME/Library/Caches/com.apple.dt.Xcode"; do
  OUT=$(sz "$p" || true)
  if [ -n "$OUT" ]; then echo "$OUT"; FOUND=1; fi
done
[ "$FOUND" -eq 0 ] && echo "(none detected or requires sudo for /private/var/root/.Trash)"

sec "TOP HOME DIRECTORIES"
du -hd 1 "$HOME" 2>/dev/null | sort -hr | head -n 12

sec "TOP USER CACHES & APP SUPPORT"
du -hd 1 "$HOME/Library/Caches" 2>/dev/null | sort -hr | head -n 10
echo "---"
du -hd 1 "$HOME/Library/Application Support" 2>/dev/null | sort -hr | head -n 10

sec "LARGE SQLITE DATABASES (>100 MB, VACUUM CANDIDATES)"
find "$HOME/Library/Application Support" "$HOME/Library/Containers" -maxdepth 4 \
  \( -name "*.sqlite" -o -name "*.sqlite3" -o -name "*.db" \) -size +100M -exec du -sh {} + 2>/dev/null \
  | sort -hr | head -n 10 || true

sec "MEMORY, SWAP & BACKGROUND LOAD"
sysctl -n vm.swapusage
memory_pressure -Q 2>/dev/null | grep "System-wide" || true
echo "Mounted DMGs: $(hdiutil info 2>/dev/null | grep -c '^image-path' || true)"
echo "3rd-party launchd jobs: $(launchctl list | awk 'NR>1 && $3 !~ /^com\.apple\./' | wc -l | tr -d ' ')"
echo "Spotlight: $(mdutil -s / 2>/dev/null | tr '\n' ' ')"
echo "Top CPU processes:"
ps -Ao pcpu,pmem,rss,comm -r | awk 'NR<=8'
