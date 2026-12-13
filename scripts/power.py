#!/usr/bin/env python3
"""mac-tune battery: read-only battery and sleep forensics for macOS (Intel & Apple Silicon).

Standard library only, Python 3.8+. Every parser is a pure function so it can be unit-tested on any OS;
all I/O lives in the collect_*() helpers and main().

Default run is read-only and changes nothing. `--apply-safe` is opt-in, writes a backup first, applies only
the Tier 1 battery-profile (`pmset -b`) settings, verifies them and rolls back on any mismatch.
"""
import argparse
import datetime as _dt
import json
import os
import platform
import plistlib
import re
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

TOOL = "mac-tune battery"
SAMPLE_INTERVAL_S = 1.0
MIN_SPAN_S = 5 * 60            # sleep/awake spans shorter than this are noise
SLEEP_DRAIN_FLAG = 1.5         # %/h, heuristic (Apple Silicon target ~0.5-1 %/h)
MIN_SLEEP_HOURS_COMPARE = 6.0  # `benchmark.py --compare` needs this much battery sleep on both sides
RATIO_WARN, RATIO_CRIT = 3.0, 6.0
LONG_ASSERTION_S = 3600
WATCHED_PROCS = ("corespeechd", "nsurlsessiond", "cloudd", "bird", "fileproviderd", "syncthing")
SLEEP_BLOCKERS = ("PreventUserIdleSystemSleep", "PreventSystemSleep", "PreventUserIdleDisplaySleep",
                  "NoIdleSleepAssertion", "NoDisplaySleepAssertion")
SYNC_ENGINES = ("syncthing", "fileproviderd", "bird", "cloudd", "nsurlsessiond", "Dropbox", "Google Drive",
                "OneDrive", "Box", "Resilio Sync", "MEGAclient")
SYNCTHING_CONFIGS = ("Library/Application Support/Syncthing/config.xml", ".local/state/syncthing/config.xml",
                     ".config/syncthing/config.xml")
TIER1_KEYS = ("powernap", "proximitywake", "displaysleep", "womp")
RULE_ORDER = TIER1_KEYS + ("sleep", "tcpkeepalive", "standby", "lowpowermode")
BENIGN_HOLDERS = ("powerd", "WindowServer", "loginwindow")
DEFAULT_STATE_DIR = "/Library/Application Support/mac-tune"

TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ([+-]\d{4})\s+(?:([^\t]*?)\s*\t|(\S+)\s+)(.*)$")
CHARGE_RE = re.compile(r"Using\s+(AC|Batt|BATT|Battery)\b[^()]*\(Charge:\s*(\d+)%?\)", re.I)


# ----------------------------------------------------------------------------------------------- helpers
def _u64(x):
    """ioreg reports signed quantities as unsigned 64-bit integers."""
    if isinstance(x, bool) or not isinstance(x, int):
        return x
    if x >= 1 << 63:
        x -= 1 << 64
    return x


def _median(values):
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if vals else None


def _cputime_s(text):
    """`ps` TIME column: [[dd-]hh:]mm:ss[.xx]; macOS often prints minutes over 59 (e.g. 3369:50.19)."""
    text = (text or "").strip()
    if not text:
        return None
    days = 0
    if "-" in text:
        d, text = text.split("-", 1)
        try:
            days = int(d)
        except ValueError:
            return None
    parts = text.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    secs = 0.0
    for n in nums:
        secs = secs * 60 + n
    return round(days * 86400 + secs, 2)


def _fmt_hours(seconds):
    if seconds is None:
        return "?"
    h = seconds / 3600.0
    return f"{h:.0f} h" if h >= 1 else f"{seconds / 60:.0f} min"


def _fmt_bytes(n):
    if n is None:
        return "n/a"
    for unit, div in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= div:
            return f"{n / div:.1f} {unit}"
    return f"{n} B"


# ----------------------------------------------------------------------------------------------- parsers
def parse_batt(text):
    """`pmset -g batt`."""
    text = text or ""
    src = re.search(r"Now drawing from '([^']+)'", text)
    has_batt = bool(re.search(r"InternalBattery", text))
    pct = re.search(r"InternalBattery[^\n]*?\t?\s*(\d+)%;", text)
    state = re.search(r"\d+%;\s*([^;]+);", text)
    remaining = re.search(r";\s*(\d+:\d+) remaining", text)
    return {
        "has_battery": has_batt,
        "source": src.group(1) if src else None,
        "on_battery": (src.group(1) == "Battery Power") if (src and has_batt) else (False if src else None),
        "charge_pct": int(pct.group(1)) if (pct and has_batt) else None,
        "state": state.group(1).strip() if (state and has_batt) else None,
        "time_remaining": remaining.group(1) if (remaining and has_batt) else None,
    }


def parse_ioreg_plist(data_bytes):
    """`ioreg -rw0 -c AppleSmartBattery -a`. Returns has_battery False when there is no battery."""
    empty = {"has_battery": False, "voltage_mv": None, "amperage_ma": None, "live_draw_w": None,
             "live_draw_source": None, "health_pct": None, "cycle_count": None, "temperature_c": None,
             "design_capacity_mah": None, "max_capacity_mah": None, "external_connected": None,
             "is_charging": None}
    if not data_bytes or not data_bytes.strip():
        return dict(empty)
    try:
        data = plistlib.loads(data_bytes)
    except Exception:  # plistlib raises several types on garbage
        return dict(empty, error="unreadable ioreg plist")
    if isinstance(data, list):
        data = data[0] if data and isinstance(data[0], dict) else None
    if not isinstance(data, dict) or data.get("BatteryInstalled") is False:
        return dict(empty)
    bd = data.get("BatteryData") if isinstance(data.get("BatteryData"), dict) else {}
    tel = data.get("PowerTelemetryData") if isinstance(data.get("PowerTelemetryData"), dict) else {}

    def get(*keys):
        for k in keys:
            for src in (data, bd):
                if k in src and src[k] is not None:
                    return _u64(src[k])
        return None

    volt = get("Voltage")
    amp = get("InstantAmperage", "Amperage")
    ext = data.get("ExternalConnected")
    watts, source = None, None
    if isinstance(volt, int) and isinstance(amp, int) and amp < 0:
        watts, source = volt * abs(amp) / 1e6, "voltage_x_amperage"
    else:
        load = _u64(tel.get("SystemLoad")) if tel else None
        bpow = _u64(tel.get("BatteryPower")) if tel else None
        if isinstance(load, int) and load > 0:
            watts, source = load / 1000.0, "telemetry_system_load"
        elif isinstance(bpow, int) and bpow < 0:
            watts, source = abs(bpow) / 1000.0, "telemetry_battery_power"
    design = get("DesignCapacity")
    raw_max = get("AppleRawMaxCapacity", "NominalChargeCapacity")
    health = round(100.0 * raw_max / design, 1) if (isinstance(design, int) and design > 0
                                                     and isinstance(raw_max, int)) else None
    temp = get("Temperature")
    return {
        "has_battery": True,
        "voltage_mv": volt,
        "amperage_ma": amp,
        "live_draw_w": round(watts, 2) if watts is not None else None,
        "live_draw_source": source,
        "health_pct": health,
        "cycle_count": get("CycleCount"),
        "temperature_c": round(temp / 100.0, 1) if isinstance(temp, int) else None,
        "design_capacity_mah": design,
        "max_capacity_mah": raw_max,
        "external_connected": ext if isinstance(ext, bool) else None,
        "is_charging": data.get("IsCharging") if isinstance(data.get("IsCharging"), bool) else None,
    }


def parse_stats(text):
    """`pmset -g stats`: wake counters since boot."""
    text = text or ""

    def num(label):
        m = re.search(label + r"\s*:\s*(\d+)", text, re.I)
        return int(m.group(1)) if m else None

    dark, user, sleep = num("Dark Wake Count"), num("User Wake Count"), num("Sleep Count")
    ratio = round(dark / user, 1) if (dark is not None and user) else None
    if dark is None:
        severity = None
    elif user == 0:
        severity = "critical" if dark > 0 else "ok"
    elif ratio >= RATIO_CRIT:
        severity = "critical"
    elif ratio > RATIO_WARN:
        severity = "warn"
    else:
        severity = "ok"
    return {"sleep_count": sleep, "darkwake_count": dark, "userwake_count": user, "darkwake_ratio": ratio,
            "ratio_severity": severity}


def _parse_ts(date_part, offset):
    try:
        return _dt.datetime.strptime(f"{date_part} {offset}", "%Y-%m-%d %H:%M:%S %z")
    except ValueError:
        return None


def normalize_reason(raw):
    """Group DarkWake reasons: `SMC.OutboxNotEmpty wifibt/` and friends -> one bucket."""
    r = re.sub(r"\s+", " ", (raw or "")).strip()
    r = re.split(r"\s+Using\s+", r)[0].strip()
    if not r:
        return "unknown"
    low = r.lower()
    if "wifibt" in low:
        return "SMC.OutboxNotEmpty wifibt" if "outboxnotempty" in low else "wifibt"
    m = re.search(r"rtc/(\w+)", r, re.I)
    if m:
        return "rtc/" + m.group(1)
    head = r.split("/")[0].strip() or r.strip("/ ").strip()
    return head or "unknown"


def parse_log(text, hours=24, now=None):
    """`pmset -g log`: DarkWake reasons, wake cadence, sleep and awake drain on battery."""
    events = []
    for line in (text or "").splitlines():
        m = TS_RE.match(line)
        if not m:
            continue
        ts = _parse_ts(m.group(1), m.group(2))
        if ts is None:
            continue
        events.append((ts, (m.group(3) or m.group(4) or "").strip(), m.group(5).strip()))
    ref = now if now is not None else (max(e[0] for e in events) if events else None)
    if ref is not None and ref.tzinfo is None:
        ref = ref.replace(tzinfo=_dt.timezone.utc)
    cutoff = ref - _dt.timedelta(hours=hours) if ref is not None else None
    events = [e for e in events if cutoff is None or (cutoff <= e[0] <= ref)]
    events.sort(key=lambda e: e[0])

    reasons, dark_times, mentions = {}, [], {"corespeechd": 0, "nsurlsessiond": 0, "cloudd": 0}
    power = []  # (ts, kind, on_batt, charge)
    for ts, kind, msg in events:
        low = msg.lower()
        for proc in mentions:
            if proc in low:
                mentions[proc] += 1
        charge = CHARGE_RE.search(msg)
        on_batt = charge.group(1).lower() != "ac" if charge else None
        pct = int(charge.group(2)) if charge else None
        k = kind.lower()
        if k == "darkwake":
            dark_times.append(ts)
            dm = re.search(r"due to (.*?)(?:\s+Using\s|$)", msg)
            reason = normalize_reason(dm.group(1)) if dm else "unknown"
            reasons[reason] = reasons.get(reason, 0) + 1
            power.append((ts, "darkwake", on_batt, pct))
        elif k == "wake":
            power.append((ts, "wake", on_batt, pct))
        elif k == "sleep":
            power.append((ts, "sleep", on_batt, pct))
        elif charge is not None:
            power.append((ts, "other", on_batt, pct))

    # Sessions: Sleep -> next user Wake is one sleep span (DarkWakes and maintenance re-sleeps inside it
    # are part of the drain we want to see); user Wake -> next Sleep is one awake span. A span counts only
    # when it starts and ends on battery, never touches AC in between, lasts >= 5 min and the charge fell.
    spans = {"sleep": [0.0, 0.0, 0], "awake": [0.0, 0.0, 0]}
    state, start, ac_seen = None, None, False

    def close(kind, end_ts, end_batt, end_pct):
        s_ts, s_batt, s_pct = start
        span = (end_ts - s_ts).total_seconds()
        if (ac_seen or s_batt is not True or end_batt is not True or s_pct is None or end_pct is None
                or s_pct < end_pct or span < MIN_SPAN_S):
            return
        acc = spans[kind]
        acc[0] += s_pct - end_pct
        acc[1] += span
        acc[2] += 1

    for ts, kind, batt, pct in power:
        if kind == "sleep" and state != "asleep":
            if state == "awake":
                close("awake", ts, batt, pct)
            state, start, ac_seen = "asleep", (ts, batt, pct), False
        elif kind == "wake":
            if state == "asleep":
                close("sleep", ts, batt, pct)
            state, start, ac_seen = "awake", (ts, batt, pct), False
        elif batt is False:
            ac_seen = True
    sleep_drop, sleep_s, sleep_pairs = spans["sleep"]
    awake_drop, awake_s, awake_pairs = spans["awake"]

    intervals = [(b - a).total_seconds() for a, b in zip(dark_times, dark_times[1:])]
    top = sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    sleep_rate = round(sleep_drop / (sleep_s / 3600.0), 2) if sleep_s > 0 else None
    awake_rate = round(awake_drop / (awake_s / 3600.0), 2) if awake_s > 0 else None
    return {
        "window_hours": hours,
        "window_end": ref.isoformat() if ref is not None else None,
        "events_in_window": len(events),
        "darkwake_count_window": len(dark_times),
        "top_darkwake_reasons": [{"reason": r, "count": c} for r, c in top],
        "darkwake_median_interval_s": round(statistics.median(intervals), 1) if intervals else None,
        "sleep_drain_pct_per_hr": sleep_rate,
        "awake_drain_pct_per_hr": awake_rate,
        "sleep_battery_hours": round(sleep_s / 3600.0, 2),
        "awake_battery_hours": round(awake_s / 3600.0, 2),
        "sleep_pairs": sleep_pairs,
        "awake_pairs": awake_pairs,
        "sleep_drain_status": (None if sleep_rate is None else
                               ("high" if sleep_rate > SLEEP_DRAIN_FLAG else "ok")) or "insufficient data",
        "process_mentions": mentions,
    }


def parse_custom(text, arch="arm64"):
    """`pmset -g custom`, Battery Power section only. Returns settings and the risky ones."""
    settings, section = {}, None
    for line in (text or "").splitlines():
        if line and not line[0].isspace() and line.rstrip().endswith(":"):
            section = line.strip()[:-1]
            continue
        if section != "Battery Power":
            continue
        m = re.match(r"^\s+(\S.*?)\s+(\S+)\s*$", line)
        if not m:
            continue
        key, val = m.group(1).strip(), m.group(2)
        try:
            settings[key] = int(val)
        except ValueError:
            settings[key] = val
    risky = []

    def add(key, tier, suggested, rationale):
        risky.append({"key": key, "value": settings[key], "tier": tier, "suggested": suggested,
                      "rationale": rationale})

    if settings.get("powernap") == 1:
        add("powernap", 1, 0, "Power Nap wakes the Mac on battery for Mail, iCloud and Time Machine checks.")
    if settings.get("proximitywake") == 1:
        add("proximitywake", 1, 0, "Wakes the Mac when a nearby iPhone/Watch with your Apple ID appears.")
    ds = settings.get("displaysleep")
    if isinstance(ds, int) and ds > 10:
        add("displaysleep", 1, 5, f"Display stays on {ds} min after you walk away (suggest 5 or 10).")
    if settings.get("womp") == 1:
        add("womp", 1, 0, "Wake for network access keeps the network interface listening in sleep.")
    if settings.get("sleep") == 0:
        add("sleep", 2, 10, "System sleep is disabled on battery; the Mac never sleeps on its own.")
    if settings.get("tcpkeepalive") == 1:
        add("tcpkeepalive", 2, 0, "Keeps TCP alive in sleep (push, Find My). Trade-off: turning it off "
                                  "stops Find My / push while asleep. Never auto-applied.")
    if arch == "x86_64" and settings.get("standby") == 0:
        add("standby", 2, 1, "Intel: standby off keeps RAM powered all night instead of hibernating.")
    if settings.get("lowpowermode") == 0:
        add("lowpowermode", 0, None, "Low Power Mode is off on battery (info only).")
    return {"has_battery_section": "Battery Power" in (text or ""), "settings": settings, "risky": risky}


ASSERT_RE = re.compile(r"pid\s+(\d+)\(([^)]+)\):\s*\[[^\]]*\]\s+(\d+:\d{2}:\d{2})\s+(\S+)\s+named:\s+\"([^\"]*)\"")


def parse_assertions(text):
    """`pmset -g assertions`: who holds sleep assertions, for how long."""
    holders, counts, system = [], {}, {}
    in_system = False
    for line in (text or "").splitlines():
        if line.startswith("Assertion status system-wide"):
            in_system = True
            continue
        if line.startswith("Listed by owning process"):
            in_system = False
            continue
        if in_system:
            m = re.match(r"^\s+(\w+)\s+(\d+)\s*$", line)
            if m:
                system[m.group(1)] = int(m.group(2))
            continue
        m = ASSERT_RE.search(line)
        if not m:
            continue
        age = _cputime_s(m.group(3))
        proc, atype = m.group(2), m.group(4)
        blocks = atype in SLEEP_BLOCKERS
        # powerd/WindowServer hold assertions while the display is on: that is normal, not a blocker
        flagged = (proc in WATCHED_PROCS) or (blocks and age is not None and age > LONG_ASSERTION_S
                                              and proc not in BENIGN_HOLDERS)
        holders.append({"pid": int(m.group(1)), "process": proc, "type": atype, "age_s": age,
                        "name": m.group(5), "blocks_sleep": blocks, "flagged": flagged})
        counts[proc] = counts.get(proc, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return {"system": system, "holders": holders,
            "top_creators": [{"process": p, "count": c} for p, c in top],
            "flagged": [h for h in holders if h["flagged"]]}


def parse_ps(text):
    """`ps -Ao pid,pcpu,pmem,rss,time,comm` (any column subset with PID, %CPU, TIME and COMM)."""
    lines = (text or "").splitlines()
    if not lines:
        return []
    header = lines[0].split()
    if "COMM" not in header and "COMMAND" not in header:
        return []
    ncols = len(header)
    rows = []
    for line in lines[1:]:
        parts = line.split(None, ncols - 1)
        if len(parts) < ncols:
            continue
        row = dict(zip(header, parts))
        comm = row.get("COMM") or row.get("COMMAND") or ""
        try:
            pid = int(row.get("PID", "0"))
            cpu = float(row.get("%CPU", "0"))
        except ValueError:
            continue
        rows.append({"pid": pid, "cpu_pct": cpu, "time_s": _cputime_s(row.get("TIME")),
                     "rss_kb": int(row["RSS"]) if row.get("RSS", "").isdigit() else None,
                     "comm": comm, "name": os.path.basename(comm.rstrip("/")) or comm})
    return rows


def _expand(path, home_dir):
    if path.startswith("~"):
        path = home_dir.rstrip("/") + path[1:]
    return os.path.normpath(path)


def parse_syncthing_config(xml_text, home_dir):
    """Syncthing `config.xml` -> folder list. Malformed XML is a warning, not a crash."""
    if not xml_text:
        return {"folders": [], "error": None}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        return {"folders": [], "error": f"malformed Syncthing config.xml: {exc}"}
    folders = []
    for f in root.iter("folder"):
        path = f.get("path")
        if not path:
            continue
        paused = (f.findtext("paused") or "").strip().lower() == "true"
        folders.append({"id": f.get("id"), "label": f.get("label"), "path": _expand(path, home_dir),
                        "paused": paused})
    return {"folders": folders, "error": None}


def _engine_of(row):
    name, comm = row["name"], row["comm"]
    for eng in SYNC_ENGINES:
        if name.lower() == eng.lower():
            return eng
        if f"/{eng}.app/" in comm and name.lower().startswith(eng.lower().split()[0]):
            return eng
    return None


def _inside(path, root):
    path, root = os.path.normpath(path), os.path.normpath(root)
    return path == root or path.startswith(root.rstrip("/") + "/")


def detect_sync_overlap(ps_rows, syncthing_folders, home_dir, cloudkit_bytes=None, syncthing_db_bytes=None,
                        icloud_desktop_documents=None):
    """Two sync engines on one folder: Syncthing folders inside iCloud Drive / CloudStorage."""
    engines = {}
    for row in ps_rows or []:
        eng = _engine_of(row)
        if not eng:
            continue
        e = engines.setdefault(eng, {"engine": eng, "cpu_pct": 0.0, "time_s": 0.0, "pids": []})
        e["cpu_pct"] = round(e["cpu_pct"] + row["cpu_pct"], 1)
        e["time_s"] = round(e["time_s"] + (row["time_s"] or 0), 2)
        e["pids"].append(row["pid"])
    home = os.path.normpath(home_dir)
    mobile = os.path.join(home, "Library", "Mobile Documents")
    cloudstorage = os.path.join(home, "Library", "CloudStorage")
    if icloud_desktop_documents is None:
        icloud_desktop_documents = os.path.isdir(os.path.join(mobile, "com~apple~CloudDocs", "Desktop"))
    icloud_engines = [e for e in ("fileproviderd", "bird", "cloudd") if e in engines] or ["iCloud Drive"]
    overlaps = []
    for f in syncthing_folders or []:
        p = f["path"]
        cloud = other = None
        if _inside(p, mobile):
            cloud, other = "iCloud Drive", icloud_engines
        elif _inside(p, cloudstorage):
            rel = os.path.relpath(p, cloudstorage).split(os.sep)[0]
            cloud = f"CloudStorage/{rel}"
            other = ["fileproviderd" if "fileproviderd" in engines else rel.split("-")[0]]
        elif icloud_desktop_documents and (_inside(p, os.path.join(home, "Desktop"))
                                          or _inside(p, os.path.join(home, "Documents"))):
            cloud, other = "iCloud Desktop & Documents", icloud_engines
        if cloud:
            overlaps.append({"folder": f.get("label") or f.get("id") or os.path.basename(p), "path": p,
                             "cloud": cloud, "engines": ["syncthing"] + list(other),
                             "syncthing_running": "syncthing" in engines, "paused": f.get("paused", False)})
    hints = []
    if overlaps:
        hints = ["Exclude each overlapping folder from one engine (never sync one folder twice).",
                 "Add a .stignore with `*.icloud` and `.DS_Store` to the Syncthing folder.",
                 "Pause Syncthing on battery (Syncthing run conditions) instead of letting both engines fight."]
    return {"engines": sorted(engines.values(), key=lambda e: -e["cpu_pct"]), "overlaps": overlaps,
            "overlap": bool(overlaps), "icloud_desktop_documents": bool(icloud_desktop_documents),
            "cloudkit_cache_bytes": cloudkit_bytes, "syncthing_index_bytes": syncthing_db_bytes,
            "hints": hints}


def build_fix_plan(risky_settings):
    """Exact reversible commands. Battery profile (-b) only; info-only rules are left out."""
    plan = []
    order = {k: i for i, k in enumerate(RULE_ORDER)}
    for r in sorted(risky_settings or [], key=lambda r: (r["tier"], order.get(r["key"], 99), r["key"])):
        if r.get("tier") not in (1, 2) or r.get("suggested") is None or r["key"] == "hibernatemode":
            continue
        cmd = f"sudo pmset -b {r['key']} {r['suggested']}"
        undo = f"sudo pmset -b {r['key']} {r['value']}"
        note = "Tier 1: safe" if r["tier"] == 1 else "Tier 2: trade-off, ask first"
        if r["key"] == "tcpkeepalive":
            note = "Tier 2: trade-off, Find My / push while asleep; never auto-applied"
        plan.append({"key": r["key"], "from": r["value"], "to": r["suggested"], "tier": r["tier"],
                     "command": cmd, "undo": undo, "note": note,
                     "auto_apply": r["tier"] == 1 and r["key"] in TIER1_KEYS,
                     "line": f"{cmd:<34}  # undo: {undo}   ({note})"})
    return plan


# ----------------------------------------------------------------------------------------------- I/O
def test_mode():
    return bool(os.environ.get("MACTUNE_TEST_ROOT"))


def _hook(name, default):
    return os.environ.get(name) or default if test_mode() else default


def home_dir():
    return _hook("MACTUNE_HOME", os.path.expanduser("~"))


def state_dir():
    return _hook("MACTUNE_STATE_DIR", DEFAULT_STATE_DIR)


def _cmd(tool):
    return _hook("MACTUNE_" + tool.upper(), tool)


def run(args, timeout=30):
    try:
        out = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return b""
    return out.stdout


def run_text(args, timeout=30):
    return run(args, timeout).decode("utf-8", "replace")


def dir_bytes(path):
    if not os.path.isdir(path):
        return None
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


class Source:
    """Where raw command output comes from: live commands (or test stubs), or a fixture directory."""

    def __init__(self, fixture_dir=None):
        self.fixture_dir = fixture_dir

    def _fixture(self, name, binary=False):
        path = os.path.join(self.fixture_dir, name)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            data = b""
        return data if binary else data.decode("utf-8", "replace")

    def pmset(self, *args):
        if self.fixture_dir:
            name = {"batt": "pmset-batt.txt", "stats": "pmset-stats.txt", "log": "pmset-log.txt",
                    "custom": "pmset-custom.txt", "assertions": "pmset-assertions.txt"}[args[-1]]
            return self._fixture(name)
        return run_text([_cmd("pmset")] + list(args), timeout=60)

    def ioreg(self):
        if self.fixture_dir:
            return self._fixture("ioreg-battery.plist", binary=True)
        return run([_cmd("ioreg"), "-rw0", "-c", "AppleSmartBattery", "-a"])

    def ps(self):
        if self.fixture_dir:
            return self._fixture("ps.txt")
        return run_text([_cmd("ps"), "-Ao", "pid,pcpu,pmem,rss,time,comm", "-r"])

    def syncthing_config(self, home):
        if self.fixture_dir:
            return self._fixture("syncthing-config.xml") or None, None
        for rel in SYNCTHING_CONFIGS:
            p = os.path.join(home, rel)
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    return f.read(), os.path.dirname(p)
            except OSError:
                continue
        return None, None


def collect(src, hours=24, samples=1, arch=None, now=None, home=None, measure_sizes=True):
    arch = arch or (_hook("MACTUNE_ARCH", "") or platform.machine() or "arm64")
    if home is None:
        # captured fixtures are sanitised to /Users/demo
        home = _hook("MACTUNE_HOME", "/Users/demo") if src.fixture_dir else home_dir()
    if src.fixture_dir:
        samples = 1
    batt = parse_batt(src.pmset("-g", "batt"))
    interval = 0 if (test_mode() or src.fixture_dir) else SAMPLE_INTERVAL_S
    reads = []
    for i in range(max(1, samples)):
        if i:
            time.sleep(interval)
        reads.append(parse_ioreg_plist(src.ioreg()))
    io = reads[-1]
    has_battery = bool(io["has_battery"] or batt["has_battery"])
    battery = None
    if has_battery:
        draws = [r["live_draw_w"] for r in reads if r["live_draw_w"] is not None]
        battery = {
            "on_battery": batt["on_battery"], "charge_pct": batt["charge_pct"], "state": batt["state"],
            "time_remaining": batt["time_remaining"],
            "live_draw_w": round(_median(draws), 2) if draws else None,
            "live_draw_range_w": [round(min(draws), 2), round(max(draws), 2)] if draws else None,
            "live_draw_samples": len(reads), "live_draw_source": io["live_draw_source"],
            "health_pct": io["health_pct"], "cycle_count": io["cycle_count"],
            "temperature_c": io["temperature_c"], "voltage_mv": io["voltage_mv"],
            "amperage_ma": io["amperage_ma"],
        }
    stats = parse_stats(src.pmset("-g", "stats"))
    log = parse_log(src.pmset("-g", "log"), hours=hours, now=now)
    custom = parse_custom(src.pmset("-g", "custom"), arch=arch)
    assertions = parse_assertions(src.pmset("-g", "assertions"))
    rows = parse_ps(src.ps())
    xml_text, cfg_dir = src.syncthing_config(home)
    st = parse_syncthing_config(xml_text, home)
    db_bytes = None
    if cfg_dir and measure_sizes:
        for name in sorted(os.listdir(cfg_dir)) if os.path.isdir(cfg_dir) else []:
            if name.startswith("index") and name.endswith(".db"):
                db_bytes = (db_bytes or 0) + (dir_bytes(os.path.join(cfg_dir, name)) or 0)
    ck = None
    if measure_sizes and not src.fixture_dir:
        ck = dir_bytes(os.path.join(home, "Library", "Caches", "CloudKit", "com.apple.bird"))
    sync = detect_sync_overlap(rows, st["folders"], home, cloudkit_bytes=ck, syncthing_db_bytes=db_bytes)
    sync["syncthing_folders"] = len(st["folders"])
    sync["warnings"] = [st["error"]] if st["error"] else []
    risky = custom["risky"] if has_battery else []
    return {
        "tool": TOOL, "schema_version": 1, "read_only": True, "hours": hours, "arch": arch,
        "has_battery": has_battery,
        "battery": battery,
        "sleep": dict(stats, **{k: v for k, v in log.items()}),
        "assertions": assertions,
        "settings": custom["settings"] if has_battery else {},
        "risky_settings": risky,
        "fix_plan": build_fix_plan(risky),
        "sync": sync,
        "top_cpu": [{"name": r["name"], "cpu_pct": r["cpu_pct"], "time_s": r["time_s"]}
                    for r in sorted(rows, key=lambda r: -r["cpu_pct"])[:8]],
    }


def summary(report):
    """Flat fields `benchmark.py` stores under `power` (all None without a battery)."""
    keys = ("on_battery", "charge_pct", "live_draw_w", "live_draw_range_w", "health_pct", "cycle_count",
            "darkwake_count", "userwake_count", "darkwake_ratio", "sleep_drain_pct_per_hr_24h",
            "awake_drain_pct_per_hr_24h", "sleep_battery_hours", "risky_settings")
    out = dict.fromkeys(keys)
    if not report or not report.get("has_battery"):
        out["has_battery"] = False
        return out
    b, s = report["battery"] or {}, report["sleep"]
    out.update({k: b.get(k) for k in ("on_battery", "charge_pct", "live_draw_w", "live_draw_range_w",
                                       "health_pct", "cycle_count")})
    out.update({"darkwake_count": s.get("darkwake_count"), "userwake_count": s.get("userwake_count"),
                "darkwake_ratio": s.get("darkwake_ratio"),
                "sleep_drain_pct_per_hr_24h": s.get("sleep_drain_pct_per_hr"),
                "awake_drain_pct_per_hr_24h": s.get("awake_drain_pct_per_hr"),
                "sleep_battery_hours": s.get("sleep_battery_hours"),
                "risky_settings": [f"{r['key']}={r['value']}" for r in report["risky_settings"]]})
    out["has_battery"] = True
    return out


# ----------------------------------------------------------------------------------------------- text
def render_text(r):
    L = []
    hdr = f"mac-tune battery · read-only · nothing is changed · last {r['hours']} h · {r['arch']}"
    L.append(hdr)
    if not r["has_battery"]:
        L.append("Now      no battery found (desktop Mac or VM): battery and sleep-drain checks skipped")
    else:
        b = r["battery"]
        src = "on battery" if b["on_battery"] else ("on AC" if b["on_battery"] is False else "power source ?")
        parts = [src + (f" {b['charge_pct']}%" if b["charge_pct"] is not None else "")]
        if b["live_draw_w"] is not None:
            rng = b["live_draw_range_w"]
            extra = (f" (median of {b['live_draw_samples']}, {rng[0]}–{rng[1]})"
                     if b["live_draw_samples"] > 1 else "")
            parts.append(f"drawing {b['live_draw_w']:.1f} W{extra}")
        if b["health_pct"] is not None:
            parts.append(f"health {b['health_pct']:.0f}%")
        if b["cycle_count"] is not None:
            parts.append(f"{b['cycle_count']} cycles")
        L.append("Now      " + " · ".join(parts))
    s = r["sleep"]
    if s["darkwake_count"] is not None:
        ratio = "∞" if s["darkwake_ratio"] is None else f"{s['darkwake_ratio']:.1f}×"
        mark = {"critical": "✗ critical", "warn": "✗", "ok": "✓"}.get(s["ratio_severity"], "")
        L.append(f"Sleep    {s['darkwake_count']} DarkWakes vs {s['userwake_count']} user wakes ({ratio})  {mark}")
    else:
        L.append("Sleep    wake counters unavailable")
    if r["has_battery"]:
        if s["sleep_drain_pct_per_hr"] is None:
            drain = "sleep drain: insufficient data"
        else:
            ok = s["sleep_drain_pct_per_hr"] <= SLEEP_DRAIN_FLAG
            drain = (f"sleep drain {s['sleep_drain_pct_per_hr']:.1f} %/h {'✓' if ok else '✗'} "
                     f"(heuristic: healthy ≤ 1 %/h, over {s['sleep_battery_hours']:.1f} h)")
        awake = ("" if s["awake_drain_pct_per_hr"] is None
                 else f"   awake drain {s['awake_drain_pct_per_hr']:.1f} %/h")
        L.append("         " + drain + awake)
    why = []
    risky_keys = {x["key"] for x in r["risky_settings"]}
    for i, item in enumerate(s["top_darkwake_reasons"], 1):
        hint = ""
        if "wifibt" in item["reason"].lower():
            cause = [k + "=1" for k in ("tcpkeepalive", "powernap") if k in risky_keys]
            hint = ("   ← " + ", ".join(cause)) if cause else ""
        elif item["reason"].lower().startswith("rtc/"):
            hint = "   ← scheduled maintenance" + (" (powernap=1)" if "powernap" in risky_keys else "")
        cad = ""
        if i == 1 and s["darkwake_median_interval_s"] is not None:
            cad = f"  every ~{_fmt_hours(s['darkwake_median_interval_s'])}"
        why.append(f"{i}. {item['reason']:<28} {item['count']:>4}×{cad}{hint}")
    flagged = {}
    for h in r["assertions"]["flagged"]:
        flagged[h["process"]] = h
    for proc, h in sorted(flagged.items()):
        why.append(f"{len(why) + 1}. {proc} assertion ({h['type']}, held {_fmt_hours(h['age_s'])})")
    for proc, n in sorted(s["process_mentions"].items(), key=lambda kv: (-kv[1], kv[0])):
        if n and proc not in flagged:
            why.append(f"{len(why) + 1}. {proc} in pmset log {n}×")
    for j, w in enumerate(why[:7]):
        L.append(("Why      " if j == 0 else "         ") + w)
    if r["has_battery"]:
        settings = [f"{x['key']}={x['value']} {'✗' if x['tier'] else 'ℹ'}" for x in r["risky_settings"]]
        L.append("Settings " + (" · ".join(settings) if settings else "battery profile looks fine ✓"))
    sy = r["sync"]
    eng = [e for e in sy["engines"] if e["cpu_pct"] >= 1.0 or e["engine"] == "syncthing"]
    eng_txt = " + ".join(f"{e['engine']} {e['cpu_pct']:.0f}% CPU ({_fmt_hours(e['time_s'])})" for e in eng[:3])
    if sy["overlap"]:
        L.append(f"Sync     OVERLAP: {eng_txt or 'syncthing'} on the same folder")
        for o in sy["overlaps"][:4]:
            L.append(f"         {o['folder']} → Syncthing + {o['cloud']} ({o['path']})")
    else:
        L.append("Sync     no overlap detected" + (f" · {eng_txt}" if eng_txt else ""))
    if sy["cloudkit_cache_bytes"] is not None or sy["syncthing_index_bytes"] is not None:
        L.append(f"         CloudKit cache {_fmt_bytes(sy['cloudkit_cache_bytes'])} · "
                 f"Syncthing index {_fmt_bytes(sy['syncthing_index_bytes'])}")
    for w in sy.get("warnings") or []:
        L.append(f"         warning: {w}")
    for h in sy["hints"]:
        L.append(f"         hint: {h}")
    L.append("")
    if r["fix_plan"]:
        L.append("FIX (battery profile only; review first, every line has its undo):")
        for p in r["fix_plan"]:
            L.append("  " + p["line"])
        L.append("  # or: sudo mac-tune battery --apply-safe   (Tier 1 only, backup + verify)   "
                 "# undo: sudo mac-tune battery --undo latest")
    else:
        L.append("FIX: nothing to change.")
    return "\n".join(L)


# ----------------------------------------------------------------------------------------------- apply
def _read_custom(src, arch):
    return parse_custom(src.pmset("-g", "custom"), arch=arch)["settings"]


def _set(key, value):
    res = subprocess.run([_cmd("pmset"), "-b", key, str(value)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    return res.returncode == 0


def tier1_changes(settings):
    out = []
    for key in TIER1_KEYS:
        v = settings.get(key)
        if key == "displaysleep":
            if isinstance(v, int) and v > 10:
                out.append((key, v, 5))
        elif v == 1:
            out.append((key, v, 0))
    return out


def write_backup(changes):
    d = state_dir()
    os.makedirs(d, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    path = os.path.join(d, f"pmset-backup-{stamp}.tsv")
    n = 1
    while os.path.exists(path):
        path = os.path.join(d, f"pmset-backup-{stamp}-{n}.tsv")
        n += 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# mac-tune pmset backup {stamp} (battery profile, -b)\n# key\tprevious\tapplied\n")
        for key, old, new in changes:
            f.write(f"{key}\t{old}\t{new}\n")
    os.chmod(path, 0o644)
    return path


def read_backup(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2 and re.match(r"^[a-z]+$", parts[0]) and re.match(r"^-?\d+$", parts[1]):
                rows.append((parts[0], int(parts[1])))
    return rows


def latest_backup():
    d = state_dir()
    try:
        names = sorted(n for n in os.listdir(d) if n.startswith("pmset-backup-") and n.endswith(".tsv"))
    except OSError:
        return None
    if not names:
        return None
    return max((os.path.join(d, n) for n in names), key=lambda p: (os.path.getmtime(p), p))


def _need_root():
    if test_mode():
        return True
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return True
    sys.stderr.write("mac-tune battery: this needs root. Run: sudo mac-tune battery --apply-safe\n")
    return False


def apply_safe(src, arch, assume_yes):
    if not _need_root():
        return 1
    before = _read_custom(src, arch)
    if not before:
        print("mac-tune battery: no Battery Power profile found; nothing to apply.")
        return 0
    changes = tier1_changes(before)
    if not changes:
        print("mac-tune battery: Tier 1 settings are already safe; nothing to apply.")
        return 0
    print("mac-tune battery --apply-safe · Tier 1 only, battery profile (-b) · tcpkeepalive is never touched")
    for key, old, new in changes:
        print(f"  sudo pmset -b {key} {new}   # undo: sudo pmset -b {key} {old}")
    if not assume_yes:
        if not sys.stdin.isatty():
            sys.stderr.write("mac-tune battery: not a terminal; pass --yes to apply.\n")
            return 1
        if input("Apply these changes? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return 0
    backup = write_backup(changes)
    print(f"backup: {backup}")
    for key, _old, new in changes:
        _set(key, new)
    after = _read_custom(src, arch)
    bad = [k for k, _o, new in changes if after.get(k) != new]
    if bad:
        sys.stderr.write(f"mac-tune battery: verify failed for {', '.join(bad)}; restoring from {backup}\n")
        for key, old in read_backup(backup):
            _set(key, old)
        return 1
    print(f"verified. undo: sudo mac-tune battery --undo {backup}")
    return 0


def undo(src, arch, which):
    if not _need_root():
        return 1
    path = latest_backup() if which == "latest" else which
    if not path or not os.path.isfile(path):
        sys.stderr.write(f"mac-tune battery: no backup found ({which}) in {state_dir()}\n")
        return 1
    rows = read_backup(path)
    if not rows:
        sys.stderr.write(f"mac-tune battery: {path} has no settings to restore\n")
        return 1
    for key, old in rows:
        _set(key, old)
        print(f"sudo pmset -b {key} {old}")
    after = _read_custom(src, arch)
    bad = [k for k, old in rows if after.get(k) != old]
    if bad:
        sys.stderr.write(f"mac-tune battery: restore did not stick for {', '.join(bad)}\n")
        return 1
    print(f"restored from {path}")
    return 0


# ----------------------------------------------------------------------------------------------- main
def build_parser():
    ap = argparse.ArgumentParser(prog="mac-tune battery",
                                 description="Read-only battery & sleep forensics (nothing is changed by default).")
    ap.add_argument("--json", action="store_true", help="machine-readable JSON report")
    ap.add_argument("--hours", type=int, default=24, help="pmset log window in hours (default 24)")
    ap.add_argument("--sample", type=int, default=3, help="live-draw samples, 1 s apart (default 3)")
    ap.add_argument("--apply-safe", action="store_true",
                    help="apply Tier 1 battery settings with backup, verify and undo (needs root)")
    ap.add_argument("--yes", action="store_true", help="do not ask before --apply-safe")
    ap.add_argument("--undo", metavar="FILE|latest", help="restore pmset values from a backup TSV")
    ap.add_argument("--fixture-dir", metavar="DIR", help="read captured command output from DIR (demo/tests)")
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.hours < 1 or args.sample < 1:
        ap.error("--hours and --sample must be 1 or more")
    if args.apply_safe and args.json:
        ap.error("--apply-safe cannot be combined with --json")
    if args.apply_safe and args.undo:
        ap.error("--apply-safe and --undo are mutually exclusive")
    if args.fixture_dir and (args.apply_safe or args.undo):
        ap.error("--fixture-dir is read-only")
    if platform.system() != "Darwin" and not test_mode() and not args.fixture_dir:
        sys.stderr.write("mac-tune battery: macOS only (use --fixture-dir to read captured output)\n")
        return 3
    src = Source(args.fixture_dir)
    arch = _hook("MACTUNE_ARCH", "") or ("arm64" if args.fixture_dir else platform.machine())
    if args.apply_safe:
        return apply_safe(src, arch, args.yes)
    if args.undo:
        return undo(src, arch, args.undo)
    report = collect(src, hours=args.hours, samples=args.sample, arch=arch)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
