# Contributing to `mac-tune`

Contributions that make macOS diagnostics sharper, safer, or more portable across Intel and Apple Silicon Macs are very welcome!

## High-Impact Ways to Contribute

1. **Report a Newly Discovered macOS Storage Leak**
   - Use the [Leak Report issue template](https://github.com/rodrigomcps/mac-tune/issues/new?template=leak_report.yml).
   - Include the exact path, macOS version/build, owning daemon, and proof that clearing it is 100% safe and regenerable.
2. **Submit a Real Before/After Benchmark Case Study**
   - Run `python3 scripts/benchmark.py --out before.json` before optimization and `--out after.json` post-reboot.
   - Scrub any personal paths/hostnames and open a PR adding `benchmarks/case-study-<model>.json` or post via the [Benchmark Submission template](https://github.com/rodrigomcps/mac-tune/issues/new?template=benchmark_submission.yml).
3. **Improve Portability or Agent Playbook Guidance**
   - Keep all scripts **zero-dependency** (`bash` + Python 3 stdlib only).
   - Preserve all 5 Safety Invariants in [`AGENTS.md`](./AGENTS.md).

## Pull Request Checklist

- [ ] `bash tests/run.sh` passes. It checks syntax, runs the unit tests, the archive round trip and the guard against a fake disk tree, plus `shellcheck -S warning` when ShellCheck is installed, and it only writes to temporary folders. Where `sudo` works without a password (CI), it also runs the guard as root against the fake tree.
- [ ] On a Mac, `/bin/bash tests/run.sh --live` passes too (`audit.sh`, `guard.sh --dry-run` and a small benchmark; nothing is deleted).
- [ ] A new behaviour or bug fix comes with a test in `tests/`.
- [ ] Zero third-party dependencies added.
- [ ] Zero destructive defaults — any cleanup action must be read-only by default, gated by `--dry-run`, or clearly Tier 2 ask-first in `AGENTS.md`.
- [ ] Zero personal paths, usernames, IPs, or hostnames in committed files.
