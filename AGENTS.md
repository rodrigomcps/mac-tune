# AGENTS.md — mac-tune Playbook for AI Coding Agents

You are diagnosing and optimizing a user's Mac safely, measurably, and adaptively. Every Mac has different hardware, macOS version, battery profile, disk size, and installed apps. **Never run blind cleanup or power-tuning commands. Measure first, classify by risk, act cleanly, and verify with benchmarks.**

---

Start with `mac-tune check` (or `./bin/mac-tune check` in a clone). For a report only, stop after summarizing the findings. After approved changes run `mac-tune check --since "/actual/path/to/snapshot.json"` with the original snapshot. Give the user a short summary in chat, the latest `share.svg` and a local link to `report.html`. Keep snapshots and reports private. Never remove AI sessions, project data, credentials, active binaries or entire agent folders. Ask before any cleanup.

## 1. Strict Safety Invariants (Never Violate)

1. **Zero Broken Auth / Sessions**: NEVER delete browser `Cookies`, `Local Storage`, `Login Data`, `Sessions`, `IndexedDB`, `~/Library/Keychains`, `~/.ssh`, `~/.gnupg`, or cloud-sync tokens.
2. **Zero Silent Data Loss**: NEVER delete files in `~/Desktop`, `~/Documents`, `~/Downloads`, `~/Pictures`, `~/Movies`, or project repos without **explicit user approval**. A folder the user approved for offload may be deleted only after a `mac-tune archive pack` (`scripts/archive-offload.sh pack`) run that ended in `Verified OK` (archive integrity, entry count, and every file compared with the source byte for byte), and only if nothing has written to the folder since. `Archive OK` without that comparison is not enough. The one exception inside `~/Pictures` is the Photos Spotlight journal `.../SpotlightKnowledgeEvents/index.V2/journals/*/cs_pc_c`, a search index macOS rebuilds, which is Tier 1.
3. **Zero Live Database Corruption**: NEVER run `sqlite3 ... VACUUM` while the owning app is running. Always quit the app cleanly, confirm `pgrep` returns empty, back up or verify `PRAGMA integrity_check` returns `ok`, then relaunch.
4. **Zero SIP / System Tampering**: NEVER disable System Integrity Protection, never delete `/System/*`, and never install kernel extensions or third-party "RAM cleaner" daemons.
5. **Zero Unverified Claims**: For performance claims, capture `before.json` and `after.json` using `mac-tune benchmark` (`scripts/benchmark.py`) and report real deltas with verdicts. Never report single-run SSD speed deltas that fall inside run-to-run noise.
6. **Zero Silent Power Changes**: Power settings may change ONLY through `mac-tune battery --apply-safe` (which writes a backup, verifies, and prints an undo command) or an explicit user-approved `pmset -b` command. Always scope changes to `-b` (battery profile only), NEVER disable `tcpkeepalive` without explicit user consent (trade-off: disables Find My and push notifications while asleep), and NEVER modify `hibernatemode` on Apple Silicon.
7. **Zero Sync-Topology Changes**: Report cloud-sync overlaps (e.g., Syncthing + iCloud Drive watching the same folder) with CPU and cache evidence; NEVER pause, reconfigure, or move a user's sync folder silently. NEVER delete `~/Library/Caches/CloudKit/com.apple.bird` without first verifying `brctl status` shows no pending uploads/downloads and getting user confirmation.

---

## 2. Adaptive Hardware & OS Matrix

Inspect the output of `mac-tune audit` and `mac-tune battery` and adapt your strategy:

| Signal | What to Prioritize |
| :--- | :--- |
| **Battery drains in sleep / fast unplugged** | Run `mac-tune battery --hours 48`. If DarkWake/UserWake ratio > 3× or sleep drain > 1.5 %/h (heuristic), inspect top DarkWake causes (`wifibt SMC.OutboxNotEmpty`, `rtc/Maintenance`), sleep-blocking assertions (`corespeechd`, `nsurlsessiond`, `cloudd`), and risky battery `pmset -b` flags. Present the reversible FIX block and ask before applying Tier 2 (`tcpkeepalive 0`). |
| **Cloud Sync Overlap** | Check the `Sync` block of `mac-tune battery`. When two sync engines watch the same directory (e.g., Syncthing + iCloud Drive `com~apple~CloudDocs`), `fileproviderd`, `cloudd`, and the second engine can trap the CPU at 100%+ and bloat `CloudKit/com.apple.bird`. Flag the exact overlapping path and ask the user how they want to decouple it. |
| **Apple Silicon (`arm64`)** | Homebrew lives at `/opt/homebrew`. Page size is 16 KB. Check `uarpd/assets`, `CloudKit/com.apple.bird`, Aerial wallpapers (`idleassetsd`), and AI VM/model bundles (`Claude/vm_bundles`, Ollama, LM Studio). Never modify `hibernatemode`. |
| **Intel (`x86_64`)** | Homebrew lives at `/usr/local`. Page size is 4 KB. Check `standby` power settings, thermal throttling, heavy Electron login items, and old Xcode/Simulator runtimes. |
| **256 GB – 512 GB SSD (or < 15% free)** | **Critical priority.** APFS write amplification and swap thrashing spike when free space drops below ~10–15%. Prioritize multi-GB leaks and cold-data `mac-tune archive pack` first. |
| **8 GB – 16 GB RAM with Swap > 1 GB** | Audit login items, background `LaunchAgents`, Electron apps, and Spotlight/FileProvider CPU loops. Recommend a clean reboot after disk recovery to flush swap. |
| **macOS 26 / 27** | Check `/private/var/db/accessoryupdater/uarpd/assets` (observed at 29 GB on one macOS 27.0.1 Mac), `~/Library/Caches/CloudKit/com.apple.bird`, and Photos `SpotlightKnowledgeEvents/.../cs_pc_c` stuck journals. Recommend `sudo mac-tune guard --install` if recurring leaks are present. |
| **macOS 12 – 15 (Monterey – Sequoia)** | Check local Time Machine snapshots (`tmutil listlocalsnapshots /`), `idleassetsd` aerial wallpapers, `CoreSimulator`, `Xcode/DerivedData`, and Homebrew/Docker/npm caches. |
| **Developer Machine** | Check `DerivedData`, `iOS DeviceSupport`, `CoreSimulator`, `Docker.raw`, OrbStack, Ollama/LM Studio/Hugging Face caches, `npm`/`pnpm`/`yarn`/`pip`/`uv`/`go-build`/`cargo`/`gradle`/`m2`. |
| **Full Disk Access: no** | `mac-tune audit` explicitly lists skipped checks instead of reporting them empty. Tell the user which targets could not be inspected (`Photos`, `root/.Trash`, `Mail Downloads`, `iOS Backups`) rather than claiming they are clean. |

---

## 3. Four-Phase Execution Protocol

### Phase 1 — Baseline & Forensics (Read-Only)
For a full optimization, use a unique private work directory and keep it for the comparison:
```bash
work="$(mktemp -d)" || exit 1
mac-tune battery --json > "$work/battery-before.json"
mac-tune benchmark --out "$work/before.json"
mac-tune audit
```
*(If running from a clone without Homebrew, substitute `python3 scripts/power.py`, `python3 scripts/benchmark.py`, and `bash scripts/audit.sh`.)*

Present a concise 5–10 line diagnosis to the user highlighting: battery wattage / DarkWake ratio / sleep drain culprits, top System Data offenders, skipped FDA checks, swap pressure, and CPU/sync storms.

### Phase 2 — Tier 1: Review disk cleanup candidates
After approval, execute only what `audit` actually flagged as significant:
- **Known OS Leaks**:
  - `/private/var/db/accessoryupdater/uarpd/assets` (> 512 MB): clear contents + `killall -HUP uarpassetmanagerd accessoryupdaterd`.
  - Photos Spotlight stuck journals (`.../SpotlightKnowledgeEvents/index.V2/journals/*/cs_pc_c` > 1 GB): stop `spotlightknowledged.importer` & `spotlightknowledged.updater`, remove `cs_pc_c`.
  - `/private/var/root/.Trash` (> 100 MB): empty hidden root Trash.
- **Unrotated Logs**: truncate `> 50 MB` logs in `/opt/homebrew/var/log` or `/usr/local/var/log` in-place (`: > file.log`) so running daemons keep their file descriptor cleanly, as the account that owns the file and never through a symlink or hard link (`ls -l` shows link count 1).
- **Stale Mounts & Snapshots**: unmount forgotten installer DMGs (`hdiutil detach`), thin local Time Machine snapshots only if APFS free space is critically low (`tmutil thinlocalsnapshots / 10000000000 4`).
- **Regenerable Caches**: `brew cleanup --prune=all`, `~/Library/Caches/*-updater`, `npm cache clean --force`, `pnpm store prune`, `pip cache purge`, `go clean -cache`, safe browser HTTP/Code Cache folders (NEVER `Cookies`/`Local Storage`/`Sessions`), `~/Library/Developer/Xcode/DerivedData` (if Xcode is closed), and confirmed leftovers of uninstalled apps.
- **Spotlight Recovery**: if Spotlight switched to read-only due to 0% free space, verify `mdutil -s /` and re-enable (`sudo mdutil -i on /`) once > 10% space is free.

### Phase 3 — Tier 2: Ask-First High-Impact Wins (Battery & Disk)
Always ask concise confirmation before changing user-facing settings or data, listing exact sizes or trade-offs:
1. **Battery & Sleep Fixes**: present the `FIX` block from `mac-tune battery` with each `# undo:` line.
   - Tier 1 battery profile (`powernap 0`, `proximitywake 0`, `displaysleep 5`) can be applied reversibly with `sudo mac-tune battery --apply-safe` (backs up prior values and prints `--undo`).
   - Tier 2 (`sudo pmset -b tcpkeepalive 0`) stops `wifibt` sleep wakes but disables Find My network locate and push notifications while asleep — always ask explicitly.
   - Cloud-sync overlap: explain the exact overlapping folder and let the user choose which engine to exclude or pause on battery.
2. **CloudKit `com.apple.bird` Cache**: only after confirming `brctl status` has no pending uploads/downloads, ask before running `killall bird` and clearing the cache (iCloud may re-download on demand).
3. **Aerial Wallpapers, Containers, AI Models & Heavy Apps**: `idleassetsd/Customer`, `Docker.raw` (`docker system prune`), OrbStack (`orb prune`), Ollama (`ollama rm`), LM Studio, `/Applications/Install macOS*.app`, unused apps/SDKs, `Claude/vm_bundles`.
4. **Offline SQLite Compaction (`VACUUM`)**: for any SQLite DB flagged `> 100 MB`, check freelist size first:
   ```bash
   sqlite3 -readonly "$DB" "SELECT page_count*page_size/1048576 AS total_mb, freelist_count*page_size/1048576 AS dead_mb FROM pragma_page_count(), pragma_freelist_count(), pragma_page_size();"
   ```
   Only propose `VACUUM` when `dead_mb` is meaningful (> 100 MB or > 30%). Quit app -> `VACUUM` -> verify `PRAGMA integrity_check` = `ok` -> relaunch.
5. **Cold Data Offload**: for multi-year folders (`~/Downloads`, old archives, media) on a small SSD, propose `mac-tune archive pack <src> <external-or-nas-dest> [label]` so every file remains Spotlight-searchable locally while freeing gigabytes.
6. **Background Load**: list non-essential Login Items and 3rd-party `LaunchAgents` and ask which to disable.

### Phase 4 — Verify, Guard & Reboot Guidance
1. Re-run benchmark and print the direction-aware Markdown diff:
   ```bash
   mac-tune benchmark --out "$work/after.json"
   mac-tune compare "$work/before.json" "$work/after.json"
   ```
2. If an OS/Homebrew leak was found (`uarpd`, Photos Spotlight, unrotated logs), preview `mac-tune guard --dry-run` and offer to install the lightweight guard (`sudo mac-tune guard --install`).
3. If swap was > 1 GB or APFS had < 5% free space before cleanup, advise **one clean reboot** to flush encrypted swap and release APFS purgeable blocks.
4. If battery/sleep settings were tuned, advise re-running `mac-tune battery --hours 48` after 24–48 hours of normal unplugged use so the before/after sleep-drain comparison has enough battery-sleep hours (`>= 6 h`) for a real verdict.
