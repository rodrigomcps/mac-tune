#!/usr/bin/env python3
"""Zero-dependency macOS storage, memory, and I/O benchmark (Intel & Apple Silicon)."""
import argparse
import errno
import fcntl
import hashlib
import json
import math
import os
import platform
import re
import shutil
import sqlite3
import stat
import statistics
import subprocess
import sys
import tempfile
import time
import zlib

# macOS fcntl commands; the fallbacks are the values from <sys/fcntl.h>.
F_NOCACHE = getattr(fcntl, "F_NOCACHE", 48)
F_FULLFSYNC = getattr(fcntl, "F_FULLFSYNC", 51)
# What fcntl answers when the volume or the OS has no such command. Anything else is a real I/O error.
UNSUPPORTED = {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL, errno.ENOTTY}
MIB = 1024 * 1024
SCHEMA_VERSION = 2
HERE = os.path.dirname(os.path.abspath(__file__))


def tool_version():
    try:
        with open(os.path.join(HERE, "..", "VERSION"), encoding="utf-8") as f:
            return f.read().strip() or "2.0.0"
    except OSError:
        return "2.0.0"


def run(args, timeout=25):
    """Return a command's output, or "" when it is missing, fails or times out."""
    try:
        out = subprocess.check_output(args, stderr=subprocess.STDOUT, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.decode("utf-8", "replace").strip()


def rx(pattern, text, cast=float, default=None):
    m = re.search(pattern, text, re.M)
    return cast(m.group(1)) if m else default


def parse_df(text):
    """Second line of `df -k <volume>`."""
    lines = text.splitlines()
    if len(lines) < 2:
        return {}
    p = lines[1].split()
    if len(p) < 8:
        return {}
    try:
        return {"used_gib": round(int(p[2]) / 1048576, 1), "avail_gib": round(int(p[3]) / 1048576, 1),
                "capacity_pct": p[4], "iused": int(p[5])}
    except ValueError:
        return {}


def parse_diskutil(text):
    """Total and free bytes from `diskutil info <volume>`: the APFS container when both of its figures
    are there, otherwise the volume's own pair. The two scopes are never mixed."""
    tot = rx(r"Container Total Space:.*?\((\d+) Bytes\)", text, int)
    free = rx(r"Container Free Space:.*?\((\d+) Bytes\)", text, int)
    if not tot or free is None:
        tot = rx(r"Total Size:.*?\((\d+) Bytes\)", text, int)
        free = rx(r"Volume Free Space:.*?\((\d+) Bytes\)", text, int)
    return tot, free


def parse_swap(text):
    """`sysctl -n vm.swapusage`, in MB."""
    return {"swap_total_mb": rx(r"total\s*=\s*([\d.]+)M", text, float),
            "swap_used_mb": rx(r"used\s*=\s*([\d.]+)M", text, float)}


def parse_vm_stat(text):
    """`vm_stat` page counters; the page size is 16 KB on Apple Silicon and 4 KB on Intel."""
    page = rx(r"page size of (\d+) bytes", text, int, 4096)

    def pages(key):
        return rx(rf"{re.escape(key)}:\s+(\d+)\.", text, int)

    def mb(key):
        n = pages(key)
        return None if n is None else round(n * page / MIB, 1)

    return {"compressed_mb": mb("Pages occupied by compressor"), "wired_mb": mb("Pages wired down"),
            "swapins": pages("Swapins"), "swapouts": pages("Swapouts")}


def parse_cpu_idle(text):
    """Mean idle % from `top -l 3 -n 0 -s 1`, skipping the first sample (it covers the time since boot)."""
    idles = [float(m.group(1)) for m in re.finditer(r"CPU usage:.*?([\d.]+)% idle", text)][1:]
    return round(sum(idles) / len(idles), 1) if idles else None


def system_info():
    arch = platform.machine()
    chip = run(["sysctl", "-n", "machdep.cpu.brand_string"]) or run(["sysctl", "-n", "hw.model"]) or arch
    ram_b = rx(r"^(\d+)$", run(["sysctl", "-n", "hw.memsize"]), int, 0)
    return {
        "macos_version": run(["sw_vers", "-productVersion"]) or platform.mac_ver()[0],
        "macos_build": run(["sw_vers", "-buildVersion"]),
        "arch": arch,
        "chip": chip,
        "cores": os.cpu_count() or 1,
        "ram_gb": round(ram_b / (1024 ** 3)) if ram_b else None,
        "uptime": run(["uptime"]),
    }


def parse_purgeable(text):
    """Purgeable bytes from `diskutil info`, when this macOS prints them (None otherwise)."""
    b = rx(r"Purgeable Space:.*?\((\d+) Bytes\)", text, int)
    return round(b / 1e9, 2) if b is not None else None


def disk_metrics():
    target = "/System/Volumes/Data" if os.path.exists("/System/Volumes/Data") else "/"
    info = run(["diskutil", "info", target])
    tot, free = parse_diskutil(info)
    used = (tot - free) if (tot and free is not None) else None
    images = run(["hdiutil", "info"])
    dmgs = len(re.findall(r"^image-path\s*:", images, re.M)) if images else None
    return {
        "container_total_gb": round(tot / 1e9, 2) if tot else None,
        "container_used_gb": round(used / 1e9, 2) if used is not None else None,
        "container_free_gb": round(free / 1e9, 2) if free is not None else None,
        "container_used_pct": round(100.0 * used / tot, 2) if (tot and used is not None) else None,
        "purgeable_gb": parse_purgeable(info),
        "df": parse_df(run(["df", "-k", target])),
        "mounted_dmgs": dmgs,
    }


def memory_metrics():
    swap = parse_swap(run(["sysctl", "-n", "vm.swapusage"]))
    vm = parse_vm_stat(run(["vm_stat"]))
    return {
        "swap_total_mb": swap["swap_total_mb"],
        "swap_used_mb": swap["swap_used_mb"],
        "memory_free_pct": rx(r"System-wide memory free percentage:\s*(\d+)%", run(["memory_pressure", "-Q"]), int),
        "compressed_mb": vm["compressed_mb"],
        "wired_mb": vm["wired_mb"],
        "swapins": vm["swapins"],
        "swapouts": vm["swapouts"],
    }


def bg_metrics(login_items=False):
    procs = run(["ps", "-A", "-o", "pid="]).splitlines()
    jobs = run(["launchctl", "list"]).splitlines()
    # Opt-in: System Events triggers an Automation (TCC) prompt and can block for 25 s on a first run.
    logins = run(["osascript", "-e", 'tell application "System Events" to count login items']) if login_items else ""
    extra = {} if login_items else {"login_items_note": "pass --login-items"}
    return dict({
        "load_avg": [round(x, 2) for x in os.getloadavg()],
        "process_count": len(procs) if procs else None,
        "third_party_launchd_jobs": len([ln for ln in jobs[1:] if "com.apple." not in ln and ln.strip()]) if jobs else None,
        "login_items_count": int(logins) if logins.isdigit() else None,
        "cpu_idle_pct": parse_cpu_idle(run(["top", "-l", "3", "-n", "0", "-s", "1"])),
    }, **extra)


def _fcntl_supported(fd, cmd, *arg):
    """Run an fcntl command. False when the volume or OS does not have it; a real I/O error is raised."""
    try:
        fcntl.fcntl(fd, cmd, *arg)
        return True
    except OSError as exc:
        if exc.errno in UNSUPPORTED:
            return False
        raise


def _write_file(path, size_mb, chunk, cached):
    """Write size_mb MiB and sync it before returning. Returns (F_FULLFSYNC worked, page cache was off)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        uncached = not cached and _fcntl_supported(fd, F_NOCACHE, 1)
        for _ in range(size_mb):
            view = memoryview(chunk)
            while view:
                view = view[os.write(fd, view):]
        full_sync = _fcntl_supported(fd, F_FULLFSYNC)
        if not full_sync:
            os.fsync(fd)
    finally:
        os.close(fd)
    return full_sync, uncached


def _read_file(path):
    """Read the whole file. Returns (bytes read, page cache was off)."""
    fd = os.open(path, os.O_RDONLY)
    try:
        uncached = _fcntl_supported(fd, F_NOCACHE, 1)
        total = 0
        while True:
            buf = os.read(fd, MIB)
            if not buf:
                return total, uncached
            total += len(buf)
    finally:
        os.close(fd)


def bench_io(size_mb=64, n_files=1000, rounds=3):
    """Sequential write and read (median of `rounds`) plus a small-file metadata test.

    Single runs of the write test vary a lot on a busy Mac, so the median is reported together with the
    slowest and fastest round. The read test uses a second file written with F_NOCACHE: setting F_NOCACHE
    only on the read side, as v1.0.0 did, reads the file straight back from memory and reports RAM speed.

    A figure is only stored under a name whose method really ran. Where the volume has no F_FULLFSYNC the
    write is synced with fsync and stored as seq_write_fsync_mb_s, which --compare does not use; where it
    has no F_NOCACHE the read would come from memory again, so seq_read_uncached_mb_s is null.
    """
    tmp = tempfile.mkdtemp(prefix="mactune_")
    path = os.path.join(tmp, "seq.bin")
    chunk = os.urandom(MIB)
    writes, reads = [], []
    full_sync = uncached = True
    try:
        for _ in range(rounds):
            t0 = time.perf_counter()
            synced, _ = _write_file(path, size_mb, chunk, cached=True)
            writes.append(size_mb / (time.perf_counter() - t0))
            full_sync = full_sync and synced
            os.unlink(path)

            _, written_uncached = _write_file(path, size_mb, chunk, cached=False)
            t0 = time.perf_counter()
            total, read_uncached = _read_file(path)
            reads.append((total / MIB) / (time.perf_counter() - t0))
            uncached = uncached and written_uncached and read_uncached
            os.unlink(path)

        sd = os.path.join(tmp, "meta")
        os.mkdir(sd)
        payload = b"x" * 4096
        t0 = time.perf_counter()
        paths = [os.path.join(sd, f"f{i}") for i in range(n_files)]
        for fp in paths:
            with open(fp, "wb") as f:
                f.write(payload)
        for fp in paths:
            os.stat(fp)
        for fp in paths:
            os.unlink(fp)
        tm = time.perf_counter() - t0
        return {
            ("seq_write_mb_s" if full_sync else "seq_write_fsync_mb_s"): round(statistics.median(writes), 1),
            "seq_write_range_mb_s": [round(min(writes), 1), round(max(writes), 1)],
            "seq_read_uncached_mb_s": round(statistics.median(reads), 1) if uncached else None,
            "seq_rounds": rounds,
            "seq_size_mb": size_mb,
            "small_files_1000_ms": round(tm * 1000, 1),
            "small_files_ops_s": round((n_files * 3) / tm, 1),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bench_sqlite(n_tx=150):
    tmp = tempfile.mkdtemp(prefix="mactune_sql_")
    try:
        conn = sqlite3.connect(os.path.join(tmp, "t.db"))
        try:
            if conn.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
                raise sqlite3.OperationalError("this volume does not support SQLite WAL mode")
            conn.executescript("PRAGMA synchronous=FULL; CREATE TABLE kv(id INTEGER PRIMARY KEY, k TEXT, v BLOB);")
            val, lats, t0 = b"A" * 2048, [], time.perf_counter()
            for i in range(n_tx):
                ts = time.perf_counter()
                conn.execute("INSERT INTO kv(k,v) VALUES(?,?)", (f"k{i}", val))
                conn.commit()
                lats.append((time.perf_counter() - ts) * 1000)
            dt = time.perf_counter() - t0
        finally:
            conn.close()
        lats.sort()
        return {"tx_per_sec": round(n_tx / dt, 1), "median_tx_ms": round(statistics.median(lats), 2),
                "p95_tx_ms": round(lats[int(n_tx * 0.95)], 2)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bench_cpu(rounds=5, size_mb=16):
    """SHA-256 + zlib over size_mb MiB, `rounds` times; the median and the range are reported."""
    data = (b"mac-tune-benchmark-payload-0123456789abcdef" * (size_mb * 25000))[:size_mb * MIB]
    times = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        hashlib.sha256(data).digest()
        zlib.compress(data, level=3)
        times.append(time.perf_counter() - t0)
    dt = statistics.median(times)
    return {"single_core_ms": round(dt * 1000, 1), "single_core_mb_s": round(size_mb / dt, 1),
            "single_core_range_mb_s": [round(size_mb / max(times), 1), round(size_mb / min(times), 1)],
            "cpu_rounds": rounds}


def attempt(bench, *args):
    """Run one benchmark. A Mac with a full disk is exactly where this tool gets used, so a write that
    fails is recorded as {"error": ...} and the rest of the report is still produced."""
    try:
        return bench(*args)
    except (OSError, sqlite3.Error) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _dig(d, path):
    for k in path.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


# (label, path, unit, better): better is "higher", "lower" or None (no verdict)
COMPARE_ROWS = [
    ("APFS Free Space", "disk.container_free_gb", "GB", "higher"),
    ("APFS Used", "disk.container_used_pct", "%", "lower"),
    ("Inodes Used", "disk.df.iused", "", None),
    ("Mounted DMGs", "disk.mounted_dmgs", "", "lower"),
    ("Swap Used", "memory.swap_used_mb", "MB", "lower"),
    ("Memory Free", "memory.memory_free_pct", "%", "higher"),
    ("Compressed RAM", "memory.compressed_mb", "MB", "lower"),
    ("Wired RAM", "memory.wired_mb", "MB", None),
    ("3rd-Party Launchd Jobs", "cpu_bg.third_party_launchd_jobs", "", "lower"),
    ("SSD Seq Write (F_FULLFSYNC)", "bench_disk.seq_write_mb_s", "MB/s", "higher"),
    ("SSD Seq Read (uncached)", "bench_disk.seq_read_uncached_mb_s", "MB/s", "higher"),
    ("Metadata 1k Files", "bench_disk.small_files_1000_ms", "ms", "lower"),
    ("SQLite WAL Sync", "bench_sqlite.tx_per_sec", "tx/s", "higher"),
    ("CPU Single-Core", "bench_cpu.single_core_mb_s", "MB/s", "higher"),
    ("DarkWake/UserWake", "power.darkwake_ratio", "×", "lower"),
    ("Sleep Drain", "power.sleep_drain_pct_per_hr_24h", "%/h", "lower"),
    ("Live Draw (indicative)", "power.live_draw_w", "W", "lower"),
]
# rows whose noise range is stored next to them: overlapping ranges mean "~ noise"
RANGE_KEYS = {"bench_disk.seq_write_mb_s": "bench_disk.seq_write_range_mb_s",
              "bench_cpu.single_core_mb_s": "bench_cpu.single_core_range_mb_s",
              "power.live_draw_w": "power.live_draw_range_w"}
MIN_SLEEP_HOURS = 6.0  # battery sleep needed on both sides before a sleep-drain verdict


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _fmt(v):
    return f"{v:,.0f}" if isinstance(v, int) else f"{v:,.1f}"


def load_report(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as exc:
        sys.exit(f"benchmark.py: cannot read {path}: {exc.strerror or exc}")
    except ValueError as exc:
        sys.exit(f"benchmark.py: {path} is not valid JSON: {exc}")
    if not isinstance(data, dict):
        sys.exit(f"benchmark.py: {path} is not a benchmark report")
    return data


def _range(report, path):
    r = _dig(report, RANGE_KEYS[path]) if path in RANGE_KEYS else None
    if isinstance(r, (list, tuple)) and len(r) == 2 and all(_is_number(x) for x in r):
        return min(r), max(r)
    return None


def _verdict(path, better, vb, va, before, after):
    if path == "power.sleep_drain_pct_per_hr_24h":
        hours = (_dig(before, "power.sleep_battery_hours"), _dig(after, "power.sleep_battery_hours"))
        if not all(_is_number(h) and h >= MIN_SLEEP_HOURS for h in hours):
            return "insufficient data"
    if better is None:
        return "—"
    rb, ra = _range(before, path), _range(after, path)
    if rb and ra and rb[0] <= ra[1] and ra[0] <= rb[1]:
        return "~ noise"
    if va == vb:
        return "—"
    return "better" if (va > vb) == (better == "higher") else "worse"


def _delta(diff, vb, va, unit):
    sign = "+" if diff > 0 else ""
    if unit == "%":
        return f"{sign}{_fmt(diff)} pp"  # a change of a percentage is in points, never a percent of a percent
    sfx = f" {unit}" if unit else ""
    text = f"{sign}{_fmt(diff)}{sfx}"
    # a relative change on a base under 1% of the new value (or zero) is a vanity number: left out
    if vb != 0 and abs(vb) >= 0.01 * abs(va):
        text += f" ({diff / vb * 100:+.1f}%)"
    return text


def compare_table(before, after):
    """Markdown table of the metrics both reports have as numbers, with a direction-aware verdict.
    Reads v1 reports (no schema_version) and v2 reports alike."""
    lines = ["| Metric | Before | After | Delta | Verdict |", "| :--- | ---: | ---: | ---: | :--- |"]
    sizes = _dig(before, "bench_disk.seq_size_mb"), _dig(after, "bench_disk.seq_size_mb")
    same_size = None in sizes or sizes[0] == sizes[1]  # reports from before the size was stored are compared as before
    for label, path, unit, better in COMPARE_ROWS:
        if path.startswith("bench_disk.seq_") and not same_size:
            continue  # runs with different --size-mb are not comparable
        vb, va = _dig(before, path), _dig(after, path)
        if not _is_number(vb) or not _is_number(va):
            continue
        diff = va - vb
        sfx = "" if not unit else ("%" if unit == "%" else f" {unit}")
        lines.append(f"| {label} | {_fmt(vb)}{sfx} | {_fmt(va)}{sfx} | {_delta(diff, vb, va, unit)} | "
                     f"{_verdict(path, better, vb, va, before, after)} |")
    return "\n".join(lines)


def write_report(path, text):
    """Write the report to a new file of its own next to `path` and rename it over `path`, so a disk
    that fills up mid-write cannot destroy a baseline saved earlier under the same name. The report
    keeps the permissions the old file had, or gets the usual ones for a new file."""
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    if os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)):
        # a symlink, a pipe or /dev/stdout: write through it, as before, instead of replacing it
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return
    if os.path.exists(path) and not os.access(path, os.W_OK):
        raise PermissionError(errno.EACCES, "the existing report is write-protected", path)
    try:
        fd, tmp = tempfile.mkstemp(prefix=".mactune-", suffix=".tmp", dir=os.path.dirname(os.path.abspath(path)))
    except PermissionError:
        # the folder is read-only but the report itself may be writable: write into it, as v1.0.0 did
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def power_metrics():
    """Battery & sleep summary from power.py (same folder). None when it is missing or fails; every field
    is None on a Mac without a battery."""
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import power
        return power.summary(power.collect(power.Source(), hours=24, samples=1, measure_sizes=False))
    except Exception:  # the benchmark must never fail because of the battery probe
        return None


def collect(size_mb, login_items=False):
    return {
        "schema_version": SCHEMA_VERSION,
        "tool_version": tool_version(),
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "system": system_info(),
        "disk": disk_metrics(),
        "memory": memory_metrics(),
        "cpu_bg": bg_metrics(login_items),
        "power": power_metrics(),
        "bench_disk": attempt(bench_io, size_mb),
        "bench_sqlite": attempt(bench_sqlite),
        "bench_cpu": attempt(bench_cpu),
    }


def main():
    ap = argparse.ArgumentParser(description="mac-tune benchmark & comparison tool")
    ap.add_argument("--out", help="Write JSON report to file")
    ap.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="Compare two JSON benchmark files")
    ap.add_argument("--size-mb", type=int, default=64,
                    help="Sequential I/O test size in MB (default: 64); written and read 3 times, median reported")
    ap.add_argument("--login-items", action="store_true",
                    help="also count login items via System Events (may show an Automation prompt)")
    args = ap.parse_args()
    if args.compare:
        print(compare_table(load_report(args.compare[0]), load_report(args.compare[1])))
        return
    if args.size_mb < 1:
        ap.error("--size-mb must be 1 or more")
    if platform.system() != "Darwin":
        sys.exit("benchmark.py must be run on macOS (Darwin).")
    res = collect(args.size_mb, login_items=args.login_items)
    text = json.dumps(res, indent=2)
    if args.out:
        try:
            write_report(args.out, text + "\n")
        except OSError as exc:
            sys.exit(f"benchmark.py: cannot write {args.out}: {exc.strerror or exc}")
        d, m, io = res["disk"], res["memory"], res["bench_disk"]
        if "seq_write_mb_s" in io:
            write = f"{io['seq_write_mb_s']} MB/s"
        elif "seq_write_fsync_mb_s" in io:
            write = f"{io['seq_write_fsync_mb_s']} MB/s (fsync only, no F_FULLFSYNC on this volume)"
        else:
            write = f"failed ({io.get('error')})"
        print(f"Saved {args.out} | Free: {d['container_free_gb']} GB | Swap: {m['swap_used_mb']} MB | "
              f"Mem Free: {m['memory_free_pct']}% | Write: {write}")
    else:
        print(text)


if __name__ == "__main__":
    main()
