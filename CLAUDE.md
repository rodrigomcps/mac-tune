# CLAUDE.md

Read and follow [`AGENTS.md`](./AGENTS.md) for all macOS diagnostic, cleanup, benchmarking, and regression-guard tasks.

Quick commands:
- Baseline: `python3 scripts/benchmark.py --out /tmp/mactune-before.json && bash scripts/audit.sh`
- Compare: `python3 scripts/benchmark.py --compare /tmp/mactune-before.json /tmp/mactune-after.json`
- Preview guard: `bash scripts/guard.sh --dry-run`
- Verified archive offload: `bash scripts/archive-offload.sh pack <src> <dest> [label]`
