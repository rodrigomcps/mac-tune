# mac-tune

**Reclaim 50–100+ GB on macOS in under 30 minutes — without breaking cookies, logins, or apps.**

A zero-dependency diagnostic, benchmark, and regression-guard toolkit designed for **both humans and AI coding agents** (Claude Code, Codex, Cursor, Antigravity). Built to work across **Intel & Apple Silicon** Macs and **macOS 12 through 27+**.

<p>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/macOS-12%E2%80%9327%20%7C%20Intel%20%26%20Apple%20Silicon-black.svg" alt="macOS 12-27 Intel and Apple Silicon">
  <img src="https://img.shields.io/badge/dependencies-zero%20(bash%20%2B%20stdlib%20python3)-2ea043.svg" alt="Zero dependencies">
  <a href="./AGENTS.md"><img src="https://img.shields.io/badge/AI%20Agents-AGENTS.md%20%2B%20SKILL.md-8957e5.svg" alt="AI Agent Playbook"></a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/benchmark-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./assets/benchmark-light.svg">
  <img alt="Apple M4 Air before vs after benchmark results" src="./assets/benchmark-light.svg" width="100%">
</picture>

---

## Why `mac-tune`?

Most "Mac cleaner" apps either delete browser caches indiscriminately (logging you out of everything) or miss the real multi-gigabyte culprits hiding outside `~/Library/Caches` — like runaway macOS `uarpd` firmware leaks, stuck Photos Spotlight journals, unrotated Homebrew logs, hidden `/private/var/root/.Trash`, bloated SQLite freelists, and forgotten AI VM bundles.

`mac-tune` takes a **measure → diagnose → ask-first → verify → guard** approach:

- **Zero dependencies**: 4 small, readable scripts (`bash` + Python 3 stdlib, ~490 lines total). Inspect every line before running.
- **Benchmark-verified**: captures real APFS space, swap, memory pressure, `F_FULLFSYNC` NAND writes, `F_NOCACHE` reads, metadata IOPS, and SQLite WAL latency before and after.
- **Agent-native**: ships with [`AGENTS.md`](./AGENTS.md), [`SKILL.md`](./SKILL.md), and [`CLAUDE.md`](./CLAUDE.md) so any AI coding agent adapts automatically to your Mac model, chip, RAM, and macOS version.
- **Regression guard**: optional lightweight `LaunchDaemon` (`scripts/guard.sh`) stops OS and Homebrew leaks from refilling your SSD a week later.

---

## Real Case Study: Apple M4 Air (16 GB / 256 GB, macOS 27)

Every number below comes from a single real session on a daily-driver 256 GB MacBook Air M4 stuck at `0.42 GB` free (full reproducible JSON in [`benchmarks/case-study-m4-air.json`](./benchmarks/case-study-m4-air.json)):

| Metric | Before (27d uptime) | Post-Cleanup | Post-Reboot | Net Change |
| :--- | ---: | ---: | ---: | ---: |
| **APFS Free Space** | `0.42 GB` (0.17%) | `107.28 GB` | **`117.71 GB` (48.0%)** | **+117.29 GB (280×)** |
| **Data Volume Used** | `199.4 GiB` (100%) | `100.9 GiB` (51%) | **`94.2 GiB` (47%)** | **-52.8%** |
| **Inodes (Files)** | `3,132,376` | `2,092,602` | **`2,045,839`** | **-1.09M files** |
| **Swap Used** | `2,463.6 MB` | `2,221.2 MB` | **`0.0 MB`** | **-100%** |
| **Memory Free** | `53%` | `56%` | **`71%`** | **+18 pp** |
| **Compressed RAM** | `4,436.2 MB` | `4,096.4 MB` | **`2,535.9 MB`** | **-42.8%** |
| **Wired RAM** | `2,877.8 MB` | `2,761.0 MB` | **`1,884.2 MB`** | **-34.5%** |
| **3rd-Party Launchd Jobs** | `24` | `22` | **`17`** | **-7** |
| **Mounted DMGs** | `4` | `1` | **`0`** | **-4** |
| **Spotlight Indexing** | `read-only` (disk full) | `Indexing enabled` | **`Indexing enabled`** | **Restored** |
| **SSD Seq Write (`F_FULLFSYNC`)** | `1,355.3 MB/s` | `1,158.6 MB/s` | **`1,724.6 MB/s`** | **+27.3%** |
| **SSD Seq Read (`F_NOCACHE`)** | `15,501.1 MB/s` | `15,634.4 MB/s` | **`16,896.0 MB/s`** | **+9.0%** |
| **CPU Single-Core (SHA256+zlib)** | `879.9 MB/s` | `831.6 MB/s` | **`887.0 MB/s`** | **~unchanged** |

> **Why did SSD writes jump +27.3% while CPU stayed flat?**
> Because escaping an APFS SSD at 99.8% capacity eliminates NAND write amplification and swap thrashing — whereas software cleanup cannot magically overclock an M4 core. We publish the flat CPU metric intentionally so you can trust the numbers that did move.

---

## How It Works

```mermaid
flowchart LR
    A["1. Baseline<br/>benchmark.py + audit.sh"] --> B["2. Tier 1 Safe Wins<br/>OS leaks, logs, caches, DMGs"]
    B --> C["3. Tier 2 Ask-First<br/>Unused apps, SQLite VACUUM,<br/>verified zstd offload"]
    C --> D["4. Verify & Guard<br/>benchmark.py --compare<br/>+ optional guard.sh"]
```

---

## Quick Start — For AI Agents (Recommended)

Point Claude Code, Codex, Cursor, or Antigravity at this repo and let it adapt the playbook to your specific Mac:

```bash
git clone https://github.com/bleshs/mac-tune.git
cd mac-tune
```

Then paste this prompt into your agent:

> Follow `AGENTS.md` to safely audit and optimize this Mac. Start with read-only `benchmark.py --out /tmp/before.json` and `audit.sh`, apply only safe Tier 1 wins automatically, ask me before any Tier 2 action (apps, SQLite VACUUM, cold-data archive offload, login items), and finish with `benchmark.py --compare`.

Agents that support the [Agent Skills](https://agentskills.io) format can load [`SKILL.md`](./SKILL.md) directly.

---

## Quick Start — For Humans (CLI)

Every script is standalone and safe to inspect first:

```bash
# 1. Capture baseline metrics (read-only + 64 MB temp I/O test)
python3 scripts/benchmark.py --out /tmp/before.json

# 2. Run read-only diagnostic audit (works on Intel & Apple Silicon)
bash scripts/audit.sh

# 3. Preview what the regression guard would clean (read-only)
bash scripts/guard.sh --dry-run

# 4. (Optional) Install the lightweight 10-minute regression guard
sudo bash scripts/guard.sh --install
```

After cleanup (and a reboot if swap was > 1 GB), compare your real numbers:

```bash
python3 scripts/benchmark.py --out /tmp/after.json
python3 scripts/benchmark.py --compare /tmp/before.json /tmp/after.json
```

### Cold-Data Archive Offload (Keep Everything Spotlight-Searchable)

Move multi-year folders (old `~/Downloads`, completed projects, media) to an external SSD or NAS as a verified `.tar.zst` archive while keeping a plain-text Spotlight index locally in `~/Documents`:

```bash
# Pack, integrity-verify (zstd -t), and generate ~/Documents/archive-index-<label>.txt
bash scripts/archive-offload.sh pack ~/Downloads/old-2022 /Volumes/BackupSSD old-2022

# Search archived filenames instantly anytime (or via Spotlight)
bash scripts/archive-offload.sh search "invoice"
```

`archive-offload.sh` **never deletes the source folder automatically** — it verifies the archive first and prints the manual command once verified.

---

## Strict Safety Invariants

Both the scripts and [`AGENTS.md`](./AGENTS.md) enforce hard boundaries:

- **Never touches authentication or sessions**: browser `Cookies`, `Local Storage`, `Login Data`, `Sessions`, `IndexedDB`, `~/Library/Keychains`, `~/.ssh`, `~/.gnupg`, or cloud tokens.
- **Never silently deletes personal files**: `~/Desktop`, `~/Documents`, `~/Downloads`, `~/Pictures`, and `~/Movies` are untouched unless you explicitly approve or verify an archive offload.
- **Never compacts a live database**: SQLite `VACUUM` only runs after quitting the owning app, checking `pgrep`, and verifying `PRAGMA integrity_check` returns `ok`.
- **Never tampers with SIP or `/System`**: uses only standard macOS CLI tools (`diskutil`, `tmutil`, `hdiutil`, `launchctl`, `mdutil`, `sqlite3`).
- **Fully reversible guard**: `sudo bash scripts/guard.sh --uninstall` removes the `LaunchDaemon` cleanly in one command.

---

## How `mac-tune` Compares

| Tool | Focus | AI-Agent Playbook | Before/After Benchmarks | OS Leak Regression Guard | Dependencies |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **[Mole](https://github.com/tw93/Mole)** | All-in-one interactive TUI cleaner & app uninstaller | — | — | — | Go / Homebrew |
| **[Pearcleaner](https://github.com/alienator88/Pearcleaner)** | Native GUI app uninstaller & orphan finder | — | — | — | Swift GUI app |
| **[mac-cleanup-py](https://github.com/mac-cleanup/mac-cleanup-py)** | Modular CLI cache cleanup script | — | — | — | Python + pip/brew |
| **`mac-tune`** | **Diagnostic audit, verified benchmark, leak guard & AI playbook** | **`AGENTS.md` + `SKILL.md`** | **Built-in JSON + MD diff** | **Optional `LaunchDaemon`** | **Zero** |

`mac-tune` pairs well alongside tools like Pearcleaner or Mole when you want deeper root-cause diagnostics, verifiable before/after metrics, or an AI agent safely doing the heavy lifting.

---

## Honest Limitations & Trade-Offs

- **A reboot is still required to flush swap**: freeing 100 GB while running won't drop `vm.swapusage` to `0 MB` until macOS reboots and releases existing swap files and APFS purgeable blocks.
- **Results depend on what's actually wasting space**: a freshly formatted 1 TB Mac won't magically gain 100 GB; a 256 GB/512 GB Mac running low on space with runaway OS/log leaks or heavy dev/AI caches sees the largest gains.
- **No placebo tweaks**: `mac-tune` doesn't promise "10× faster CPU" or install fake "RAM boosters". Real responsiveness gains come from eliminating swap thrashing, APFS near-full write amplification, and stuck background daemons.

---

## Repository Structure

```text
mac-tune/
├── AGENTS.md                        # Adaptive optimization playbook for AI coding agents
├── SKILL.md                         # Agent Skill definition (Claude Code, Codex, Cursor, Antigravity)
├── CLAUDE.md                        # Claude Code quick entrypoint
├── scripts/
│   ├── audit.sh                     # Read-only universal macOS diagnostic audit
│   ├── benchmark.py                 # Zero-dependency storage, memory & I/O benchmark + MD diff
│   ├── guard.sh                     # Optional LaunchDaemon guard against OS/Homebrew leaks
│   └── archive-offload.sh           # Verified zstd/gzip cold-data offload + Spotlight index
├── benchmarks/
│   └── case-study-m4-air.json       # Sanitized 3-stage M4 Air benchmark dataset
└── assets/
    ├── benchmark-dark.svg           # GitHub dark-mode benchmark visual
    └── benchmark-light.svg          # GitHub light-mode benchmark visual
```

## License

[MIT](./LICENSE)
