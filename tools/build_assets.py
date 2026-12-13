#!/usr/bin/env python3
"""Generate terminal and social-preview SVGs from real tool output against committed fixtures.

Zero third-party dependencies (Python 3.8+ stdlib only).
Run `python3 tools/build_assets.py` to regenerate assets/, or `--check` in CI to verify they match.
"""
import argparse
import html
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(REPO, "assets")
POWER_PY = os.path.join(REPO, "scripts", "power.py")
BENCH_PY = os.path.join(REPO, "scripts", "benchmark.py")
M4_FIXTURE = os.path.join(REPO, "tests", "fixtures", "power", "m4-27.0.1")
CASE_STUDY = os.path.join(REPO, "benchmarks", "case-study-m4-air.json")

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "card": "#161b22",
        "border": "#30363d",
        "fg": "#e6edf3",
        "muted": "#8b949e",
        "green": "#3fb950",
        "red": "#f85149",
        "amber": "#d29922",
        "blue": "#58a6ff",
        "highlight_bg": "rgba(63,185,80,0.13)",
        "warn_bg": "rgba(248,81,73,0.13)",
        "dot_r": "#ff5f56",
        "dot_y": "#ffbd2e",
        "dot_g": "#27c93f",
    },
    "light": {
        "bg": "#ffffff",
        "card": "#f6f8fa",
        "border": "#d0d7de",
        "fg": "#1f2328",
        "muted": "#59636e",
        "green": "#1a7f37",
        "red": "#cf222e",
        "amber": "#9a6700",
        "blue": "#0969da",
        "highlight_bg": "rgba(26,127,55,0.10)",
        "warn_bg": "rgba(207,34,46,0.09)",
        "dot_r": "#ff5f56",
        "dot_y": "#ffbd2e",
        "dot_g": "#27c93f",
    },
}


def run_battery_fixture():
    out = subprocess.check_output(
        [sys.executable, POWER_PY, "--fixture-dir", M4_FIXTURE, "--hours", "48"],
        text=True,
    )
    return [ln.rstrip() for ln in out.splitlines() if ln.strip() or True]


def run_compare_case_study():
    with open(CASE_STUDY, encoding="utf-8") as f:
        stages = json.load(f)["stages"]
    with tempfile.TemporaryDirectory() as tmp:
        before = os.path.join(tmp, "before.json")
        after = os.path.join(tmp, "after.json")
        with open(before, "w", encoding="utf-8") as fb:
            json.dump(stages["before"], fb)
        with open(after, "w", encoding="utf-8") as fa:
            json.dump(stages["post_reboot"], fa)
        out = subprocess.check_output(
            [sys.executable, BENCH_PY, "--compare", before, after],
            text=True,
        )
    return [ln.rstrip() for ln in out.splitlines()]


def _line_color(line, theme):
    if "✗" in line or "OVERLAP:" in line:
        return theme["red"]
    if line.startswith("FIX (") or line.startswith("  sudo pmset -b"):
        return theme["green"]
    if line.startswith("  # or:") or line.startswith("         hint:"):
        return theme["muted"]
    if line.startswith("mac-tune "):
        return theme["blue"]
    if "| better |" in line:
        return theme["fg"]
    return theme["fg"]


def render_terminal_svg(title_text, cmd_lines, body_lines, mode, width=1280, font_size=19, line_h=30):
    t = THEMES[mode]
    pad_x = 40
    header_h = 52
    top_pad = header_h + 36
    # Trim trailing empty lines
    lines = list(body_lines)
    while lines and not lines[-1].strip():
        lines.pop()

    # Clamp very long lines cleanly without breaking truthfulness
    max_chars = int((width - 2 * pad_x) / (font_size * 0.605))
    clipped = []
    for ln in lines:
        if len(ln) > max_chars:
            clipped.append(ln[: max_chars - 1] + "…")
        else:
            clipped.append(ln)

    total_rows = len(cmd_lines) + 1 + len(clipped)
    height = top_pad + total_rows * line_h + 28

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-labelledby="t">',
        f'  <title id="t">{html.escape(title_text)}</title>',
        '  <defs><style>.m{font-family:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,"Liberation Mono",monospace}.s{font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",Helvetica,Arial,sans-serif}</style></defs>',
        f'  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" fill="{t["card"]}" stroke="{t["border"]}"/>',
        f'  <rect x="0.5" y="0.5" width="{width - 1}" height="{header_h}" rx="12" fill="{t["bg"]}" stroke="{t["border"]}"/>',
        f'  <rect x="1" y="{header_h - 12}" width="{width - 2}" height="12" fill="{t["bg"]}"/>',
        f'  <line x1="1" y1="{header_h}" x2="{width - 1}" y2="{header_h}" stroke="{t["border"]}"/>',
        f'  <circle cx="28" cy="26" r="6.5" fill="{t["dot_r"]}"/>',
        f'  <circle cx="50" cy="26" r="6.5" fill="{t["dot_y"]}"/>',
        f'  <circle cx="72" cy="26" r="6.5" fill="{t["dot_g"]}"/>',
        f'  <text x="{width // 2}" y="31" text-anchor="middle" class="m" font-size="14" fill="{t["muted"]}">{html.escape(title_text)}</text>',
    ]

    y = top_pad
    for idx, cmd in enumerate(cmd_lines):
        if idx == 0:
            parts.append(
                f'  <text x="{pad_x}" y="{y}" class="m" font-size="{font_size}" font-weight="600" fill="{t["fg"]}" xml:space="preserve">'
                f'<tspan fill="{t["green"]}" font-weight="700">$ </tspan>{html.escape(cmd)}</text>'
            )
        else:
            parts.append(
                f'  <text x="{pad_x}" y="{y}" class="m" font-size="{font_size}" font-weight="600" fill="{t["fg"]}" xml:space="preserve">{html.escape(cmd)}</text>'
            )
        y += line_h

    y += int(line_h * 0.65)
    for ln in clipped:
        if "✗ critical" in ln or "OVERLAP:" in ln:
            parts.append(
                f'  <rect x="{pad_x - 14}" y="{y - font_size - 2}" width="{width - 2 * pad_x + 28}" height="{line_h}" rx="6" fill="{t["warn_bg"]}"/>'
            )
        elif "| APFS Free Space |" in ln or "| Swap Used |" in ln:
            parts.append(
                f'  <rect x="{pad_x - 14}" y="{y - font_size - 2}" width="{width - 2 * pad_x + 28}" height="{line_h}" rx="6" fill="{t["highlight_bg"]}"/>'
            )
        color = _line_color(ln, t)
        weight = ' font-weight="600"' if ("OVERLAP:" in ln or "✗ critical" in ln or ln.startswith("FIX (")) else ""
        parts.append(
            f'  <text x="{pad_x}" y="{y}" class="m" font-size="{font_size}"{weight} fill="{color}" xml:space="preserve">{html.escape(ln)}</text>'
        )
        y += line_h

    parts.append("</svg>\n")
    return "\n".join(parts)


def render_social_preview_svg():
    # Clean 1280x640 social preview grounded strictly in real M4 forensics
    return '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 640" width="1280" height="640" role="img" aria-label="mac-tune. Read-only Mac forensics: 102 DarkWakes vs 17 user wakes, 117.7 GB APFS free space recovered, 0 MB swap. Zero dependencies. brew install rodrigomcps/tap/mac-tune.">
  <defs>
    <style>
      .s { font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Helvetica, Arial, sans-serif; }
      .m { font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace; }
    </style>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0d1117"/>
      <stop offset="100%" stop-color="#131922"/>
    </linearGradient>
  </defs>
  <rect width="1280" height="640" fill="url(#bg)"/>
  <rect x="32" y="32" width="1216" height="576" rx="18" fill="#161b22" stroke="#30363d" stroke-width="1.5"/>

  <!-- Top badge + repo link -->
  <rect x="76" y="74" width="322" height="36" rx="18" fill="#0d1117" stroke="#30363d"/>
  <circle cx="98" cy="92" r="5" fill="#3fb950"/>
  <text x="114" y="97" class="m" font-size="14" font-weight="600" fill="#8b949e">READ-ONLY MAC FORENSICS · MIT</text>
  <text x="1204" y="97" text-anchor="end" class="m" font-size="16" fill="#8b949e">github.com/rodrigomcps/mac-tune</text>

  <!-- Title -->
  <text x="76" y="182" class="s" font-size="68" font-weight="800" fill="#f0f6fc" letter-spacing="-1.5">mac-tune</text>
  <text x="76" y="232" class="s" font-size="27" font-weight="500" fill="#c9d1d9">Find out why your battery dies in your bag and what ate "System Data".</text>
  <text x="76" y="268" class="s" font-size="21" fill="#8b949e">Exact root causes, reversible fixes with undo, and honest before/after benchmarks. Zero dependencies.</text>

  <!-- Three real M4 forensics KPI cards -->
  <rect x="76" y="310" width="356" height="154" rx="14" fill="#0d1117" stroke="#30363d"/>
  <text x="102" y="346" class="m" font-size="14" font-weight="600" fill="#8b949e">SLEEP DRAIN FORENSICS</text>
  <text x="102" y="398" class="s" font-size="36" font-weight="800" fill="#f85149">102 DarkWakes</text>
  <text x="102" y="438" class="m" font-size="14" fill="#c9d1d9">vs 17 user wakes (6.0×) · wifibt</text>

  <rect x="462" y="310" width="356" height="154" rx="14" fill="#0d1117" stroke="#30363d"/>
  <text x="488" y="346" class="m" font-size="14" font-weight="600" fill="#8b949e">APFS SPACE RECOVERED</text>
  <text x="488" y="398" class="s" font-size="36" font-weight="800" fill="#3fb950">0.42 → 117.7 GB</text>
  <text x="488" y="438" class="m" font-size="14" fill="#c9d1d9">Swap 2,464 MB → 0 MB · M4 Air</text>

  <rect x="848" y="310" width="356" height="154" rx="14" fill="#0d1117" stroke="#30363d"/>
  <text x="874" y="346" class="m" font-size="14" font-weight="600" fill="#8b949e">SYNC STORM CAUGHT</text>
  <text x="874" y="398" class="s" font-size="36" font-weight="800" fill="#58a6ff">113% + 80% CPU</text>
  <text x="874" y="438" class="m" font-size="14" fill="#c9d1d9">Syncthing + iCloud overlap · 13.6 W</text>

  <!-- Install bar -->
  <rect x="76" y="498" width="1128" height="68" rx="12" fill="#0d1117" stroke="#30363d"/>
  <text x="104" y="540" class="m" font-size="20" font-weight="600" fill="#f0f6fc"><tspan fill="#3fb950">$ </tspan>brew install rodrigomcps/tap/mac-tune &amp;&amp; mac-tune battery</text>
</svg>
'''


def build_all():
    battery_lines = run_battery_fixture()
    compare_lines = run_compare_case_study()
    outputs = {}
    for mode in ("dark", "light"):
        outputs[f"battery-{mode}.svg"] = render_terminal_svg(
            "mac-tune battery · M4 Air fixture",
            ["mac-tune battery --hours 48"],
            battery_lines,
            mode,
            width=1280,
            font_size=18,
            line_h=28,
        )
        outputs[f"compare-{mode}.svg"] = render_terminal_svg(
            "mac-tune compare · M4 Air case study (before vs post-reboot)",
            ["mac-tune compare /tmp/mactune-before.json /tmp/mactune-after.json"],
            compare_lines,
            mode,
            width=1280,
            font_size=18,
            line_h=30,
        )
    outputs["social-preview.svg"] = render_social_preview_svg()
    return outputs


def main():
    ap = argparse.ArgumentParser(description="Build or check generated SVG assets from committed fixtures")
    ap.add_argument("--check", action="store_true", help="Exit 1 if assets/ differs from generated output")
    args = ap.parse_args()

    outputs = build_all()
    if args.check:
        mismatches = []
        for name, content in sorted(outputs.items()):
            path = os.path.join(ASSETS, name)
            try:
                existing = open(path, encoding="utf-8").read()
            except OSError:
                mismatches.append(f"missing: assets/{name}")
                continue
            if existing != content:
                mismatches.append(f"stale: assets/{name}")
        if mismatches:
            for m in mismatches:
                print(m, file=sys.stderr)
            print("Run `python3 tools/build_assets.py` to regenerate.", file=sys.stderr)
            sys.exit(1)
        print(f"Assets OK ({len(outputs)} SVGs match committed fixtures).")
        return

    os.makedirs(ASSETS, exist_ok=True)
    for name, content in sorted(outputs.items()):
        path = os.path.join(ASSETS, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Wrote assets/{name} ({len(content)} bytes)")


if __name__ == "__main__":
    main()
