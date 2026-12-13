# Changelog

All notable changes to `mac-tune` are documented here.

## [Unreleased]

### Security
- **`scripts/guard.sh --install`** now copies the guard to `/Library/PrivilegedHelperTools/mac-tune-guard` instead of `/usr/local/bin`. On Intel Macs Homebrew makes `/usr/local/bin` writable by the user, so any process running as that user could have replaced a script that launchd runs as root. Re-running `--install` moves an existing install, and `--uninstall` removes both locations.
- **`scripts/guard.sh`** no longer uses root in folders a user can write to. Homebrew logs, Photos journals and updater caches are cleared with their owner's privileges (`sudo -u`), so a symlink or hard link planted there cannot make the guard truncate or delete anything that user could not already change. Targets behind a symlink, hard-linked logs, logs owned by another account (for example a service started with `sudo brew services`) and log folders owned by root are left alone, where v1.0.0 truncated them as root.

### Added
- **`tests/`**: `bash tests/run.sh` runs the unit tests for `benchmark.py`, an archive round trip, and the guard against a fake disk tree, on macOS or Linux, writing only to temporary folders. `--live` adds a smoke run on a real Mac that deletes nothing.
- **`scripts/guard.sh --print-plist`**: prints the LaunchDaemon definition `--install` would write, without changing anything.

### Fixed
- **`scripts/guard.sh`**: an unknown flag (for example `--dryrun`) used to fall through and run a real clean. It now exits 2. Flags are accepted in any order, and `--interval` must be a whole number of 60 or more: a root job that measures folders every few seconds costs more than the leaks it watches. `--install` waits for the previous job to unload and reports an error when launchd refuses to load the new one instead of printing "Installed", and `--uninstall` reports an error when the job or its files are still there.
- **`scripts/guard.sh`**: each clean is checked afterwards and a target that could not be cleared is logged as `FAILED` with exit code 1, where before it was logged as cleaned. Hidden files in `uarpd/assets` are now removed too, neither system target is followed into another volume, and a manual run prints its summary line.
- **`scripts/archive-offload.sh pack`**: `Verified OK` used to mean only that the compressed stream was intact. It now reads the archive back and compares every file with the source byte for byte, and checks that nothing in the source is missing from the archive, so a folder that changed while it was being packed fails instead of passing. Without `python3` it says the contents were not compared and prints `Archive OK`. The archive and index are built in temporary files of their own and nothing this run created is kept on failure (an unreadable file used to leave an incomplete `.tar.zst` behind). It refuses a destination or an index folder inside the source, never replaces an existing archive or index, and handles folder names that start with `-` or `@`. On macOS the index now stores accented names the way they are typed, so `search "ação"` finds them (`tar` lists them in decomposed form, which `grep` did not match).
- **`scripts/archive-offload.sh search`**: a query with more than a pipe buffer of matches printed 50 lines followed by "No matches". It now prints 50 lines and how many more there are. A query starting with a dash no longer gets read as a `grep` option, and an invalid pattern is an error instead of "No matches".
- **`scripts/benchmark.py`**: when the disk is too full to run a write test, the benchmark records the error under that key and still writes the rest of the report, where before it crashed with a traceback and wrote nothing. `--out` writes to a temporary file and renames it, so a failed write cannot destroy a baseline saved earlier under the same name (a symlink or special file is still written through, as before). `--compare` explains a missing or invalid file, `--size-mb` must be 1 or more, and a completely full APFS container is reported as 0 GB free. Metrics whose command returned nothing are `null` instead of `0`, and login items are counted by System Events instead of by splitting names on commas.
- **`scripts/benchmark.py`**: the sequential read test set `F_NOCACHE` only when reading, so it read the file it had just written straight back from memory and reported RAM speed (15,501 MB/s in the case study, about ten times what that SSD can do). It now reads a second file that was written with `F_NOCACHE` and never entered the cache. The result is stored as `seq_read_uncached_mb_s`; the old `seq_read_nocache_mb_s` key is gone, so `--compare` leaves the read row out when one of the two reports comes from v1.0.0 instead of showing a false drop. On a volume without `F_NOCACHE` the result is `null`, and without `F_FULLFSYNC` the write is stored as `seq_write_fsync_mb_s`, so a fallback is never reported under the real method's name.

### Changed
- **`scripts/benchmark.py`**: sequential write and read are the median of 3 rounds, with the slowest and fastest write in `seq_write_range_mb_s`, because single rounds on the same idle Mac ranged from 294 to 1,615 MB/s. `seq_write_mb_s` keeps its name and unit.
- **`scripts/benchmark.py`**: the command-output parsers are separate functions with tests, and system tools are called without a shell. `bench_disk` gains `seq_rounds`, `seq_size_mb` and `seq_write_range_mb_s`, `median_tx_ms` is now a true median, and `--compare` skips the sequential rows when the two reports used a different `--size-mb`. The other JSON keys and the `--compare` columns are unchanged.
- **README**: rewritten around the problem it solves, with an agent contract table (command, writes, sudo, output), leak guard targets, and FAQ and repo tree folded into `<details>`. Unverifiable claims removed; every number now traces to `benchmarks/case-study-m4-air.json` or the scripts.
- **Visuals**: new light/dark hero, workflow and `benchmark.py --compare` terminal SVGs. SSD write delta corrected to +27.2%, the value the published JSON produces.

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
