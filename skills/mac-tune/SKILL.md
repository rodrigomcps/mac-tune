---
name: mac-tune
description: Read-only macOS forensics for battery sleep drain (DarkWake storms, Power Nap, tcpkeepalive, cloud-sync overlap), System Data disk leaks, swap thrashing, and verified before/after benchmarks on Intel and Apple Silicon without breaking cookies, logins, or apps.
---

# mac-tune Skill

Use this skill whenever the user asks why their Mac battery is dying in sleep or draining fast unplugged, why their MacBook gets hot in a bag, why "System Data" is huge, how to free disk space safely, fix slowness or swap thrashing, investigate runaway macOS daemons or leaks, compact bloated SQLite databases, archive cold folders, or benchmark a Mac before and after optimization.

## Workflow

1. **Read `AGENTS.md`** in the repository root and follow its 7 safety invariants and 4-phase protocol strictly.
2. **Baseline first (read-only)**:
   ```bash
   mac-tune battery --json > /tmp/mactune-battery-before.json
   mac-tune benchmark --out /tmp/mactune-before.json
   mac-tune audit
   ```
   *(Without installing: `python3 scripts/power.py`, `python3 scripts/benchmark.py`, `bash scripts/audit.sh`.)*
3. **Adapt to the machine** (Intel vs Apple Silicon, laptop vs desktop, macOS version, SSD size, RAM/swap pressure, Full Disk Access status).
4. **Execute Tier 1 safe wins** (system disk leaks, unrotated logs, root Trash, mounted DMGs, regenerable caches). Never delete browser cookies, logins, Keychains, or personal files without consent. Never silently change power settings or sync topology.
5. **Propose Tier 2 ask-first wins** with exact sizes or trade-offs:
   - Battery/sleep fixes: show the reversible `pmset -b` FIX block with `# undo:` lines (`mac-tune battery --apply-safe` only applies Tier 1 `powernap`/`proximitywake`/`displaysleep` with automatic backup; `tcpkeepalive 0` always requires explicit user consent because it pauses Find My / push during sleep).
   - Disk wins: CloudKit `com.apple.bird` (only after verifying `brctl status` is idle), Aerial wallpapers (`idleassetsd`), Docker/OrbStack/Ollama, unused apps/SDKs, offline SQLite `VACUUM`, `mac-tune archive pack`, and login items.
6. **Verify & guard**:
   ```bash
   mac-tune benchmark --out /tmp/mactune-after.json
   mac-tune compare /tmp/mactune-before.json /tmp/mactune-after.json
   mac-tune guard --dry-run
   ```
   Offer `sudo mac-tune guard --install` if runaway OS/Homebrew leaks were detected, recommend a clean reboot if swap exceeded 1 GB, and re-check `mac-tune battery --hours 48` after 24–48 h of normal unplugged use to verify sleep-drain reduction.
