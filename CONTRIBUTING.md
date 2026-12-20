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

## Add an AI tool in about 10 minutes

Good first contribution, and you only need a Mac where the tool is installed. Pick an open [`agent-support`](https://github.com/rodrigomcps/mac-tune/issues?q=is%3Aopen+label%3Aagent-support) issue or [request a new tool](https://github.com/rodrigomcps/mac-tune/issues/new?template=agent_support.yml).

1. Find the folder on your Mac and measure it: `du -sh "<folder>"`. Check what the tool keeps there, and whether it rebuilds it or loses user data (history, settings, models).
2. Add one row to [`scripts/paths.tsv`](./scripts/paths.tsv) (columns are tab-separated):
   `my_tool_cache	2	100	user	no	no	~/Library/Caches/my-tool	My Tool cache. Review with My Tool closed`
   Use tier `1` only for caches the tool rebuilds by itself. Keep `guard` as `no`: AI tool folders are reported, never cleaned automatically.
3. Add the same id with a short label to `AGENTS` in [`scripts/check.py`](./scripts/check.py) so it appears under **AI tools** in the report.
4. Run `bash tests/run.sh`. `test_ai_tools_are_registered_review_only` checks that both entries match.
5. In the pull request, paste the `du -sh` output, your macOS version and the tool version. Remove your username from paths.

## Pull Request Checklist

- [ ] `bash tests/run.sh` passes. It checks syntax, runs the unit tests, the archive round trip and the guard against a fake disk tree, plus `shellcheck -S warning` when ShellCheck is installed, and it only writes to temporary folders. Where `sudo` works without a password (CI), it also runs the guard as root against the fake tree.
- [ ] On a Mac, `/bin/bash tests/run.sh --live` passes too (`audit.sh`, `guard.sh --dry-run` and a small benchmark; nothing is deleted).
- [ ] A new behaviour or bug fix comes with a test in `tests/`.
- [ ] Zero third-party dependencies added.
- [ ] Zero destructive defaults — any cleanup action must be read-only by default, gated by `--dry-run`, or clearly Tier 2 ask-first in `AGENTS.md`.
- [ ] Zero personal paths, usernames, IPs, or hostnames in committed files.
