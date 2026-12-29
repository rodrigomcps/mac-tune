# Changelog

All notable changes to `mac-tune` are documented here.

## [Unreleased]

- Report the Claude desktop web cache, its bundled copies of Claude Code and its logs. The cache row covers both `Cache` and `Cache.noindex`, the folder current versions use. These are review-only (#15).
- Fix `mac-tune audit` leaving Python bytecode in `~/Library/Caches/com.apple.python` on Macs that use Apple's Command Line Tools Python. The audit writes no files again.
- Report Claude Code session history (`~/.claude/projects`) and checkpoints (`~/.claude/file-history`), and Codex session history (`~/.codex/sessions`). These are review-only: deleting them removes `/resume` and `/rewind` history.
- Install as a Codex plugin with `codex plugin marketplace add rodrigomcps/mac-tune`. A portable `plugin.json` (Agent Plugins 1.0.0) describes the plugin for Codex and other hosts; the Claude Code marketplace keeps working.
- New "Add an AI tool" issue form and a 10-minute recipe in `CONTRIBUTING.md`. A test checks that every AI tool in the report has a review-only row in `scripts/paths.tsv`.

## [2.1.0] - 2026-12-20

- Run `mac-tune check --open` for a local report, a storage card and a snapshot. Compare later with `--since`. Try the M4 Air example with `--demo`.
- Review Claude Code versions and debug logs, Codex logs and cache, and the Cursor browser cache. These folders are excluded from automatic cleanup.

## [2.0.0] - 2026-12-13

### Added
- **Battery & sleep-drain forensics (`scripts/power.py` / `mac-tune battery`)**: zero-dependency Python 3.8+ stdlib diagnostics for live battery wattage (`AppleSmartBattery` V×I with unsigned-64 handling), battery health & cycles, DarkWake vs user-wake ratio (`pmset -g stats`), top DarkWake reasons (`pmset -g log`), battery sleep/awake drain `%/h`, active sleep-blocking assertions, risky battery-only `pmset -b` settings, and a **Cloud-Sync Overlap detector** (Syncthing + iCloud Drive / CloudStorage CPU & cache storms). Prints exact `-b` fix commands with `# undo:` lines; opt-in `sudo mac-tune battery --apply-safe` backs up prior values, verifies post-write, supports `--undo FILE|latest`, and never auto-disables `tcpkeepalive` or touches `hibernatemode`.
- **Unified CLI (`bin/mac-tune`) & `VERSION`**: Bash 3.2 symlink-safe entrypoint exposing `audit`, `battery`/`power`, `benchmark`, `compare`, `guard`, `archive`, `doctor`, `report`, `--version`, and `help`.
- **Shared path registry (`scripts/paths.tsv`) & `scripts/audit.sh` v2**: expands coverage to 33 macOS leak & bloat targets (including `~/Library/Caches/CloudKit/com.apple.bird`, Aerial wallpapers `idleassetsd`, Docker/OrbStack/Ollama/LM Studio/Hugging Face, and 9 dev package caches), adds a read-only banner, an explicit Full Disk Access probe (never silently reports unreadable TCC targets as "none detected"), sorted findings summary, `--json`, `--fast`, `--deep`, `--strict`, and `--min-size`.
- **Agent & package distribution**: Homebrew formula template (`packaging/homebrew/mac-tune.rb.tmpl`), Claude Code plugin marketplace manifest (`.claude-plugin/marketplace.json`), `skills/mac-tune/SKILL.md` mirror for `skills.sh`, `llms.txt`, and `.github/ISSUE_TEMPLATE/battery_report.yml`.
- **Deterministic asset pipeline (`tools/build_assets.py`) & full test suite (`tests/`)**: generates light/dark terminal SVGs directly from real tool output against committed fixtures (`--check` enforced in CI), adds 400+ tests (`test_power.py`, `test_benchmark.py`, `test_audit.sh`, `test_cli.sh`, `test_battery_apply.sh`, `test_guard.sh`, `test_archive.sh`, `test_assets.sh`, `test_docs.sh`), and adds a Python 3.8 CI leg.

### Security
- **`scripts/guard.sh --install`**: installs to `/Library/PrivilegedHelperTools/mac-tune-guard` (root-only) instead of `/usr/local/bin` (which Homebrew makes user-writable on Intel Macs). Re-running `--install` migrates legacy copies and `--uninstall` cleans both.
- **`scripts/guard.sh`**: runs user-folder cleaners (Homebrew logs, Photos journals, updater caches) as the folder's owner via `sudo -u` from inside the checked directory, never as root, preventing symlink/hard-link escalation.

### Fixed
- **`scripts/benchmark.py`**: fixed v1.0.0 sequential read test that measured page-cache RAM speed (`15,501 MB/s`) by writing and reading a separate uncached `F_NOCACHE` file (`seq_read_uncached_mb_s`, median of 3 rounds with min/max range). Renamed the legacy case-study key to `seq_read_cached_v1_invalid_mb_s` with transparency notes. Survives full disks cleanly, writes atomically via temp file + rename, makes `--login-items` (`osascript`) opt-in to avoid unsolicited Automation prompts, adds 5-round CPU median and `power` metrics (schema v2).
- **`scripts/benchmark.py --compare`**: adds direction-aware `Verdict` column (`better`, `worse`, `~ noise`, `insufficient data`), formats `%` deltas in percentage points (`pp`), suppresses misleading extreme percentages (like `+27926.2%`) on tiny/zero baselines, and flags overlapping write ranges as `~ noise`.
- **`scripts/guard.sh`**: unknown flags (such as `--dryrun`) now exit 2 instead of falling through to a real clean; verifies every clean afterwards and reports `FAILED` (exit 1) when cleanup fails; validates `--interval >= 60`.
- **`scripts/archive-offload.sh`**: byte-for-byte verification against the source before printing `Verified OK`; cleans up partial files on failure; fixes macOS `bsdtar` zstd piping (`zstd -dc | tar -tf -`), Unicode NFC normalization for search, and large-match `search` pipe handling.

### Changed
- **README & visuals**: rebuilt around read-only battery/sleep + System Data forensics, removed unsubstantiated single-run SSD speed claims and inaccurate competitor claims, and replaced hand-edited terminal SVGs with fixture-generated SVGs.

## [1.0.0] - 2026-12-09

### Added
- Initial release of `scripts/audit.sh`, `scripts/benchmark.py`, `scripts/guard.sh`, `scripts/archive-offload.sh`, `AGENTS.md`, `SKILL.md`, `CLAUDE.md`, and the M4 Air case study.
