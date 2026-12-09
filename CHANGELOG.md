# Changelog

All notable changes to `mac-tune` are documented here.

## [Unreleased]

### Changed
- **README**: rewritten around the problem it solves, with an agent contract table (command, writes, sudo, output), leak guard targets, and FAQ and repo tree folded into `<details>`. Unverifiable claims removed; every number now traces to `benchmarks/case-study-m4-air.json` or the scripts.
- **Visuals**: new light/dark hero, workflow and `benchmark.py --compare` terminal SVGs; social preview redrawn. SSD write delta corrected to +27.2%, the value the published JSON produces.

### Fixed
- **`scripts/archive-offload.sh`**: the zstd index step used `tar -I zstd`, which on macOS `bsdtar` means "read file names from a file called zstd" and aborted before the index was written. It now pipes `zstd -dc` into `tar -tf -`, which works with both bsdtar and GNU tar.

## [1.0.0] - 2026-12-09

### Added
- **`scripts/audit.sh`**: Read-only diagnostic audit covering APFS space, local Time Machine snapshots, runaway OS/Homebrew leaks (`uarpd/assets`, Photos Spotlight journals, `/private/var/root/.Trash`, Homebrew logs), Xcode/CoreSimulator, AI VM bundles, large SQLite VACUUM candidates, swap pressure, and top CPU processes.
- **`scripts/benchmark.py`**: Zero-dependency macOS storage, memory, and I/O benchmark (`F_FULLFSYNC` NAND writes, `F_NOCACHE` reads, 1k-file metadata IOPS, SQLite WAL sync latency, single-core CPU) with `--out` JSON export and `--compare` Markdown table diff. Supports both Apple Silicon (`arm64`, 16 KB pages) and Intel (`x86_64`, 4 KB pages).
- **`scripts/guard.sh`**: Optional multi-user `LaunchDaemon` guard (`com.mactune.guard`) preventing recurrence of `uarpd`, Photos Spotlight, unrotated Homebrew logs, stale updater caches, and hidden root Trash leaks — with `--dry-run`, `--install`, `--status`, and `--uninstall`.
- **`scripts/archive-offload.sh`**: Verified `zstd`/`gzip` cold-data offload with automatic Spotlight-searchable plain-text index generation and instant `search` CLI.
- **AI Agent Playbooks**: [`AGENTS.md`](./AGENTS.md), [`SKILL.md`](./SKILL.md), and [`CLAUDE.md`](./CLAUDE.md) with adaptive Intel/Apple Silicon & macOS 12–27+ guidance and strict safety invariants.
- **Verified Benchmark Dataset & Visuals**: Sanitized 3-stage Apple M4 Air case study (`benchmarks/case-study-m4-air.json`), GitHub dark/light SVG charts, and 1280×640 social preview image.
