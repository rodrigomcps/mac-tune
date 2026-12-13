#!/usr/bin/env bash
# Lightweight macOS regression guard: clears five known runaway OS/Homebrew leaks once they pass a threshold.
# Safe by design: never touches browser profiles, cookies, Keychains, Documents, or open DBs.
set -uo pipefail

LABEL="com.mactune.guard"
INSTALL_BIN="/Library/PrivilegedHelperTools/mac-tune-guard"
LEGACY_BIN="/usr/local/bin/mac-tune-guard" # v1.0.0 location; that folder is user-writable on Intel Homebrew Macs
PLIST="/Library/LaunchDaemons/${LABEL}.plist"
LOG="/var/log/mac-tune-guard.log"

UARPD_MAX_KB=524288        # 512 MB
PHOTOS_MAX_KB=1048576      # 1 GB
BREWLOG_MAX_BYTES=52428800 # 50 MB
ROOT_TRASH_MAX_KB=102400   # 100 MB
UPDATER_MAX_AGE_DAYS=14

# Test hook for tests/test_guard.sh; the LaunchDaemon never sets it. MACTUNE_TEST_ROOT points every
# target at a fake tree, turns off daemon signals and the system log, and only then lets the
# MACTUNE_*_MAX_* variables lower the thresholds.
ROOT="${MACTUNE_TEST_ROOT:-}"
if [ -n "$ROOT" ]; then
  UARPD_MAX_KB="${MACTUNE_UARPD_MAX_KB:-$UARPD_MAX_KB}"
  PHOTOS_MAX_KB="${MACTUNE_PHOTOS_MAX_KB:-$PHOTOS_MAX_KB}"
  BREWLOG_MAX_BYTES="${MACTUNE_BREWLOG_MAX_BYTES:-$BREWLOG_MAX_BYTES}"
  ROOT_TRASH_MAX_KB="${MACTUNE_ROOT_TRASH_MAX_KB:-$ROOT_TRASH_MAX_KB}"
fi

usage() {
  cat <<EOF
Usage: $(basename "$0") [--dry-run]
       $(basename "$0") --install [--interval SEC] | --uninstall | --status | --print-plist
  (no option)         Clean the five guard targets now (system paths need sudo)
  --dry-run           Show what would be cleaned without modifying anything
  --install           Install as a root LaunchDaemon (default: every 600s)
  --interval SEC      Run interval in seconds when installing (60 or more, default: 600)
  --uninstall         Unload and remove LaunchDaemon and installed script
  --status            Show LaunchDaemon state and recent log lines
  --print-plist       Print the LaunchDaemon plist that --install would write, and change nothing
EOF
}

die() { echo "$(basename "$0"): $*" >&2; exit 1; }
need_root() { [ "$(id -u)" -eq 0 ] || die "this action requires sudo."; }
# A whole number short enough for the shell to compare.
is_uint() { case "${1:-}" in '' | *[!0-9]* | ?????????*) return 1 ;; *) return 0 ;; esac; }

ACTION="run"
DRY_RUN=0
INTERVAL=600
INTERVAL_SET=0
while [ $# -gt 0 ]; do
  case "$1" in
    -h | --help) usage; exit 0 ;;
    --dry-run) DRY_RUN=1 ;;
    --status | --install | --uninstall | --print-plist)
      [ "$ACTION" = "run" ] || die "use only one of --install, --uninstall, --status, --print-plist."
      ACTION="${1#--}" ;;
    --interval)
      [ $# -ge 2 ] || die "--interval needs a value in seconds."
      INTERVAL="$2"; INTERVAL_SET=1; shift ;;
    # Anything unknown stops here: a typo such as --dryrun must never fall through to a real clean.
    *) echo "$(basename "$0"): unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

if [ "$INTERVAL_SET" -eq 1 ]; then
  case "$ACTION" in
    install | print-plist) ;;
    *) die "--interval only applies to --install." ;;
  esac
  if ! is_uint "$INTERVAL" || [ "$INTERVAL" -lt 60 ]; then
    die "--interval must be a whole number of seconds, 60 or more."
  fi
fi
[ "$DRY_RUN" -eq 0 ] || [ "$ACTION" = "run" ] || die "--dry-run cannot be combined with --${ACTION}."
for v in "$UARPD_MAX_KB" "$PHOTOS_MAX_KB" "$BREWLOG_MAX_BYTES" "$ROOT_TRASH_MAX_KB"; do
  is_uint "$v" || die "MACTUNE_* overrides must be whole numbers."
done

plist_xml() {
  cat <<EOF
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
}
if [ "$ACTION" = "print-plist" ]; then
  plist_xml
  exit 0
fi

if [ -n "$ROOT" ]; then
  [ "$ACTION" = "run" ] || die "MACTUNE_TEST_ROOT only applies to a plain or --dry-run run."
  ROOT="$(cd "$ROOT" 2>/dev/null && pwd -P)" || die "MACTUNE_TEST_ROOT is not a directory."
else
  [ "$(uname -s)" = "Darwin" ] || die "must run on macOS."
fi

do_status() {
  launchctl print "system/${LABEL}" 2>/dev/null | grep -E "state =|runs =|last exit code" || echo "Not installed."
  if [ -e "$LEGACY_BIN" ]; then echo "Legacy copy found at ${LEGACY_BIN}; re-run --install to move it."; fi
  if [ -f "$LOG" ]; then tail -n 10 "$LOG"; fi
}

# bootout returns before launchd has dropped the job; wait until it is really gone (up to 10 s).
unload_job() {
  local i=0
  launchctl bootout "system/${LABEL}" 2>/dev/null || true
  while launchctl print "system/${LABEL}" >/dev/null 2>&1; do
    [ "$i" -lt 20 ] || return 1
    sleep 0.5
    i=$((i + 1))
  done
}

# The v1.0.0 copy is removed only when the file there really is the guard.
remove_legacy() {
  if [ -f "$LEGACY_BIN" ] && grep -qxF "LABEL=\"${LABEL}\"" "$LEGACY_BIN"; then
    rm -f "$LEGACY_BIN" || die "could not remove the old copy at ${LEGACY_BIN}."
  fi
}

do_uninstall() {
  need_root
  unload_job || die "launchd still has ${LABEL} loaded; nothing was removed."
  rm -f "$PLIST" "$INSTALL_BIN" || die "could not remove the installed files."
  remove_legacy
  echo "Uninstalled ${LABEL}. The log stays at ${LOG}."
}

do_install() {
  need_root
  local self="${BASH_SOURCE[0]}" bin_dir tmp
  { [ -f "$self" ] && grep -q "$LABEL" "$self"; } \
    || die "--install needs guard.sh saved on disk (it cannot install itself from a pipe)."
  bin_dir="$(dirname "$INSTALL_BIN")"
  [ -d "$bin_dir" ] || install -d -o root -g wheel -m 1755 "$bin_dir" || die "could not create ${bin_dir}."
  if [ ! "$self" -ef "$INSTALL_BIN" ]; then
    install -o root -g wheel -m 755 "$self" "$INSTALL_BIN" || die "could not write ${INSTALL_BIN}."
  fi

  tmp="$(mktemp -t mac-tune-guard)" || die "could not create a temporary file."
  plist_xml > "$tmp"
  if ! plutil -lint "$tmp" >/dev/null; then rm -f "$tmp"; die "generated LaunchDaemon plist is invalid."; fi
  install -o root -g wheel -m 644 "$tmp" "$PLIST" || { rm -f "$tmp"; die "could not write ${PLIST}."; }
  rm -f "$tmp"

  # bootstrap fails while the previous job is still loaded.
  unload_job || die "launchd did not unload the previous ${LABEL} job; restart the Mac or run --install again."
  launchctl bootstrap system "$PLIST" 2>/dev/null || { sleep 1; launchctl bootstrap system "$PLIST"; } \
    || die "launchctl could not load ${PLIST}. The files are in place; run --install again or restart the Mac."
  remove_legacy
  echo "Installed ${LABEL} (every ${INTERVAL}s). Log: ${LOG}"
}

case "$ACTION" in
  status) do_status; exit 0 ;;
  uninstall) do_uninstall; exit 0 ;;
  install) do_install; exit 0 ;;
esac

# Size of a folder in KB. Fails when du cannot measure it, so "could not look" is never read as "empty".
# Mounted volumes under the folder are not counted, to match what the cleaners are allowed to touch.
kb_of() {
  local out
  out="$(du -skx "$1" 2>/dev/null)" || return 1
  echo "${out%%[!0-9]*}"
}
# GNU stat first: its -c is rejected outright by BSD stat, while GNU reads BSD's -f as another mode.
stat_field() { stat -c "$1" "$3" 2>/dev/null || stat -f "$2" "$3" 2>/dev/null; }
bytes_of() { stat_field %s %z "$1" || echo 0; }
owner_of() { stat_field %u %u "$1"; }
links_of() { stat_field %h %l "$1"; }
# True when no part of the directory path is a symlink.
is_physical_dir() { [ -d "$1" ] && [ "$(cd "$1" 2>/dev/null && pwd -P)" = "$1" ]; }
signal_daemons() { [ -n "$ROOT" ] || killall "$@" 2>/dev/null || true; }

# Homebrew logs, Photos journals and updater caches sit in folders their user can write to, so root
# never touches them itself. user_owner reads the folder's owner when the target is checked, and in_dir
# runs the cleaner as that account from inside the folder, after confirming the shell really landed in
# the checked path: once it is there, swapping a parent folder for a link changes nothing. A folder
# that root owns is refused, because cleaning it would mean running as root after all.
user_owner() {
  local uid
  uid="$(owner_of "$1")" && [ -n "$uid" ] || return 1
  if [ "$(id -u)" -eq 0 ] && [ "$uid" = "0" ]; then return 1; fi
  echo "$uid"
}
as_uid() {
  local uid="$1"
  shift
  if [ "$(id -u)" -eq 0 ]; then sudo -n -u "#${uid}" -- "$@"; else "$@"; fi
}
# in_dir UID DIR SCRIPT [ARG...]: run the sh SCRIPT as UID with DIR as its working directory.
in_dir() {
  local uid="$1" dir="$2" script="$3"
  shift 3
  # shellcheck disable=SC2016  # expanded by the inner sh, not here
  as_uid "$uid" /bin/sh -c 'cd -P "$1" 2>/dev/null && [ "$(pwd -P)" = "$1" ] || exit 1; shift; '"$script" sh "$dir" "$@"
}

# Every cleaner ends by checking the result itself, because BSD find can fail to delete and still exit 0.
# empty_dir DIR MAX_KB: delete what is inside DIR (never crossing into another volume); it worked if
# DIR measures at or under MAX_KB afterwards. Only used on the two system-owned targets.
empty_dir() {
  local kb
  find "${1:?}" -mindepth 1 -xdev -delete
  kb="$(kb_of "$1")" && [ "$kb" -le "$2" ]
}
clean_uarpd() {
  local rc=0
  empty_dir "$1" "$UARPD_MAX_KB" || rc=1
  signal_daemons -HUP uarpassetmanagerd accessoryupdaterd
  return "$rc"
}
# clean_photos UID DIR: Spotlight may start a new journal at once, so gone or back under the limit is success.
clean_photos() {
  local kb
  signal_daemons spotlightknowledged.importer spotlightknowledged.updater
  in_dir "$1" "${2:?}" 'find . -xdev -mindepth 1 -delete'
  as_uid "$1" rmdir "$2" 2>/dev/null
  [ ! -e "$2" ] || { kb="$(kb_of "$2")" && [ "$kb" -le "$PHOTOS_MAX_KB" ]; }
}
# trunc_log UID FILE: a running service may write again straight away, so "under the limit" is success.
trunc_log() {
  local size
  in_dir "$1" "$(dirname "$2")" ': > "./$1"' "$(basename "$2")" \
    && size="$(stat_field %s %z "$2")" && [ "$size" -le "$BREWLOG_MAX_BYTES" ]
}
# old_files UID DIR [find action]: stale files that belong to the cache's owner, the only ones the
# cleaner (running as that owner) is able to delete.
old_files() { find "${2:?}" -xdev -type f -user "$1" -mtime +"$UPDATER_MAX_AGE_DAYS" "${@:3}"; }
# prune_old_files UID DIR
prune_old_files() {
  local left
  in_dir "$1" "${2:?}" 'find . -xdev -type f -user "$1" -mtime +"$2" -delete' "$1" "$UPDATER_MAX_AGE_DAYS"
  left="$(old_files "$1" "$2" -print)" && [ -z "$left" ]
}

NOTES=""
FAILED=0
# act TAG SIZE CMD...: run one cleaner (or only announce it under --dry-run) and record how it went.
act() {
  local tag="$1" size="$2"
  shift 2
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] would clean ${tag} (${size})"
    NOTES="${NOTES} ${tag}(${size})"
  elif "$@" 2>/dev/null; then
    NOTES="${NOTES} ${tag}(${size})"
  else
    NOTES="${NOTES} ${tag}(${size},FAILED)"
    FAILED=1
  fi
}

# measure TAG DIR: put DIR's size in KB. As root, a folder that is there but cannot be measured is
# reported as FAILED rather than passed over.
measure() {
  if KB="$(kb_of "$2")"; then return 0; fi
  # without sudo this is expected (the note at the end says so); for the root daemon it is a failure
  if [ "$(id -u)" -eq 0 ]; then
    NOTES="${NOTES} ${1}(unmeasured,FAILED)"
    FAILED=1
  fi
  return 1
}

# 1. macOS accessory updater leak (uarpd/assets > 512 MB)
UARP="${ROOT}/private/var/db/accessoryupdater/uarpd/assets"
if is_physical_dir "$UARP" && measure "uarpd" "$UARP"; then
  if [ "$KB" -gt "$UARPD_MAX_KB" ]; then act "uarpd" "${KB}KB" clean_uarpd "$UARP"; fi
fi

# 2. Photos Spotlight stuck journals (> 1 GB, multi-user safe)
for pj in "${ROOT}"/Users/*/Pictures/"Photos Library.photoslibrary"/database/search/Spotlight/SpotlightKnowledgeEvents/index.V2/journals/*/cs_pc_c; do
  is_physical_dir "$pj" && OWNER="$(user_owner "$pj")" && measure "photos_spotlight" "$pj" || continue
  if [ "$KB" -gt "$PHOTOS_MAX_KB" ]; then act "photos_spotlight" "${KB}KB" clean_photos "$OWNER" "$pj"; fi
done

# 3. Unrotated Homebrew service logs (> 50 MB, Intel & Apple Silicon). Only plain files that belong to
# the folder's owner: a symlink, a hard link or another account's file is left alone.
for logdir in "${ROOT}/opt/homebrew/var/log" "${ROOT}/usr/local/var/log"; do
  is_physical_dir "$logdir" && OWNER="$(user_owner "$logdir")" || continue
  for f in "$logdir"/*.log; do
    { [ -f "$f" ] && [ ! -L "$f" ]; } || continue
    SZ=$(bytes_of "$f")
    [ "$SZ" -gt "$BREWLOG_MAX_BYTES" ] || continue
    if [ "$(links_of "$f")" != "1" ] || [ "$(owner_of "$f")" != "$OWNER" ]; then
      if [ "$DRY_RUN" -eq 1 ]; then echo "[dry-run] leaving brewlog:$(basename "$f") alone (hard link, or not owned by the folder's owner)"; fi
      continue
    fi
    act "brewlog:$(basename "$f")" "${SZ}B" trunc_log "$OWNER" "$f"
  done
done

# 4. Stale Electron/Sparkle updater caches (> 14 days old)
for d in "${ROOT}"/Users/*/Library/Caches/*-updater; do
  is_physical_dir "$d" && OWNER="$(user_owner "$d")" || continue
  CNT=$(old_files "$OWNER" "$d" -print 2>/dev/null | wc -l | tr -d ' ')
  if [ "$CNT" -gt 0 ]; then act "updater:$(basename "$d")" "${CNT} files" prune_old_files "$OWNER" "$d"; fi
done

# 5. Hidden root Trash (> 100 MB)
RTRASH="${ROOT}/private/var/root/.Trash"
if is_physical_dir "$RTRASH" && measure "root_trash" "$RTRASH"; then
  if [ "$KB" -gt "$ROOT_TRASH_MAX_KB" ]; then act "root_trash" "${KB}KB" empty_dir "$RTRASH" "$ROOT_TRASH_MAX_KB"; fi
fi

DATA_VOL="/System/Volumes/Data"
[ -d "$DATA_VOL" ] || DATA_VOL="/"
FREE=$(df -g "$DATA_VOL" 2>/dev/null | awk 'NR==2 {print $4}')
if [ "$DRY_RUN" -eq 1 ]; then VERB="Would clean"; else VERB="Cleaned"; fi
if [ -n "$NOTES" ]; then SUMMARY="${VERB}:${NOTES}"; else SUMMARY="OK"; fi
MSG="$(date '+%Y-%m-%d %H:%M:%S') ${SUMMARY} | Free: ${FREE:-?} GiB"
echo "$MSG"

if [ "$DRY_RUN" -eq 0 ] && [ -z "$ROOT" ] && [ -w "$(dirname "$LOG")" ]; then
  if [ -f "$LOG" ] && [ "$(bytes_of "$LOG")" -gt 102400 ]; then
    tail -n 200 "$LOG" > "${LOG}.tmp" && mv "${LOG}.tmp" "$LOG"
  fi
  echo "$MSG" >> "$LOG"
fi
if [ -z "$ROOT" ] && [ "$(id -u)" -ne 0 ]; then
  echo "Note: without sudo the guard cannot see /private/var/root/.Trash or other users' folders." >&2
fi
exit "$FAILED"
