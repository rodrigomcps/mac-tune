---
name: mac-tune
description: Safely diagnose, optimize, benchmark, and guard macOS storage, memory, swap, and I/O performance on any Intel or Apple Silicon Mac without breaking cookies, logins, or apps.
---

# mac-tune Skill

Use this skill whenever the user asks to free disk space, fix slowness/swap thrashing, investigate runaway macOS daemons or leaks, compact bloated SQLite databases, archive cold folders, or benchmark a Mac before and after optimization.

## Workflow

1. **Read [`AGENTS.md`](./AGENTS.md)** and follow its safety invariants and 4-phase protocol strictly.
2. **Baseline first (read-only)**:
   ```bash
   python3 scripts/benchmark.py --out /tmp/mactune-before.json
   bash scripts/audit.sh
   ```
3. **Adapt to the machine** (Intel vs Apple Silicon, macOS version, SSD size, RAM/swap pressure).
4. **Execute Tier 1 safe wins** (system leaks, unrotated logs, root Trash, mounted DMGs, regenerable caches). Never delete browser cookies, logins, Keychains, or personal files without consent.
5. **Propose Tier 2 ask-first wins** with exact sizes (unused apps/SDKs, offline SQLite `VACUUM`, `scripts/archive-offload.sh` for cold multi-year data, login items).
6. **Verify & guard**:
   ```bash
   python3 scripts/benchmark.py --out /tmp/mactune-after.json
   python3 scripts/benchmark.py --compare /tmp/mactune-before.json /tmp/mactune-after.json
   bash scripts/guard.sh --dry-run
   ```
   Offer `sudo bash scripts/guard.sh --install` if runaway OS/Homebrew leaks were detected, and recommend a reboot if swap exceeded 1 GB.
