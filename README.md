# mac-tune

**Audit, reclaim, and benchmark macOS storage & memory — safely, reversibly, and ready for AI agents.**

Zero dependencies · Intel & Apple Silicon · macOS 12–27+ · Built for **humans** and **AI coding agents** (Claude Code, Codex, Cursor, Antigravity).

<p>
  <a href="https://github.com/rodrigomcps/mac-tune/releases/latest"><img src="https://img.shields.io/github/v/release/rodrigomcps/mac-tune?sort=semver&color=2ea043" alt="Latest Release"></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/dependencies-zero%20(bash%20%2B%20stdlib%20python3)-1f6feb.svg" alt="Zero Dependencies">
  <a href="./SKILL.md"><img src="https://img.shields.io/badge/Agent%20Skill-AGENTS.md%20%2B%20SKILL.md-8957e5.svg" alt="Agent Skill"></a>
</p>

> **Verified real-world run (Apple M4 Air · 16 GB RAM · 256 GB SSD · macOS 27):**
> `0.42 GB → 117.7 GB` free APFS space (**280×**) · `2.46 GB → 0 MB` swap (**-100%**) · `53% → 71%` free RAM · `+27.3%` SSD `F_FULLFSYNC` write speed — with **zero** broken logins, sessions, or apps.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/benchmark-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./assets/benchmark-light.svg">
  <img alt="Apple M4 Air before vs after mac-tune benchmark results" src="./assets/benchmark-light.svg" width="100%">
</picture>

---

## Why `mac-tune` Exists

When macOS "System Data" silently swallows 100+ GB on a 256 GB or 512 GB Mac, generic cleaner apps either nuke browser state indiscriminately or completely miss the real root causes:

- Runaway OS firmware updater caches (`/private/var/db/accessoryupdater/uarpd/assets` leaking **20–30+ GB/day**)
- Stuck Photos Spotlight journals (`SpotlightKnowledgeEvents/.../cs_pc_c` ballooning to **10–15+ GB**)
- Unrotated Homebrew service logs (`/opt/homebrew/var/log/*.log` growing to **20+ GB**)
- Hidden `/private/var/root/.Trash`, orphaned AI VM bundles, and dead SQLite freelists holding gigabytes of empty pages

`mac-tune` replaces blind cleanup with an inspectable **measure → diagnose → ask-first → verify → guard** workflow:

- **Zero dependencies**: 4 small, readable scripts (`bash` + Python 3 stdlib, ~500 lines total). Read every line before running.
- **Real before/after benchmarks**: measures APFS space, swap, memory pressure, `F_FULLFSYNC` NAND writes, `F_NOCACHE` reads, metadata IOPS, and SQLite WAL latency.
- **Agent-native playbook**: ships with [`AGENTS.md`](./AGENTS.md), [`SKILL.md`](./SKILL.md), and [`CLAUDE.md`](./CLAUDE.md) so AI coding agents automatically adapt to your Mac's chip, RAM, SSD size, and macOS version.
- **Regression guard**: optional lightweight `LaunchDaemon` (`scripts/guard.sh`) stops recurring OS and Homebrew leaks from refilling your SSD a week later.

---

## Quick Start — For AI Agents (30 Seconds)

Clone the repo and point **Claude Code**, **Codex**, **Cursor**, or **Antigravity** at [`AGENTS.md`](./AGENTS.md):

```bash
git clone https://github.com/rodrigomcps/mac-tune.git && cd mac-tune
```

Paste this prompt into your agent:

> Follow `AGENTS.md` to safely audit and optimize this Mac. Start with read-only `benchmark.py --out /tmp/before.json` and `audit.sh`, apply only safe Tier 1 wins automatically, ask me before any Tier 2 action (apps, SQLite VACUUM, cold-data archive offload, login items), and finish with `benchmark.py --compare`.

Tools supporting the [Agent Skills](https://agentskills.io) standard can load [`SKILL.md`](./SKILL.md) directly.

---

## Quick Start — For Humans (CLI)

Every script is standalone, non-destructive by default, and safe to inspect:

```bash
# 1. Capture baseline metrics (read-only + 64 MB temp I/O test)
python3 scripts/benchmark.py --out /tmp/before.json

# 2. Run read-only diagnostic audit (Intel & Apple Silicon)
bash scripts/audit.sh

# 3. Preview what the leak guard would clean (read-only dry run)
bash scripts/guard.sh --dry-run

# 4. (Optional) Install the lightweight 10-minute leak guard
sudo bash scripts/guard.sh --install
```

After cleanup (and a reboot if swap exceeded 1 GB), print your Markdown before/after diff:

```bash
python3 scripts/benchmark.py --out /tmp/after.json
python3 scripts/benchmark.py --compare /tmp/before.json /tmp/after.json
```

### Spotlight-Indexed Cold Archive Offload

Compress multi-year folders (old `~/Downloads`, completed projects, media) to an external SSD or NAS as a verified `.tar.zst` archive while keeping every filename instantly searchable via Spotlight locally:

```bash
# Archive + verify integrity (zstd -t) + write ~/Documents/archive-index-<label>.txt
bash scripts/archive-offload.sh pack ~/Downloads/old-2022 /Volumes/BackupSSD old-2022

# Search archived filenames anytime (CLI or macOS Spotlight)
bash scripts/archive-offload.sh search "invoice"
```

`archive-offload.sh` **never deletes your source folder automatically** — it verifies archive integrity first and lets you delete manually once satisfied.

---

## How It Works

```mermaid
flowchart LR
    A["1. Baseline<br/>benchmark.py + audit.sh"] --> B["2. Tier 1 Safe Wins<br/>OS leaks, logs, caches, DMGs"]
    B --> C["3. Tier 2 Ask-First<br/>Unused apps, SQLite VACUUM,<br/>verified zstd offload"]
    C --> D["4. Verify & Guard<br/>benchmark.py --compare<br/>+ optional guard.sh"]
```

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
> Escaping an APFS SSD at 99.8% capacity eliminates NAND write amplification and swap thrashing — whereas software cleanup cannot overclock an M4 core. We publish the flat CPU metric intentionally so you can trust the numbers that did move.

---

## Safety Guarantees

Both the scripts and [`AGENTS.md`](./AGENTS.md) enforce strict boundaries:

- **Zero touched credentials or sessions**: never deletes browser `Cookies`, `Local Storage`, `Login Data`, `Sessions`, `IndexedDB`, `~/Library/Keychains`, `~/.ssh`, `~/.gnupg`, or cloud tokens.
- **Zero silent deletions of user files**: `~/Desktop`, `~/Documents`, `~/Downloads`, `~/Pictures`, and `~/Movies` are untouched without explicit confirmation or verified archive integrity.
- **Zero live database corruption**: SQLite `VACUUM` only runs after quitting the owning app, confirming via `pgrep`, and verifying `PRAGMA integrity_check` returns `ok`.
- **Zero SIP or `/System` tampering**: relies strictly on standard macOS CLI tools (`diskutil`, `tmutil`, `hdiutil`, `launchctl`, `mdutil`, `sqlite3`).
- **One-command uninstall**: `sudo bash scripts/guard.sh --uninstall` removes the `LaunchDaemon` cleanly.

---

## How `mac-tune` Compares

| Tool | Primary Focus | AI-Agent Playbook | Before/After Benchmarks | OS Leak Regression Guard | Dependencies |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **[Mole](https://github.com/tw93/Mole)** | All-in-one interactive TUI cleaner & uninstaller | — | — | — | Go / Homebrew |
| **[Pearcleaner](https://github.com/alienator88/Pearcleaner)** | Native GUI app uninstaller & orphan finder | — | — | — | Swift GUI app |
| **[mac-cleanup-py](https://github.com/mac-cleanup/mac-cleanup-py)** | Modular CLI cache cleanup script | — | — | — | Python + pip/brew |
| **`mac-tune`** | **Root-cause audit, verified benchmark, leak guard & AI playbook** | **`AGENTS.md` + `SKILL.md`** | **Built-in JSON + MD diff** | **Optional `LaunchDaemon`** | **Zero** |

`mac-tune` pairs well alongside Pearcleaner or Mole when you want deeper root-cause diagnostics, verifiable before/after metrics, or an AI agent safely doing the heavy lifting.

---

## Frequently Asked Questions

### Why is macOS "System Data" taking up 100+ GB on my Mac?
Common hidden culprits include macOS `uarpd/assets` accessory firmware leaks, stuck Photos `SpotlightKnowledgeEvents` journals, unrotated Homebrew service logs, local Time Machine snapshots, `/private/var/root/.Trash`, Xcode `DerivedData`/`CoreSimulator`, and AI VM bundles. Run `bash scripts/audit.sh` to pinpoint which ones affect your machine in under 15 seconds.

### What is the macOS `uarpd/assets` storage leak?
On recent macOS releases (notably macOS 26/27 builds), `uarpassetmanagerd` / `accessoryupdaterd` can repeatedly accumulate multi-gigabyte firmware payload caches inside `/private/var/db/accessoryupdater/uarpd/assets` — sometimes filling 20–30+ GB per day. `scripts/guard.sh` monitors that directory and clears it safely whenever it exceeds 512 MB.

### Does `mac-tune` work on Intel Macs and older macOS versions?
Yes. Every script auto-detects `arm64` vs `x86_64`, Homebrew paths (`/opt/homebrew` vs `/usr/local`), VM page size (`16 KB` vs `4 KB`), APFS/Data volume layout, and macOS 12–27+.

### Why do I still see swap used right after freeing 100 GB?
macOS keeps encrypted swap files and APFS purgeable blocks allocated until a clean reboot. Freeing disk space stops new thrashing immediately; one reboot drops swap to `0 MB` and unlocks the full SSD write-speed gain.

### How can I share my own Mac's benchmark or report a new macOS leak?
Open a [Benchmark Submission](https://github.com/rodrigomcps/mac-tune/issues/new?template=benchmark_submission.yml) or [macOS Leak Report](https://github.com/rodrigomcps/mac-tune/issues/new?template=leak_report.yml), or see [`CONTRIBUTING.md`](./CONTRIBUTING.md).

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
    ├── benchmark-light.svg          # GitHub light-mode benchmark visual
    └── social-preview.png           # 1280x640 Open Graph preview image
```

---

If `mac-tune` helped you reclaim space or diagnose a runaway Mac, consider starring the repository so others can find it — and feel free to submit your Mac's before/after benchmark!

## License

[MIT](./LICENSE)
