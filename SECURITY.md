# Security Policy

`mac-tune` operates on system paths and optional root `LaunchDaemon` jobs, so safety and transparency are top priorities.

## Security Principles

- Every script is plain-text, zero-dependency, and inspectable before execution.
- No network calls, telemetry, or remote binary downloads occur anywhere in `scripts/`.
- `scripts/guard.sh` only cleans explicitly bounded, regenerable system/log/cache paths and never uses unquoted glob expansion or arbitrary `eval`.

## Reporting a Vulnerability or Unsafe Path

If you discover a symlink attack vector, unsafe shell expansion, privilege escalation risk, or a path that could cause unintended data loss on any macOS version:

1. Please **do not** disclose an exploitable issue publicly before a fix is ready.
2. Open a [GitHub Private Security Advisory](https://github.com/rodrigomcps/mac-tune/security/advisories/new) with reproduction steps and affected macOS version.
3. We aim to acknowledge reports within 48 hours and ship a verified fix promptly.
