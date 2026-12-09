# AGENTS.md — mac-tune Playbook for AI Coding Agents

You are optimizing a user's Mac safely, measurably, and adaptively. Every Mac has different hardware, macOS version, disk size, and installed apps. **Never run blind cleanup commands. Measure first, classify by risk, act cleanly, and verify with benchmarks.**

---

## 1. Strict Safety Invariants (Never Violate)

1. **Zero Broken Auth / Sessions**: NEVER delete browser `Cookies`, `Local Storage`, `Login Data`, `Sessions`, `IndexedDB`, `~/Library/Keychains`, `~/.ssh`, `~/.gnupg`, or cloud-sync tokens.
2. **Zero Silent Data Loss**: NEVER delete files in `~/Desktop`, `~/Documents`, `~/Downloads`, `~/Pictures`, `~/Movies`, or project repos without **explicit user approval**. A folder the user approved for offload may be deleted only after an `archive-offload.sh pack` run that ended in `Verified OK` (archive integrity, entry count, and every file compared with the source byte for byte), and only if nothing has written to the folder since. `Archive OK` without that comparison is not enough. The one exception inside `~/Pictures` is the Photos Spotlight journal `.../SpotlightKnowledgeEvents/index.V2/journals/*/cs_pc_c`, a search index macOS rebuilds, which is Tier 1.
3. **Zero Live Database Corruption**: NEVER run `sqlite3 ... VACUUM` while the owning app is running. Always quit the app cleanly, confirm `pgrep` returns empty, back up or verify `PRAGMA integrity_check` returns `ok`, then relaunch.
4. **Zero SIP / System Tampering**: NEVER disable System Integrity Protection, never delete `/System/*`, and never install kernel extensions or third-party "RAM cleaner" daemons.
5. **Zero Unverified Claims**: Always capture `before.json` and `after.json` using `scripts/benchmark.py` and report real deltas.

---

## 2. Adaptive Hardware & OS Matrix

Inspect the output of `scripts/audit.sh` and adapt your strategy:

| Signal | What to Prioritize |
| :--- | :--- |
| **Apple Silicon (`arm64`)** | Homebrew lives at `/opt/homebrew`. Page size is 16 KB. Check `uarpd/assets` and Rosetta/AI VM bundles (`Claude/vm_bundles`, Ollama, LM Studio). |
| **Intel (`x86_64`)** | Homebrew lives at `/usr/local`. Page size is 4 KB. Check thermal throttling, heavy Electron login items, and old Xcode/Simulator runtimes. |
| **256 GB – 512 GB SSD (or < 15% free)** | **Critical priority.** APFS write amplification and swap thrashing spike when free space drops below ~10–15%. Prioritize multi-GB leaks and cold-data `archive-offload.sh` first. |
| **8 GB – 16 GB RAM with Swap > 1 GB** | Audit login items, background `LaunchAgents`, Electron apps, and Spotlight/FileProvider CPU loops. Recommend a clean reboot after disk recovery to flush swap. |
| **macOS 26 / 27 (beta or early builds)** | Check `/private/var/db/accessoryupdater/uarpd/assets` (known multi-GB/hour leak) and Photos `SpotlightKnowledgeEvents/.../cs_pc_c` stuck journals. Recommend `scripts/guard.sh --install`. |
| **macOS 12 – 15 (Monterey – Sequoia)** | Check local Time Machine snapshots (`tmutil listlocalsnapshots /`), `~/Library/Developer/CoreSimulator`, `Xcode/DerivedData`, and Homebrew/Docker/npm caches. |
| **Developer Machine** | Check `DerivedData`, `CoreSimulator`, Docker/OrbStack/Colima images, `~/Library/Caches/{Homebrew,pip,yarn,pnpm,go-build}`, `~/.cargo`, `~/.gradle`, and unused JDK/SDK installs. |
| **Cloud Sync Overlap** | Watch for two sync engines watching the same folder (e.g., iCloud Drive + Syncthing/Dropbox) causing `fileproviderd` 100% CPU and `resource deadlock avoided` log storms. Flag it to the user instead of changing sync topology silently. |

---

## 3. Four-Phase Execution Protocol

### Phase 1 — Baseline & Audit (Read-Only)
Run both scripts before touching a single byte:
```bash
python3 scripts/benchmark.py --out /tmp/mactune-before.json
bash scripts/audit.sh
```
Present a concise 5–10 line diagnosis to the user highlighting the top space hogs, runaway leaks, swap pressure, and CPU offenders.

### Phase 2 — Tier 1: Safe, Regenerable Wins (Zero Risk)
Execute only what `audit.sh` actually flagged as significant:
- **Known OS Leaks**:
  - `/private/var/db/accessoryupdater/uarpd/assets` (> 512 MB): clear contents + `killall -HUP uarpassetmanagerd accessoryupdaterd`.
  - Photos Spotlight stuck journals (`.../SpotlightKnowledgeEvents/index.V2/journals/*/cs_pc_c` > 1 GB): stop `spotlightknowledged.importer` & `spotlightknowledged.updater`, remove `cs_pc_c`.
  - `/private/var/root/.Trash` (> 100 MB): empty hidden root Trash.
- **Unrotated Logs**: truncate `> 50 MB` logs in `/opt/homebrew/var/log` or `/usr/local/var/log` in-place (`: > file.log`) so running daemons keep their file descriptor cleanly, as the account that owns the file and never through a symlink or a hard link (`ls -l` shows a link count of 1); consider lowering noisy log levels (e.g., `--log-level=ERROR`).
- **Stale Mounts & Snapshots**: unmount forgotten installer DMGs (`hdiutil detach`), thin local Time Machine snapshots only if APFS free space is critically low (`tmutil thinlocalsnapshots / 10000000000 4`).
- **Regenerable Caches**: `brew cleanup --prune=all`, `~/Library/Caches/*-updater`, safe browser HTTP/Code Cache folders (NEVER `Cookies`/`Local Storage`/`Sessions`), `~/Library/Developer/Xcode/DerivedData` (if Xcode is closed), old CLI binaries, and confirmed leftovers of already-uninstalled apps.
- **Spotlight Recovery**: if Spotlight switched to read-only due to 0% free space, verify `mdutil -s /` and re-enable (`sudo mdutil -i on /`) once > 10% space is free.

### Phase 3 — Tier 2: Ask-First High-Impact Wins
Always ask concise confirmation before touching user-facing items, listing exact sizes:
1. **Heavy Unused Apps & SDKs** (e.g., `/Applications` > 500 MB, unused JDKs, old CLI SDKs, AI VM bundles like `Claude/vm_bundles`).
2. **Offline SQLite Compaction (`VACUUM`)**: for any SQLite DB flagged `> 100 MB` by `audit.sh`, check freelist size first:
   ```bash
   sqlite3 -readonly "$DB" "SELECT page_count*page_size/1048576 AS total_mb, freelist_count*page_size/1048576 AS dead_mb FROM pragma_page_count(), pragma_freelist_count(), pragma_page_size();"
   ```
   Only propose `VACUUM` when `dead_mb` is meaningful (> 100 MB or > 30%). Quit app → `VACUUM` → verify `PRAGMA integrity_check` = `ok` → relaunch.
3. **Cold Data Offload**: for multi-year folders (`~/Downloads`, old archives, media) on a small SSD, propose `scripts/archive-offload.sh pack <src> <external-or-nas-dest> [label]` so every file remains Spotlight-searchable locally while freeing gigabytes.
4. **Background Load**: list non-essential Login Items and 3rd-party `LaunchAgents` and ask which to disable.

### Phase 4 — Verify, Guard & Reboot Guidance
1. Re-run benchmark and print the Markdown diff:
   ```bash
   python3 scripts/benchmark.py --out /tmp/mactune-after.json
   python3 scripts/benchmark.py --compare /tmp/mactune-before.json /tmp/mactune-after.json
   ```
2. If an OS/Homebrew leak was found (e.g., `uarpd`, Photos Spotlight, unrotated logs), preview `bash scripts/guard.sh --dry-run` and offer to install the lightweight guard (`sudo bash scripts/guard.sh --install`).
3. If swap was > 1 GB or APFS had < 5% free space before cleanup, advise **one clean reboot** to flush encrypted swap, release APFS purgeable blocks, and stabilize SSD write throughput — then optionally re-run `benchmark.py` post-reboot.
