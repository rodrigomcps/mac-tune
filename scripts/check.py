"""Lightweight local check. Only storage measurements reach the share card."""
import argparse
import html
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import benchmark

HERE = Path(__file__).resolve().parent
AGENTS = {
    "claude_debug": "Claude Code debug logs",
    "claude_versions": "Claude Code versions (includes current)",
    "claude_projects": "Claude Code session history",
    "claude_file_history": "Claude Code checkpoints",
    "claude_vm_bundles": "Claude virtual machines",
    "claude_desktop_cache": "Claude desktop web cache",
    "claude_desktop_code": "Claude desktop copy of Claude Code",
    "claude_desktop_code_vm": "Claude desktop copy of Claude Code (VM)",
    "claude_desktop_logs": "Claude desktop logs",
    "codex_logs": "Codex logs",
    "codex_cache": "Codex cache",
    "codex_sessions": "Codex session history",
    "cursor_cache": "Cursor browser cache",
    "ollama_models": "Ollama models",
    "lmstudio_models": "LM Studio models",
    "huggingface_cache": "Hugging Face downloads",
}


def snapshot():
    audit = json.loads(subprocess.check_output(
        ["/bin/bash", str(HERE / "audit.sh"), "--fast", "--json"], text=True))
    return {"disk": benchmark.disk_metrics(), "memory": benchmark.memory_metrics(),
            "power": benchmark.power_metrics(), "skipped": len(audit["skipped"]),
            "areas": {item["id"]: item["size_mb"] for item in audit["findings"]}}


def number(obj, field):
    value = benchmark._dig(obj, field)
    if type(value) in (float, int) and math.isfinite(value) and 0 <= value < 1e9:
        return value
    return None


def storage(obj):
    total = number(obj, "disk.container_total_gb")
    free = number(obj, "disk.container_free_gb")
    if not total or free is None or free > total:
        raise ValueError("Missing or invalid disk measurements. Check mac-tune doctor.")
    return total, free


def card(before, after, demo=False):
    total, free = storage(after)
    rows = [("Free now", free)]
    summary = f"{free:,.2f} GB free"
    if before is not None:
        old_total, old = storage(before)
        if old_total != total:
            raise ValueError("Different disk capacities. Use a snapshot from this Mac.")
        rows = [("Before", old), ("After", free)]
        delta = round(free - old, 2)
        direction = "more" if delta > 0 else "less"
        summary = f"{abs(delta):,.2f} GB {direction} free" if delta else "No change in free space"
    bars = []
    for i, (label, amount) in enumerate(rows):
        y = 247 + i * 76
        w = round(594 * amount / total, 2)
        fill = "#92acc8" if i == 0 and before is not None else "#65e5bd"
        bars.append(f'<text x="60" y="{y}">{label}</text>'
                    f'<rect x="226" y="{y-24}" width="594" height="24" rx="8" fill="#28384d"/>'
                    f'<rect x="226" y="{y-24}" width="{w}" height="24" rx="8" fill="{fill}"/>'
                    f'<text x="1088" y="{y}" text-anchor="end">{amount:,.2f} GB</text>')
    note = ("M4 Air example  /  Cleanup, archiving and restart" if demo else
            "Measured change in free space" if before is not None else "Storage snapshot")
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1152" height="444" viewBox="0 0 1152 444">
<title>{summary}</title>
<rect width="1152" height="444" rx="32" fill="#0e1929"/>
<g fill="#eaf3ff" font-family="Helvetica Neue,Arial,sans-serif" font-size="32">
<path d="M60 66h16l10-25 16 42 10-17h19" fill="none" stroke="#65e5bd" stroke-width="6" stroke-linejoin="round"/>
<text x="149" y="74" font-weight="bold">mac-tune</text>
<text x="1088" y="73" text-anchor="end" font-size="24" fill="#afc1d9">github.com/rodrigomcps/mac-tune</text>
<text x="58" y="165" font-size="64" font-weight="bold">{summary}</text>
{''.join(bars)}
<text x="60" y="398" font-size="26" fill="#afc1d9">{note}</text>
</g></svg>"""
    return summary, svg


def details(before, after):
    def fmt(data, key, unit):
        val = number(data, key)
        return "—" if val is None else f"{val:,.2f} {unit}"

    def metric(name, key, unit):
        old = f'<td>{fmt(before, key, unit)}</td>' if before is not None else ""
        return f'<tr><th>{name}</th>{old}<td>{fmt(after, key, unit)}</td></tr>'

    def section(title, rows, note):
        if not rows:
            return ""
        cols = "<th>Before</th><th>After</th>" if before is not None else "<th>Now</th>"
        return (f'<section><h2>{title}</h2><table><thead><tr><th>Measurement</th>{cols}</tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table><p>{note}</p></section>')

    parts = []
    if "example" in after:
        rows = "".join(f'<tr><th>{html.escape(item["category"])}</th><td>{item["gb"]:.1f} GB</td></tr>'
                       for item in after["example"])
        parts.append(f'<section><h2>What changed on this M4 Air</h2><table>{rows}</table>'
                     '<p>These are approximate amounts handled, including files moved off the Mac. '
                     'The card shows the net change measured on disk.</p></section>')
    areas = after.get("areas", {})
    keys = set(areas) | set((before or {}).get("areas", {}))
    for ai, title in [(True, "AI tools"), (False, "Storage to review")]:
        rows = [metric(html.escape(AGENTS.get(k, k.replace("_", " ").capitalize())), "areas." + k, "MiB")
                for k in sorted(keys, key=lambda k: (-areas.get(k, 0), k)) if (k in AGENTS) == ai]
        parts.append(section(title, rows, "Folder sizes include files in use. Review before deleting anything. "
                             "A dash can mean missing, inaccessible or below the scan threshold."))
    parts.append(section("Memory", [metric("Swap in use", "memory.swap_used_mb", "MiB"),
                                    metric("Compressed RAM", "memory.compressed_mb", "MiB")],
                         "A restart can reduce swap. These readings alone cannot tell you if apps run faster."))
    if after.get("power"):
        parts.append(section("Battery during sleep", [
            metric("Time asleep on battery", "power.sleep_battery_hours", "h"),
            metric("Charge lost per hour", "power.sleep_drain_pct_per_hr_24h", "%"),
            metric("Background wakes", "power.darkwake_count", "")],
            "A dash means unavailable. Sleep drain uses the past 24 hours. Compare separate days with "
            "at least six hours asleep on battery each. Run <code>mac-tune battery</code> for causes."))
    else:
        parts.append("<p>Battery data unavailable for this snapshot.</p>")
    return "".join(parts)


def main():
    parser = argparse.ArgumentParser(description="Review storage, memory and sleep without changing settings.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--since", type=Path, help="snapshot.json from a previous check on this Mac")
    group.add_argument("--demo", action="store_true", help="use the bundled M4 Air case, no system scan")
    parser.add_argument("--open", action="store_true", help="open the report in your browser on macOS")
    parser.add_argument("--out", type=Path, help="new report directory (must not already exist)")
    args = parser.parse_args()
    before = None
    if args.demo:
        case = json.loads((HERE.parent / "benchmarks/case-study-m4-air.json").read_text(encoding="utf-8"))
        stages = case["stages"]
        before, after = stages["before"], stages["post_reboot"]
        after["example"] = case["space_reclaimed_breakdown_gb"]
        note = ("Example only · MacBook Air M4. Free space rose to 107.28 GB after cleanup and archiving, "
                "then to 117.71 GB after a restart. Your Mac was not scanned.")
    else:
        if sys.platform != "darwin":
            parser.exit(3, "Live checks require macOS. Try mac-tune check --demo.\n")
        if args.since:
            before = json.loads(args.since.read_text(encoding="utf-8"))
            storage(before)
            if "example" in before:
                parser.error("Use a live snapshot, not an example.")
        after = snapshot()
        note = f'Nothing deleted. No settings changed. Checks skipped: {after["skipped"]}.'
        if not after["areas"]:
            note += " No folders reported above the scan thresholds."
    summary, svg = card(before, after, args.demo)
    template = (HERE / "check.html").read_text(encoding="utf-8")
    page = template.replace("{{card}}", svg).replace("{{note}}", note).replace("{{details}}", details(before, after))
    if args.out:
        dest = args.out.absolute()
        dest.mkdir(mode=0o700)
    else:
        base = Path.home() / "Library/Application Support/mac-tune/Reports"
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        dest = Path(tempfile.mkdtemp(prefix="check-", dir=str(base)))
    for name, body in [("report.html", page), ("share.svg", svg), ("snapshot.json", json.dumps(after, indent=2))]:
        (dest / name).write_text(body, encoding="utf-8")
    print(summary + ". " + note)
    for label, name in [("Report", "report.html"), ("Share", "share.svg"), ("Snapshot", "snapshot.json")]:
        print(f"{label}: {dest / name}")
    if args.open and sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", str(dest / "report.html")], check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, TypeError, AttributeError, OverflowError) as exc:
        sys.exit(f"mac-tune check: {exc}")
