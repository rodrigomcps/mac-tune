#!/usr/bin/env bash
# Lightweight macOS regression guard: prevents runaway OS/Homebrew/updater leaks.
# Safe by design: never touches browser profiles, cookies, Keychains, Documents, or open DBs.
set -uo pipefail

LABEL="com.mactune.guard"
INSTALL_BIN="/usr/local/bin/mac-tune-guard"
PLIST="/Library/LaunchDaemons/${LABEL}.plist"
LOG="/var/log/mac-tune-guard.log"
DRY_RUN=0
INTERVAL=600

usage() {
  cat <<EOF
Usage: $(basename "$0") [--dry-run] [--install [--interval SEC]] [--uninstall] [--status]
  --dry-run           Show what would be cleaned without modifying anything
  --install           Install as a root LaunchDaemon (default: every 600s)
  --interval SEC      Run interval in seconds when installing (default: 600)
  --uninstall         Unload and remove LaunchDaemon and installed script
  --status            Show LaunchDaemon state and recent log lines
EOF
}

need_root() { [ "$(id -u)" -eq 0 ] || { echo "This action requires sudo."; exit 1; }; }

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --dry-run) DRY_RUN=1 ;;
  --status)
    launchctl print "system/${LABEL}" 2>/dev/null | grep -E "state =|runs =|last exit code" || echo "Not installed."
    [ -f "$LOG" ] && tail -n 10 "$LOG" || true
    exit 0 ;;
  --uninstall)
    need_root
    launchctl bootout "system/${LABEL}" 2>/dev/null || true
    rm -f "$PLIST" "$INSTALL_BIN"
    echo "Uninstalled ${LABEL}."
    exit 0 ;;
  --install)
    need_root
    shift
    [ "${1:-}" = "--interval" ] && INTERVAL="${2:?Missing interval}"
    install -d /usr/local/bin
    install -m 0755 "$0" "$INSTALL_BIN"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>${LABEL}</string>
  <key>ProgramArguments</key><array><string>${INSTALL_BIN}</string></array>
  <key>StartInterval</key><integer>${INTERVAL}</integer>
  <key>RunAtLoad</key><true/>
  <key>Nice</key><integer>10</integer>
</dict></plist>
EOF
    chmod 644 "$PLIST" && chown root:wheel "$PLIST"
    launchctl bootout "system/${LABEL}" 2>/dev/null || true
    launchctl bootstrap system "$PLIST"
    echo "Installed ${LABEL} (every ${INTERVAL}s). Log: ${LOG}"
    exit 0 ;;
esac

kb_of() { du -sk "$1" 2>/dev/null | awk '{print $1+0}'; }
clean_uarpd()  { rm -rf "${1:?}"/*; killall -HUP uarpassetmanagerd accessoryupdaterd; }
clean_photos() { killall spotlightknowledged.importer spotlightknowledged.updater 2>/dev/null || true; rm -rf "${1:?}"; }
trunc_file()   { : > "$1"; }
clean_rtrash() { rm -rf /private/var/root/.Trash/* /private/var/root/.Trash/.[!.]*; }

NOTES=""
act() {
  local tag="$1" size="$2"; shift 2
  NOTES="${NOTES} ${tag}(${size})"
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] would clean ${tag} (${size})"
  else
    "$@" 2>/dev/null || true
  fi
}

# 1. macOS accessory updater leak (uarpd/assets > 512 MB)
UARP="/private/var/db/accessoryupdater/uarpd/assets"
if [ -d "$UARP" ]; then
  UARP_KB=$(kb_of "$UARP")
  [ "$UARP_KB" -gt 524288 ] && act "uarpd" "${UARP_KB}KB" clean_uarpd "$UARP"
fi

# 2. Photos Spotlight stuck journals (> 1 GB, multi-user safe)
for pj in /Users/*/Pictures/"Photos Library.photoslibrary"/database/search/Spotlight/SpotlightKnowledgeEvents/index.V2/journals/*/cs_pc_c; do
  [ -d "$pj" ] || continue
  KB=$(kb_of "$pj")
  [ "$KB" -gt 1048576 ] && act "photos_spotlight" "${KB}KB" clean_photos "$pj"
done

# 3. Unrotated Homebrew service logs (> 50 MB, Intel & Apple Silicon)
for logdir in /opt/homebrew/var/log /usr/local/var/log; do
  [ -d "$logdir" ] || continue
  for f in "$logdir"/*.log; do
    [ -f "$f" ] || continue
    SZ=$(stat -f%z "$f" 2>/dev/null || echo 0)
    [ "$SZ" -gt 52428800 ] && act "brewlog:$(basename "$f")" "${SZ}B" trunc_file "$f"
  done
done

# 4. Stale Electron/Sparkle updater caches (> 14 days old)
for d in /Users/*/Library/Caches/*-updater; do
  [ -d "$d" ] || continue
  if [ "$DRY_RUN" -eq 1 ]; then
    CNT=$(find "$d" -type f -mtime +14 2>/dev/null | wc -l | tr -d ' ')
    [ "$CNT" -gt 0 ] && echo "[dry-run] would prune ${CNT} old files in $d"
  else
    find "$d" -type f -mtime +14 -delete 2>/dev/null || true
  fi
done

# 5. Hidden root Trash (> 100 MB)
if [ -d "/private/var/root/.Trash" ]; then
  RT_KB=$(kb_of "/private/var/root/.Trash")
  [ "$RT_KB" -gt 102400 ] && act "root_trash" "${RT_KB}KB" clean_rtrash
fi

FREE=$(df -g /System/Volumes/Data 2>/dev/null | awk 'NR==2{print $4}')
VERB=$([ "$DRY_RUN" -eq 1 ] && echo "Would clean" || echo "Cleaned")
MSG="$(date '+%Y-%m-%d %H:%M:%S') $([ -n "$NOTES" ] && echo "${VERB}:${NOTES}" || echo "OK") | Free: ${FREE:-?} GiB"
if [ "$DRY_RUN" -eq 1 ]; then
  echo "$MSG"
elif [ -w "$(dirname "$LOG")" ]; then
  if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG" 2>/dev/null || echo 0)" -gt 102400 ]; then
    tail -n 200 "$LOG" > "${LOG}.tmp" && mv "${LOG}.tmp" "$LOG"
  fi
  echo "$MSG" >> "$LOG"
fi
