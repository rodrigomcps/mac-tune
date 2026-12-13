# mac-tune

**System Data ate your SSD? mac-tune finds what filled it, clears only what's safe to clear, and benchmarks your Mac before and after.**

<p>
  <a href="https://github.com/rodrigomcps/mac-tune/releases/latest"><img src="https://img.shields.io/github/v/release/rodrigomcps/mac-tune?sort=semver&color=2ea043" alt="Latest Release"></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B%20%C2%B7%20Intel%20%26%20Apple%20Silicon-555555?logo=apple" alt="macOS 12+, Intel and Apple Silicon">
  <img src="https://img.shields.io/badge/dependencies-zero%20(bash%20%2B%20stdlib%20python3)-1f6feb.svg" alt="Zero Dependencies">
  <a href="./SKILL.md"><img src="https://img.shields.io/badge/Agent%20Skill-AGENTS.md%20%2B%20SKILL.md-8957e5.svg" alt="Agent Skill"></a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./assets/hero-light.svg">
  <img alt="Storage bar before: 0.42 GB free. After: 117.7 GB free. MacBook Air M4, 256 GB, macOS 27.0.1." src="./assets/hero-light.svg" width="100%">
</picture>

On a 256 GB MacBook Air M4 that was down to **0.42 GB free**, one session and a reboot brought it to **117.7 GB free**, swap went from 2,464 MB to 0, and SSD write speed rose 27.2%, without touching a single cookie or login. Every number is in the [raw JSON](./benchmarks/case-study-m4-air.json).

```bash
git clone https://github.com/rodrigomcps/mac-tune.git && cd mac-tune
python3 scripts/benchmark.py --out /tmp/mactune-before.json   # baseline, writes only this JSON
bash scripts/audit.sh                                          # read-only: what is filling the disk
```

[Quick start](#quick-start) · [Agent contract](#agent-contract) · [Case study](#case-study) · [Safety](#safety) · [Leak guard](#leak-guard) · [FAQ](#faq)

## Quick start

Both paths run the same four steps, and nothing is deleted before step 2.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/workflow-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./assets/workflow-light.svg">
  <img alt="The four steps. 1. Measure, read-only: benchmark.py --out and audit.sh. 2. Tier 1, clear: OS leaks, logs, caches, DMGs and root Trash, only what audit.sh flagged. 3. Tier 2, ask first: apps, SQLite VACUUM, archive offload and login items, asking you item by item. 4. Verify and guard: benchmark.py --compare is read-only, guard.sh is optional." src="./assets/workflow-light.svg" width="100%">
</picture>

<details>
<summary>Mermaid source</summary>

```mermaid
flowchart LR
    A["1. Measure<br/>benchmark.py + audit.sh"] --> B["2. Tier 1: clear<br/>OS leaks, logs, caches, DMGs"]
    B --> C["3. Tier 2: ask first<br/>apps, SQLite VACUUM,<br/>verified archive offload"]
    C --> D["4. Verify and guard<br/>benchmark.py --compare<br/>+ optional guard.sh"]
```

</details>

### With an AI agent

Clone the repo, open it in Claude Code, Codex, Cursor, or Antigravity, and paste this prompt:

```text
Follow AGENTS.md to safely audit and optimize this Mac. Start with the read-only
`python3 scripts/benchmark.py --out /tmp/mactune-before.json` and `bash scripts/audit.sh`,
apply only safe Tier 1 wins automatically, ask me before any Tier 2 action (apps,
SQLite VACUUM, cold-data archive offload, login items) and show me the size of each,
and finish with `python3 scripts/benchmark.py --compare`.
```

Tools that support the [Agent Skills](https://agentskills.io) standard can load [`SKILL.md`](./SKILL.md) directly, and Claude Code picks up [`CLAUDE.md`](./CLAUDE.md) on its own.

### By hand

mac-tune has no one-click "clean" button. `audit.sh` shows you what is big, [AGENTS.md, phase 2 and 3](./AGENTS.md#3-four-phase-execution-protocol) gives the exact command for each item and says which ones need your OK, and `guard.sh` clears the five known leaks for you.

```bash
# 1. Baseline (the 64 MB I/O test file is written to a temp dir and deleted)
python3 scripts/benchmark.py --out /tmp/mactune-before.json

# 2. Find what is filling the disk (read-only)
bash scripts/audit.sh

# 3. Preview what the leak guard would clear (read-only)
bash scripts/guard.sh --dry-run
```

Clear what the audit flagged, reboot once if swap was above 1 GB, then measure again and print the diff as a Markdown table:

```bash
python3 scripts/benchmark.py --out /tmp/mactune-after.json
python3 scripts/benchmark.py --compare /tmp/mactune-before.json /tmp/mactune-after.json
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/compare-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./assets/compare-light.svg">
  <img alt="Terminal output of benchmark.py --compare for the case-study Mac, before vs after reboot, printed as a Markdown table: APFS free space 0.4 GB to 117.7 GB; swap used 2,463.6 MB to 0.0 MB; memory free 53 % to 71 %; SSD seq write 1,355.3 to 1,724.6 MB/s (+27.2%); SSD seq read 15,501.1 to 16,896.0 MB/s (+9.0%); CPU single-core 879.9 to 887.0 MB/s (+0.8%); plus APFS used, inodes, mounted DMGs, compressed and wired RAM, launchd jobs, metadata and SQLite rows." src="./assets/compare-light.svg" width="100%">
</picture>

If the audit found a recurring leak, install the guard so it can't fill the SSD again ([details](#leak-guard)):

```bash
sudo bash scripts/guard.sh --install
```

### Requirements

- macOS 12 or later, Intel or Apple Silicon. `audit.sh` and `benchmark.py` exit on any other OS; `benchmark.py --compare` runs anywhere.
- `bash` and `python3` 3.8 or later, standard library only. On a fresh Mac, running `python3` offers to install the Command Line Tools.
- `zstd` is optional. `archive-offload.sh` uses it when present (`brew install zstd`) and falls back to gzip.
- `sudo` only to install, run, or remove the guard, and to let `audit.sh` size `/private/var/root/.Trash`.

## Agent contract

The full playbook is [`AGENTS.md`](./AGENTS.md): 5 safety invariants, a hardware and macOS matrix, and the 4-phase protocol. [`SKILL.md`](./SKILL.md) is the same workflow as an Agent Skill (`name: mac-tune`), and [`CLAUDE.md`](./CLAUDE.md) points Claude Code to it. Read `AGENTS.md` before running anything that writes.

| Command | Writes | sudo | Output |
| :--- | :--- | :---: | :--- |
| `python3 scripts/benchmark.py --out FILE [--size-mb N]` | `FILE`; temp I/O and SQLite files in `$TMPDIR`, deleted after | no | JSON file + one summary line |
| `python3 scripts/benchmark.py` | temp files only, deleted after | no | JSON on stdout |
| `python3 scripts/benchmark.py --compare BEFORE AFTER` | nothing | no | Markdown table on stdout |
| `bash scripts/audit.sh` | nothing | optional | text report on stdout |
| `bash scripts/guard.sh --dry-run` | nothing | optional | `[dry-run] would clean ...` lines |
| `bash scripts/guard.sh --status` | nothing | no | launchd state + last 10 log lines |
| `bash scripts/guard.sh --print-plist [--interval SEC]` | nothing | no | the LaunchDaemon plist `--install` would write |
| `bash scripts/guard.sh` (no flag) | **clears the [5 guard targets](#leak-guard) now**; appends to `/var/log/mac-tune-guard.log` when writable | yes, for system paths | summary line; exit 1 if a target could not be cleared |
| `sudo bash scripts/guard.sh --install [--interval SEC]` | `/Library/PrivilegedHelperTools/mac-tune-guard`, `/Library/LaunchDaemons/com.mactune.guard.plist`; runs at load, then every 600 s (`SEC` is 60 or more) | yes | install message |
| `sudo bash scripts/guard.sh --uninstall` | removes the plist and the binary (the log file stays) | yes | uninstall message |
| `bash scripts/archive-offload.sh pack SRC DEST [LABEL]` | `DEST/LABEL.tar.zst` (or `.tar.gz`), `~/Documents/archive-index-LABEL.txt`; never deletes `SRC`, never overwrites an existing archive or index | no | entry count, files compared with the source, sizes, index path |
| `bash scripts/archive-offload.sh search QUERY` | nothing | no | up to 50 matching lines |

Notes for agents:

- `benchmark.py` asks System Events for the login-item count through `osascript`, so the first run may trigger a macOS Automation prompt.
- Benchmark JSON top-level keys are `timestamp_utc`, `system`, `disk`, `memory`, `cpu_bg`, `bench_disk`, `bench_sqlite`, and `bench_cpu`. The case-study file uses a different, sanitized layout grouped under `stages`.
- `LABEL` defaults to `<source folder name>-YYYY-MM-DD`, and the index folder can be changed with `MACTUNE_INDEX_DIR`.
- `guard.sh` exits 2 on any flag it doesn't know, so a typo like `--dryrun` can't start a real clean.
- `archive-offload.sh pack` prints `Verified OK` only after reading the archive back and comparing every file with the source byte for byte, and it exits non-zero and keeps nothing if a file differs, is missing, or was added while it ran. The comparison needs `python3`; without it the run says the contents were not compared and prints `Archive OK` instead, which is not enough to delete the source on. `Verified OK` covers file contents, names and links for the folder as it was while the check ran: a file written to during the check fails it, extended attributes and resource forks are archived by `tar` but not compared, and anything written to the folder afterwards is not in the archive. Pack a folder nothing is writing to.
- A benchmark that can't write (a completely full disk) is saved as `{"error": ...}` under its key, and the rest of the JSON is still produced.
- `bench_disk.seq_write_mb_s` and `seq_read_uncached_mb_s` are the median of 3 rounds, and `seq_write_range_mb_s` holds the slowest and fastest round, so you can tell a real change from run-to-run noise before reporting a delta. On a volume without `F_FULLFSYNC` the write is stored as `seq_write_fsync_mb_s`, and without `F_NOCACHE` the read is `null`, so a fallback never shows up under the real method's name. A metric that could not be collected is `null`, not `0`.
- Use `/tmp/mactune-before.json` and `/tmp/mactune-after.json`, the names `AGENTS.md`, `SKILL.md`, and `CLAUDE.md` use.

## Case study

MacBook Air M4, 10 cores, 16 GB RAM, 256 GB SSD (245.11 GB APFS container), macOS 27.0.1, 27 days of uptime, measured three times in one real session. The full dataset is in [`benchmarks/case-study-m4-air.json`](./benchmarks/case-study-m4-air.json).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/benchmark-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./assets/benchmark-light.svg">
  <img alt="Apple M4 Air before vs after mac-tune benchmark results" src="./assets/benchmark-light.svg" width="100%">
</picture>

| Metric | Before | After cleanup | After reboot | Change |
| :--- | ---: | ---: | ---: | ---: |
| APFS free space | 0.42 GB (0.17%) | 107.28 GB | **117.71 GB (48.0%)** | **+117.29 GB (280×)** |
| Data volume used | 199.4 GiB (100%) | 100.9 GiB (51%) | 94.2 GiB (47%) | -52.8% |
| Inodes (files) | 3,132,376 | 2,092,602 | 2,045,839 | -1.09M files |
| Swap used | 2,463.6 MB | 2,221.2 MB | **0.0 MB** | **-100%** |
| Memory free | 53% | 56% | 71% | +18 pp |
| Compressed RAM | 4,436.2 MB | 4,096.4 MB | 2,535.9 MB | -42.8% |
| Wired RAM | 2,877.8 MB | 2,761.0 MB | 1,884.2 MB | -34.5% |
| 3rd-party launchd jobs | 24 | 22 | 17 | -7 |
| Mounted DMGs | 4 | 1 | 0 | -4 |
| Spotlight indexing | read-only (disk full) | enabled | enabled | restored |
| SSD seq write (`F_FULLFSYNC`) | 1,355.3 MB/s | 1,158.6 MB/s | **1,724.6 MB/s** | **+27.2%** |
| SSD seq read (`F_NOCACHE`) | 15,501.1 MB/s | 15,634.4 MB/s | 16,896.0 MB/s | +9.0% |
| CPU single-core (SHA256 + zlib) | 879.9 MB/s | 831.6 MB/s | 887.0 MB/s | ~unchanged |

**Where the space came from.** The categories add up to about 127.7 GB gross; net free space rose by 117.29 GB. Tier 1 items, which an agent may clear without asking, gave 85.4 GB, and Tier 2 items, which need your OK, gave 42.3 GB.

| Source | Tier | GB |
| :--- | :---: | ---: |
| macOS `uarpd/assets` leak | 1 | 29.0 |
| Verified zstd cold-data offload (150,433 files, Spotlight-indexed) | 2 | 23.7 |
| Unrotated Homebrew service log | 1 | 23.6 |
| Photos Spotlight stuck journals (39,822 files) | 1 | 14.0 |
| AI VM bundle + old CLI versions | 2 | 13.5 |
| Regenerable app and dev caches (no cookies or logins touched) | 1 | 10.8 |
| Hidden `/private/var/root/.Trash`, uninstalled-app leftovers, DMGs | 1 | 8.0 |
| Unused heavy apps and dev SDKs (user-approved) | 2 | 3.8 |
| Offline SQLite `VACUUM` (`integrity_check` = ok) | 2 | 1.3 |

**Why did SSD writes rise while CPU stayed flat?** The likely reason is that at 99.8% full, APFS had almost no free blocks to write into and the Mac was swapping, so once it had room and no swap, the same SSD measured faster. Freeing disk can't make a CPU core faster, and the single-core number stayed within 1%, which is why it's in the table. This is one Mac measured once per stage, so read the I/O deltas as indicative and compare them with your own run. The read row was measured with v1.0.0, which read the test file straight back from memory, so it shows RAM speed and not the SSD. `benchmark.py` now reads a file that never entered the cache, and on the same Mac six runs with the default 64 MB size measured between 1,200 and 1,860 MB/s.

## Safety

The scripts and [`AGENTS.md`](./AGENTS.md) split everything on a Mac into three groups.

| Group | What's in it | Who decides |
| :--- | :--- | :--- |
| Never touched | Browser `Cookies`, `Local Storage`, `Login Data`, `Sessions`, `IndexedDB`; `~/Library/Keychains`, `~/.ssh`, `~/.gnupg`, cloud-sync tokens; SIP and `/System` | Nobody, `AGENTS.md` forbids it |
| Tier 2, ask first | Apps and SDKs, SQLite `VACUUM` (app quit, `pgrep` empty, `PRAGMA integrity_check` = ok), cold-data archive offload, login items, anything in `~/Desktop`, `~/Documents`, `~/Downloads`, `~/Pictures`, `~/Movies` | You, item by item, with sizes |
| Tier 1, safe to clear | Known OS leaks, unrotated logs, hidden root Trash, mounted installer DMGs, regenerable caches | The agent, only for what `audit.sh` flagged |

The scripts make no network calls, send no telemetry, and download nothing ([SECURITY.md](./SECURITY.md)). They use the standard macOS tools (`diskutil`, `tmutil`, `hdiutil`, `launchctl`, `mdutil`, `sqlite3`), and at about 1,100 lines across 4 files you can read all of them before running one. `archive-offload.sh` never deletes your source folder; it verifies the archive and leaves the `rm` to you. To remove the guard: `sudo bash scripts/guard.sh --uninstall`.

## Leak guard

`guard.sh` is an optional root `LaunchDaemon` (`com.mactune.guard`) that checks five targets every 10 minutes and clears them only above a threshold, so a leak you fixed today doesn't fill the SSD again next week. Preview it with `bash scripts/guard.sh --dry-run`.

| Target | Clears when | Action |
| :--- | :--- | :--- |
| `/private/var/db/accessoryupdater/uarpd/assets` | over 512 MB | empties it, then `killall -HUP uarpassetmanagerd accessoryupdaterd` |
| Photos `.../SpotlightKnowledgeEvents/index.V2/journals/*/cs_pc_c`, every user | over 1 GB | stops the `spotlightknowledged` importer and updater, removes the journal |
| `/opt/homebrew/var/log/*.log`, `/usr/local/var/log/*.log` | over 50 MB per file, owned by the folder's owner | truncates in place, so running services keep their file handle |
| `/Users/*/Library/Caches/*-updater` | files older than 14 days | deletes those files |
| `/private/var/root/.Trash` | over 100 MB | empties it |

The Photos journal is the only thing the guard touches inside `~/Pictures`. It's a Spotlight search journal that macOS keeps inside the Photos library, and `AGENTS.md` classes it as Tier 1. Change the interval with `--install --interval SEC` and check it with `--status`. Root itself only clears the two system-owned targets, `uarpd/assets` and the root Trash. Homebrew logs, the Photos journal and updater caches sit in folders their user can write to, so the guard reads who owns the folder and clears it as that account (`sudo -u`), never as root, from inside the folder it checked, which means a symlink or hard link planted there can't make root touch anything. A folder of that kind that root owns is skipped. The installed copy lives in `/Library/PrivilegedHelperTools`, which only root can write to.

## Cold-data archive

For multi-year folders on a small SSD, `archive-offload.sh` packs the folder to an external drive or NAS as a verified `.tar.zst` (or `.tar.gz` without zstd) and writes a plain-text list of every file to `~/Documents`, so Spotlight can still find any filename after the folder is gone.

```bash
# Archive, verify integrity, write ~/Documents/archive-index-old-2022.txt
bash scripts/archive-offload.sh pack ~/Downloads/old-2022 /Volumes/BackupSSD old-2022

# Search archived filenames from the CLI (or with Spotlight)
bash scripts/archive-offload.sh search "invoice"
```

In the case study this moved 150,433 files and freed 23.7 GB.

## How mac-tune compares

| Tool | Primary focus | AI-agent playbook | Before/after benchmarks | OS leak regression guard | Dependencies |
| :--- | :--- | :---: | :---: | :---: | :--- |
| [Mole](https://github.com/tw93/Mole) | All-in-one interactive TUI cleaner and uninstaller | no | no | no | Go / Homebrew |
| [Pearcleaner](https://github.com/alienator88/Pearcleaner) | Native GUI app uninstaller and orphan finder | no | no | no | Swift GUI app |
| [mac-cleanup-py](https://github.com/mac-cleanup/mac-cleanup-py) | Modular CLI cache cleanup script | no | no | no | Python + pip/brew |
| **mac-tune** | Root-cause audit, verified benchmark, leak guard, agent playbook | `AGENTS.md` + `SKILL.md` | JSON + Markdown diff | Optional `LaunchDaemon` | None |

mac-tune works alongside Pearcleaner or Mole when you want root-cause diagnostics, before/after numbers you can check, or an AI agent doing the work under written rules.

## FAQ

<details>
<summary><b>Why is macOS "System Data" taking 100+ GB?</b></summary>

The usual causes are the `uarpd/assets` accessory-firmware cache, stuck Photos `SpotlightKnowledgeEvents` journals, unrotated Homebrew service logs, local Time Machine snapshots, `/private/var/root/.Trash`, Xcode `DerivedData` and `CoreSimulator`, and AI VM bundles. On the case-study Mac, the first three alone held 66.6 GB. Run `bash scripts/audit.sh` to see which of them are on yours.
</details>

<details>
<summary><b>What is the <code>uarpd/assets</code> storage leak?</b></summary>

On recent macOS releases (notably macOS 26 and 27 builds), `uarpassetmanagerd` and `accessoryupdaterd` can keep piling multi-gigabyte firmware payloads into `/private/var/db/accessoryupdater/uarpd/assets`. `AGENTS.md` describes it as a multi-GB-per-hour leak on those builds, and on the case-study Mac it held 29.0 GB. `guard.sh` clears it whenever it goes over 512 MB.
</details>

<details>
<summary><b>Does it work on Intel Macs and older macOS versions?</b></summary>

Yes. The scripts detect `arm64` vs `x86_64`, the Homebrew prefix (`/opt/homebrew` vs `/usr/local`), the VM page size (16 KB vs 4 KB), and whether the Data volume is split out, and `AGENTS.md` adapts its checks for macOS 12 through 27. The published case study ran on Apple Silicon with macOS 27.0.1, so an Intel benchmark submission is especially welcome.
</details>

<details>
<summary><b>Why is swap still in use right after freeing 100 GB?</b></summary>

macOS keeps encrypted swap files and APFS purgeable blocks allocated until a clean reboot. Freeing space stops new thrashing right away. On the case-study Mac, swap was still 2,221.2 MB after cleanup and 0 MB after one reboot, and the SSD write gain also showed up only after that reboot.
</details>

<details>
<summary><b>How do I share my benchmark or report a new leak?</b></summary>

Open a [Benchmark Submission](https://github.com/rodrigomcps/mac-tune/issues/new?template=benchmark_submission.yml) or a [macOS Leak Report](https://github.com/rodrigomcps/mac-tune/issues/new?template=leak_report.yml), or read [`CONTRIBUTING.md`](./CONTRIBUTING.md).
</details>

<details>
<summary><b>Repository structure</b></summary>

```text
mac-tune/
├── AGENTS.md                     # Playbook for AI coding agents (invariants, matrix, 4 phases)
├── SKILL.md                      # Agent Skill definition
├── CLAUDE.md                     # Claude Code entrypoint
├── scripts/
│   ├── audit.sh                  # Read-only diagnostic audit
│   ├── benchmark.py              # Storage, memory and I/O benchmark + Markdown diff
│   ├── guard.sh                  # Optional LaunchDaemon guard against OS/Homebrew leaks
│   └── archive-offload.sh        # Verified zstd/gzip cold-data offload + Spotlight index
├── tests/                        # bash tests/run.sh: unit tests, fake-disk guard tests, archive round trip
├── benchmarks/
│   └── case-study-m4-air.json    # Sanitized 3-stage M4 Air dataset
├── assets/                       # Hero, workflow, terminal and benchmark SVGs (light/dark), social preview
├── .github/ISSUE_TEMPLATE/       # Bug, leak and benchmark forms
├── CONTRIBUTING.md
├── SECURITY.md
└── CHANGELOG.md
```
</details>

## Contributing

The most useful contributions are a new macOS leak with its exact path and proof that clearing it is safe ([Leak Report](https://github.com/rodrigomcps/mac-tune/issues/new?template=leak_report.yml)), and a before/after run from a Mac that isn't an M4 Air ([Benchmark Submission](https://github.com/rodrigomcps/mac-tune/issues/new?template=benchmark_submission.yml)). Bugs go to the [Bug Report](https://github.com/rodrigomcps/mac-tune/issues/new?template=bug_report.yml) form, unsafe paths to a [private security advisory](https://github.com/rodrigomcps/mac-tune/security/advisories/new), and the PR checklist is in [`CONTRIBUTING.md`](./CONTRIBUTING.md).

If mac-tune got your disk back, a star helps the next person with a full Mac find it.

## License

[MIT](./LICENSE)
