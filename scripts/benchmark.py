#!/usr/bin/env python3
"""Zero-dependency macOS storage, memory, and I/O benchmark (Intel & Apple Silicon)."""
import argparse, fcntl, hashlib, json, os, platform, re, shutil, sqlite3, subprocess, sys, tempfile, time, zlib

F_NOCACHE, F_FULLFSYNC = 48, 51


def run(cmd, timeout=25):
    try:
        return subprocess.check_output(cmd, shell=True, stderr=subprocess.STDOUT, timeout=timeout).decode("utf-8", "replace").strip()
    except Exception:
        return ""


def rx(pattern, text, cast=float, default=None):
    m = re.search(pattern, text, re.M)
    return cast(m.group(1)) if m else default


def system_info():
    arch = platform.machine()
    chip = run("sysctl -n machdep.cpu.brand_string") or run("sysctl -n hw.model") or arch
    ram_b = rx(r"^(\d+)$", run("sysctl -n hw.memsize"), int, 0)
    return {
        "macos_version": run("sw_vers -productVersion") or platform.mac_ver()[0],
        "macos_build": run("sw_vers -buildVersion"),
        "arch": arch,
        "chip": chip,
        "cores": os.cpu_count() or 1,
        "ram_gb": round(ram_b / (1024 ** 3)) if ram_b else None,
        "uptime": run("uptime"),
    }


def disk_metrics():
    target = "/System/Volumes/Data" if os.path.exists("/System/Volumes/Data") else "/"
    lines = run(f"df -k {target}").splitlines()
    df = {}
    if len(lines) >= 2:
        p = lines[1].split()
        if len(p) >= 8:
            df = {"used_gib": round(int(p[2]) / 1048576, 1), "avail_gib": round(int(p[3]) / 1048576, 1),
                  "capacity_pct": p[4], "iused": int(p[5])}
    du = run(f"diskutil info {target}")
    tot = rx(r"Container Total Space:.*?\((\d+) Bytes\)", du, int) or rx(r"Total Size:.*?\((\d+) Bytes\)", du, int)
    free = rx(r"Container Free Space:.*?\((\d+) Bytes\)", du, int) or rx(r"Volume Free Space:.*?\((\d+) Bytes\)", du, int)
    used = (tot - free) if (tot and free is not None) else None
    dmgs = len(re.findall(r"^image-path\s*:", run("hdiutil info"), re.M))
    return {
        "container_total_gb": round(tot / 1e9, 2) if tot else None,
        "container_used_gb": round(used / 1e9, 2) if used is not None else None,
        "container_free_gb": round(free / 1e9, 2) if free is not None else None,
        "container_used_pct": round(100.0 * used / tot, 2) if (tot and used is not None) else None,
        "df": df,
        "mounted_dmgs": dmgs,
    }


def memory_metrics():
    swap = run("sysctl -n vm.swapusage")
    vm = run("vm_stat")
    ps = rx(r"page size of (\d+) bytes", vm, int, 4096)
    val = lambda k: rx(rf"{re.escape(k)}:\s+(\d+)\.", vm, int, 0)
    mb = lambda k: round(val(k) * ps / (1024 * 1024), 1)
    return {
        "swap_total_mb": rx(r"total\s*=\s*([\d.]+)M", swap, float, 0.0),
        "swap_used_mb": rx(r"used\s*=\s*([\d.]+)M", swap, float, 0.0),
        "memory_free_pct": rx(r"System-wide memory free percentage:\s*(\d+)%", run("memory_pressure -Q"), int),
        "compressed_mb": mb("Pages occupied by compressor"),
        "wired_mb": mb("Pages wired down"),
        "swapins": val("Swapins"),
        "swapouts": val("Swapouts"),
    }


def bg_metrics():
    procs = len(run("ps -A -o pid=").splitlines())
    jobs = max(0, len([l for l in run("launchctl list").splitlines()[1:] if "com.apple." not in l and l.strip()]))
    li_raw = run('osascript -e \'tell application "System Events" to get the name of every login item\'')
    li_count = len([x for x in li_raw.split(",") if x.strip()]) if li_raw and "execution error" not in li_raw else None
    idles = [float(m.group(1)) for m in re.finditer(r"([\d.]+)% idle", run("top -l 3 -n 0 -s 1 | grep 'CPU usage:'"))][1:]
    return {
        "load_avg": [round(x, 2) for x in os.getloadavg()],
        "process_count": procs,
        "third_party_launchd_jobs": jobs,
        "login_items_count": li_count,
        "cpu_idle_pct": round(sum(idles) / len(idles), 1) if idles else None,
    }


def bench_io(size_mb=64, n_files=1000):
    tmp = tempfile.mkdtemp(prefix="mactune_")
    path = os.path.join(tmp, "seq.bin")
    chunk = os.urandom(1024 * 1024)
    try:
        t0 = time.perf_counter()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            for _ in range(size_mb):
                os.write(fd, chunk)
            fcntl.fcntl(fd, F_FULLFSYNC)
        finally:
            os.close(fd)
        tw = time.perf_counter() - t0

        t0 = time.perf_counter()
        fd = os.open(path, os.O_RDONLY)
        try:
            fcntl.fcntl(fd, F_NOCACHE, 1)
            total = 0
            while buf := os.read(fd, 1024 * 1024):
                total += len(buf)
        finally:
            os.close(fd)
        tr = time.perf_counter() - t0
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
            "seq_write_mb_s": round(size_mb / tw, 1),
            "seq_read_nocache_mb_s": round((total / 1048576) / tr, 1),
            "small_files_1000_ms": round(tm * 1000, 1),
            "small_files_ops_s": round((n_files * 3) / tm, 1),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bench_sqlite(n_tx=150):
    tmp = tempfile.mkdtemp(prefix="mactune_sql_")
    try:
        conn = sqlite3.connect(os.path.join(tmp, "t.db"))
        conn.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; CREATE TABLE kv(id INTEGER PRIMARY KEY, k TEXT, v BLOB);")
        val, lats, t0 = b"A" * 2048, [], time.perf_counter()
        for i in range(n_tx):
            ts = time.perf_counter()
            conn.execute("INSERT INTO kv(k,v) VALUES(?,?)", (f"k{i}", val))
            conn.commit()
            lats.append((time.perf_counter() - ts) * 1000)
        dt = time.perf_counter() - t0
        conn.close()
        lats.sort()
        return {"tx_per_sec": round(n_tx / dt, 1), "median_tx_ms": round(lats[n_tx // 2], 2), "p95_tx_ms": round(lats[int(n_tx * 0.95)], 2)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bench_cpu():
    data = (b"mac-tune-benchmark-payload-0123456789abcdef" * 400000)[:16 * 1024 * 1024]
    t0 = time.perf_counter()
    hashlib.sha256(data).digest()
    zlib.compress(data, level=3)
    dt = time.perf_counter() - t0
    return {"single_core_ms": round(dt * 1000, 1), "single_core_mb_s": round(16.0 / dt, 1)}


def _dig(d, path):
    for k in path.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def compare(before_path, after_path):
    b, a = json.load(open(before_path)), json.load(open(after_path))
    rows = [
        ("APFS Free Space", "disk.container_free_gb", "GB"),
        ("APFS Used", "disk.container_used_pct", "%"),
        ("Inodes Used", "disk.df.iused", ""),
        ("Mounted DMGs", "disk.mounted_dmgs", ""),
        ("Swap Used", "memory.swap_used_mb", "MB"),
        ("Memory Free", "memory.memory_free_pct", "%"),
        ("Compressed RAM", "memory.compressed_mb", "MB"),
        ("Wired RAM", "memory.wired_mb", "MB"),
        ("3rd-Party Launchd Jobs", "cpu_bg.third_party_launchd_jobs", ""),
        ("SSD Seq Write (F_FULLFSYNC)", "bench_disk.seq_write_mb_s", "MB/s"),
        ("SSD Seq Read (F_NOCACHE)", "bench_disk.seq_read_nocache_mb_s", "MB/s"),
        ("Metadata 1k Files", "bench_disk.small_files_1000_ms", "ms"),
        ("SQLite WAL Sync", "bench_sqlite.tx_per_sec", "tx/s"),
        ("CPU Single-Core", "bench_cpu.single_core_mb_s", "MB/s"),
    ]
    print("| Metric | Before | After | Delta |")
    print("| :--- | ---: | ---: | ---: |")
    for label, path, unit in rows:
        vb, va = _dig(b, path), _dig(a, path)
        if not isinstance(vb, (int, float)) or not isinstance(va, (int, float)):
            continue
        diff = va - vb
        pct = f" ({diff / vb * 100:+.1f}%)" if vb else ""
        sfx = f" {unit}" if unit else ""
        fmt = lambda v: f"{v:,.0f}" if isinstance(v, int) else f"{v:,.1f}"
        sign = "+" if diff > 0 else ""
        print(f"| {label} | {fmt(vb)}{sfx} | {fmt(va)}{sfx} | {sign}{fmt(diff)}{sfx}{pct} |")


def main():
    ap = argparse.ArgumentParser(description="mac-tune benchmark & comparison tool")
    ap.add_argument("--out", help="Write JSON report to file")
    ap.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="Compare two JSON benchmark files")
    ap.add_argument("--size-mb", type=int, default=64, help="Sequential I/O test size in MB (default: 64)")
    args = ap.parse_args()
    if args.compare:
        return compare(*args.compare)
    if platform.system() != "Darwin":
        sys.exit("benchmark.py must be run on macOS (Darwin).")
    res = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "system": system_info(),
        "disk": disk_metrics(),
        "memory": memory_metrics(),
        "cpu_bg": bg_metrics(),
        "bench_disk": bench_io(args.size_mb),
        "bench_sqlite": bench_sqlite(),
        "bench_cpu": bench_cpu(),
    }
    text = json.dumps(res, indent=2)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text + "\n")
        d, m, io = res["disk"], res["memory"], res["bench_disk"]
        print(f"Saved {args.out} | Free: {d['container_free_gb']} GB | Swap: {m['swap_used_mb']} MB | "
              f"Mem Free: {m['memory_free_pct']}% | Write: {io['seq_write_mb_s']} MB/s")
    else:
        print(text)


if __name__ == "__main__":
    main()
