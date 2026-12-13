"""Unit tests for scripts/benchmark.py. Standard library only; runs on macOS and Linux."""
import errno
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "scripts", "benchmark.py")
CASE_STUDY = os.path.join(REPO, "benchmarks", "case-study-m4-air.json")

spec = importlib.util.spec_from_file_location("benchmark", SCRIPT)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)

DF_K = """Filesystem   1024-blocks      Used Available Capacity iused      ifree %iused  Mounted on
/dev/disk3s5   239362496 108236056 105465188    51% 2072070 1054651880    0%   /System/Volumes/Data"""

DISKUTIL_APFS = """   Volume Used Space:         110.8 GB (110833614848 Bytes) (exactly 216471904 512-Byte-Units)
   Container Total Space:     245.1 GB (245107195904 Bytes) (exactly 478724992 512-Byte-Units)
   Container Free Space:      108.0 GB (107996446720 Bytes) (exactly 210930560 512-Byte-Units)"""

DISKUTIL_HFS = """   Total Size:                500.1 GB (500107862016 Bytes) (exactly 976773168 512-Byte-Units)
   Volume Free Space:         120.5 GB (120500000000 Bytes) (exactly 235351562 512-Byte-Units)"""

VM_STAT_ARM = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                                     5242.
Pages wired down:                             139088.
Pages occupied by compressor:                 350184.
Swapins:                                          12.
Swapouts:                                         34."""

VM_STAT_INTEL = """Mach Virtual Memory Statistics: (page size of 4096 bytes)
Pages wired down:                             512000.
Pages occupied by compressor:                 256000.
Swapins:                                           0.
Swapouts:                                          0."""

TOP = """CPU usage: 12.29% user, 14.61% sys, 73.10% idle
CPU usage: 10.50% user, 7.88% sys, 81.62% idle
CPU usage: 9.00% user, 6.00% sys, 85.00% idle"""


class Parsers(unittest.TestCase):
    def test_df(self):
        self.assertEqual(benchmark.parse_df(DF_K),
                         {"used_gib": 103.2, "avail_gib": 100.6, "capacity_pct": "51%", "iused": 2072070})

    def test_df_unexpected_output(self):
        self.assertEqual(benchmark.parse_df(""), {})
        self.assertEqual(benchmark.parse_df("Filesystem\nshort line"), {})
        self.assertEqual(benchmark.parse_df("h\n/dev/x a b c d e f g h"), {})

    def test_diskutil_apfs(self):
        self.assertEqual(benchmark.parse_diskutil(DISKUTIL_APFS), (245107195904, 107996446720))

    def test_diskutil_non_apfs(self):
        self.assertEqual(benchmark.parse_diskutil(DISKUTIL_HFS), (500107862016, 120500000000))

    def test_diskutil_full_container_is_zero_not_missing(self):
        text = DISKUTIL_APFS.replace("107996446720 Bytes", "0 Bytes")
        self.assertEqual(benchmark.parse_diskutil(text), (245107195904, 0))

    def test_diskutil_empty(self):
        self.assertEqual(benchmark.parse_diskutil(""), (None, None))

    def test_swap(self):
        text = "total = 4096.00M  used = 2463.56M  free = 1632.44M  (encrypted)"
        self.assertEqual(benchmark.parse_swap(text), {"swap_total_mb": 4096.0, "swap_used_mb": 2463.56})

    def test_output_that_could_not_be_collected_is_null_not_zero(self):
        self.assertEqual(benchmark.parse_swap(""), {"swap_total_mb": None, "swap_used_mb": None})
        self.assertEqual(benchmark.parse_vm_stat(""),
                         {"compressed_mb": None, "wired_mb": None, "swapins": None, "swapouts": None})

    def test_diskutil_never_mixes_container_and_volume_figures(self):
        text = DISKUTIL_APFS.replace("Container Free Space", "Something Else") + "\n" + DISKUTIL_HFS
        self.assertEqual(benchmark.parse_diskutil(text), (500107862016, 120500000000))

    def test_vm_stat_uses_the_reported_page_size(self):
        arm = benchmark.parse_vm_stat(VM_STAT_ARM)
        self.assertEqual(arm, {"compressed_mb": 5471.6, "wired_mb": 2173.2, "swapins": 12, "swapouts": 34})
        intel = benchmark.parse_vm_stat(VM_STAT_INTEL)
        self.assertEqual(intel, {"compressed_mb": 1000.0, "wired_mb": 2000.0, "swapins": 0, "swapouts": 0})

    def test_cpu_idle_skips_the_first_sample(self):
        self.assertEqual(benchmark.parse_cpu_idle(TOP), 83.3)
        self.assertIsNone(benchmark.parse_cpu_idle(""))
        self.assertIsNone(benchmark.parse_cpu_idle("CPU usage: 1% user, 1% sys, 98% idle"))

    def test_run_returns_empty_string_for_a_missing_command(self):
        self.assertEqual(benchmark.run(["mac-tune-no-such-command"]), "")
        self.assertEqual(benchmark.run([sys.executable, "-c", "import sys; sys.exit(3)"]), "")


class Benchmarks(unittest.TestCase):
    def io_bench_with_fcntl(self, fake):
        real = benchmark.fcntl.fcntl
        benchmark.fcntl.fcntl = fake
        try:
            return benchmark.bench_io(size_mb=1, n_files=20, rounds=3)
        finally:
            benchmark.fcntl.fcntl = real

    def test_io_bench_reports_every_metric_and_cleans_up(self):
        before = set(os.listdir(tempfile.gettempdir()))
        res = self.io_bench_with_fcntl(lambda *args: 0)  # a volume where F_FULLFSYNC and F_NOCACHE work
        self.assertEqual(sorted(res), ["seq_read_uncached_mb_s", "seq_rounds", "seq_size_mb", "seq_write_mb_s",
                                       "seq_write_range_mb_s", "small_files_1000_ms", "small_files_ops_s"])
        low, high = res.pop("seq_write_range_mb_s")
        self.assertTrue(0 < low <= res["seq_write_mb_s"] <= high)
        self.assertEqual(res["seq_rounds"], 3)
        self.assertTrue(all(v > 0 for v in res.values()))
        leftovers = [n for n in set(os.listdir(tempfile.gettempdir())) - before if n.startswith("mactune_")]
        self.assertEqual(leftovers, [])

    def test_a_fallback_is_never_stored_under_the_real_methods_name(self):
        def unsupported(*args):
            raise OSError(errno.EINVAL, "Invalid argument")

        res = self.io_bench_with_fcntl(unsupported)
        self.assertNotIn("seq_write_mb_s", res)       # no F_FULLFSYNC: not comparable, so another key
        self.assertGreater(res["seq_write_fsync_mb_s"], 0)
        self.assertIsNone(res["seq_read_uncached_mb_s"])  # no F_NOCACHE: it would be RAM speed again
        table = benchmark.compare_table({"bench_disk": res}, {"bench_disk": res})
        self.assertNotIn("Seq", table)

    def test_a_real_io_error_is_not_mistaken_for_an_unsupported_volume(self):
        def broken(*args):
            raise OSError(errno.EIO, "Input/output error")

        with self.assertRaises(OSError):
            self.io_bench_with_fcntl(broken)

    def test_sqlite_and_cpu_bench(self):
        self.assertEqual(sorted(benchmark.bench_sqlite(n_tx=20)), ["median_tx_ms", "p95_tx_ms", "tx_per_sec"])
        cpu = benchmark.bench_cpu(rounds=5, size_mb=1)
        self.assertEqual(sorted(cpu), ["cpu_rounds", "single_core_mb_s", "single_core_ms", "single_core_range_mb_s"])
        low, high = cpu["single_core_range_mb_s"]
        self.assertTrue(0 < low <= cpu["single_core_mb_s"] <= high)
        self.assertEqual(cpu["cpu_rounds"], 5)

    def test_a_failing_benchmark_is_recorded_not_raised(self):
        def disk_full():
            raise OSError(28, "No space left on device")

        self.assertEqual(benchmark.attempt(disk_full), {"error": "OSError: [Errno 28] No space left on device"})


class Compare(unittest.TestCase):
    def row(self, table, label):
        rows = [ln for ln in table.splitlines() if ln.startswith(f"| {label} |")]
        return rows[0] if rows else None

    def test_case_study_table(self):
        with open(CASE_STUDY, encoding="utf-8") as f:
            stages = json.load(f)["stages"]
        table = benchmark.compare_table(stages["before"], stages["post_reboot"]).splitlines()
        self.assertEqual(table[0], "| Metric | Before | After | Delta | Verdict |")
        # a 0.42 GB base is under 1% of 117.7 GB: no "+27926.2%" vanity number
        self.assertIn("| APFS Free Space | 0.4 GB | 117.7 GB | +117.3 GB | better |", table)
        self.assertIn("| Swap Used | 2,463.6 MB | 0.0 MB | -2,463.6 MB (-100.0%) | better |", table)
        self.assertIn("| Mounted DMGs | 4 | 0 | -4 (-100.0%) | better |", table)
        # percentages change in points, never in a percent of a percent
        self.assertIn("| Memory Free | 53% | 71% | +18 pp | better |", table)
        self.assertIn("| APFS Used | 99.8% | 52.0% | -47.9 pp | better |", table)
        self.assertNotIn("27926", "\n".join(table))

    def test_case_study_renamed_cached_read_key(self):
        with open(CASE_STUDY, encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn("seq_read_cached_v1_invalid_mb_s", data["_notes"])
        for stage in data["stages"].values():
            self.assertNotIn("seq_read_nocache_mb_s", stage["benchmarks"])
            self.assertIn("seq_read_cached_v1_invalid_mb_s", stage["benchmarks"])
        self.assertNotIn("seq_read_nocache", json.dumps(data))

    def test_rows_missing_or_failed_on_either_side_are_left_out(self):
        before = {"disk": {"container_free_gb": 1.0}, "bench_disk": {"error": "OSError: disk full"}}
        after = {"disk": {"container_free_gb": 3.5}, "bench_disk": {"seq_write_mb_s": 900.0}}
        table = benchmark.compare_table(before, after).splitlines()
        self.assertEqual(table[2:], ["| APFS Free Space | 1.0 GB | 3.5 GB | +2.5 GB (+250.0%) | better |"])

    def test_cached_read_figures_from_v1_0_0_are_not_compared(self):
        old = {"bench_disk": {"seq_read_cached_v1_invalid_mb_s": 15501.1, "seq_read_nocache_mb_s": 15501.1,
                              "seq_write_mb_s": 1000.0}}
        new = {"bench_disk": {"seq_read_uncached_mb_s": 1300.0, "seq_write_mb_s": 1200.0}}
        table = benchmark.compare_table(old, new)
        self.assertNotIn("Seq Read", table)
        self.assertIn("| SSD Seq Write (F_FULLFSYNC) | 1,000.0 MB/s | 1,200.0 MB/s | +200.0 MB/s (+20.0%) | better |",
                      table)

    def test_direction_aware_verdicts(self):
        a = {"memory": {"swap_used_mb": 100.0, "memory_free_pct": 40}, "bench_disk": {"small_files_1000_ms": 90.0}}
        b = {"memory": {"swap_used_mb": 500.0, "memory_free_pct": 40}, "bench_disk": {"small_files_1000_ms": 80.0}}
        t = benchmark.compare_table(a, b)
        self.assertTrue(self.row(t, "Swap Used").endswith("| worse |"))
        self.assertTrue(self.row(t, "Metadata 1k Files").endswith("| better |"))
        self.assertEqual(self.row(t, "Memory Free"), "| Memory Free | 40% | 40% | 0 pp | — |")
        t = benchmark.compare_table({"memory": {"wired_mb": 1.0}}, {"memory": {"wired_mb": 2.0}})
        self.assertTrue(self.row(t, "Wired RAM").endswith("| — |"))  # no better direction

    def test_overlapping_ranges_are_noise(self):
        a = {"bench_disk": {"seq_write_mb_s": 1355.3, "seq_write_range_mb_s": [294.0, 1615.0]}}
        b = {"bench_disk": {"seq_write_mb_s": 1724.6, "seq_write_range_mb_s": [1100.0, 1800.0]}}
        self.assertTrue(self.row(benchmark.compare_table(a, b), "SSD Seq Write (F_FULLFSYNC)").endswith("| ~ noise |"))
        b["bench_disk"]["seq_write_range_mb_s"] = [1700.0, 1800.0]
        self.assertTrue(self.row(benchmark.compare_table(a, b), "SSD Seq Write (F_FULLFSYNC)").endswith("| better |"))
        del a["bench_disk"]["seq_write_range_mb_s"]  # v1 report: no range, plain verdict
        self.assertTrue(self.row(benchmark.compare_table(a, b), "SSD Seq Write (F_FULLFSYNC)").endswith("| better |"))

    def test_suppressed_relative_percent(self):
        t = benchmark.compare_table({"memory": {"swap_used_mb": 0.5}}, {"memory": {"swap_used_mb": 100.0}})
        self.assertEqual(self.row(t, "Swap Used"), "| Swap Used | 0.5 MB | 100.0 MB | +99.5 MB | worse |")
        t = benchmark.compare_table({"memory": {"swap_used_mb": 1.0}}, {"memory": {"swap_used_mb": 100.0}})
        self.assertIn("(+9900.0%)", self.row(t, "Swap Used"))  # exactly 1%: still shown

    def test_power_rows(self):
        a = {"power": {"darkwake_ratio": 6.0, "sleep_drain_pct_per_hr_24h": 4.1, "sleep_battery_hours": 8.0,
                       "live_draw_w": 18.4, "live_draw_range_w": [16.9, 29.0]}}
        b = {"power": {"darkwake_ratio": 1.5, "sleep_drain_pct_per_hr_24h": 0.8, "sleep_battery_hours": 7.0,
                       "live_draw_w": 9.0, "live_draw_range_w": [8.5, 9.5]}}
        t = benchmark.compare_table(a, b)
        self.assertEqual(self.row(t, "DarkWake/UserWake"),
                         "| DarkWake/UserWake | 6.0 × | 1.5 × | -4.5 × (-75.0%) | better |")
        self.assertTrue(self.row(t, "Sleep Drain").endswith("| better |"))
        self.assertIn("-3.3 %/h", self.row(t, "Sleep Drain"))
        self.assertTrue(self.row(t, "Live Draw (indicative)").endswith("| better |"))
        b["power"]["sleep_battery_hours"] = 5.9
        self.assertTrue(self.row(benchmark.compare_table(a, b), "Sleep Drain").endswith("| insufficient data |"))
        del b["power"]["sleep_battery_hours"]
        self.assertTrue(self.row(benchmark.compare_table(a, b), "Sleep Drain").endswith("| insufficient data |"))

    def test_power_rows_skipped_when_either_side_is_null(self):
        a = {"power": None, "disk": {"container_free_gb": 1.0}}
        b = {"power": {"darkwake_ratio": 1.5, "live_draw_w": None}, "disk": {"container_free_gb": 2.0}}
        t = benchmark.compare_table(a, b)
        self.assertNotIn("DarkWake", t)
        self.assertNotIn("Live Draw", t)
        self.assertIn("APFS Free Space", t)

    def test_v1_and_v2_reports_compare(self):
        v1 = {"disk": {"container_free_gb": 10.0}, "bench_cpu": {"single_core_mb_s": 800.0}}
        v2 = {"schema_version": 2, "tool_version": "2.0.0", "disk": {"container_free_gb": 20.0},
              "bench_cpu": {"single_core_mb_s": 880.0, "single_core_range_mb_s": [850.0, 900.0]}, "power": None}
        t = benchmark.compare_table(v1, v2)
        self.assertIn("| APFS Free Space | 10.0 GB | 20.0 GB | +10.0 GB (+100.0%) | better |", t)
        self.assertTrue(self.row(t, "CPU Single-Core").endswith("| better |"))

    def test_runs_with_different_sizes_are_not_compared(self):
        a = {"bench_disk": {"seq_write_mb_s": 900.0, "seq_size_mb": 64, "small_files_1000_ms": 90.0}}
        b = {"bench_disk": {"seq_write_mb_s": 300.0, "seq_size_mb": 8, "small_files_1000_ms": 95.0}}
        table = benchmark.compare_table(a, b)
        self.assertNotIn("Seq", table)
        self.assertIn("Metadata 1k Files", table)
        self.assertIn("Seq Write", benchmark.compare_table(a, a))

    def test_values_that_are_not_finite_numbers_are_left_out(self):
        table = benchmark.compare_table({"disk": {"mounted_dmgs": float("nan")}}, {"disk": {"mounted_dmgs": 2}})
        self.assertNotIn("Mounted DMGs", table)

    def test_zero_baseline_has_no_percentage(self):
        table = benchmark.compare_table({"disk": {"mounted_dmgs": 0}}, {"disk": {"mounted_dmgs": 2}})
        self.assertIn("| Mounted DMGs | 0 | 2 | +2 | worse |", table.splitlines())


class Report(unittest.TestCase):
    def patched(self, **attrs):
        real = {k: getattr(benchmark, k) for k in attrs}
        for k, v in attrs.items():
            setattr(benchmark, k, v)
        return real

    def restore(self, real):
        for k, v in real.items():
            setattr(benchmark, k, v)

    def test_login_items_are_opt_in(self):
        calls = []

        def fake_run(args, timeout=25):
            calls.append(args[0])
            return "7" if args[0] == "osascript" else ""

        real = self.patched(run=fake_run)
        try:
            res = benchmark.bg_metrics()
            self.assertNotIn("osascript", calls)
            self.assertIsNone(res["login_items_count"])
            self.assertEqual(res["login_items_note"], "pass --login-items")
            res = benchmark.bg_metrics(login_items=True)
            self.assertIn("osascript", calls)
            self.assertEqual(res["login_items_count"], 7)
            self.assertNotIn("login_items_note", res)
        finally:
            self.restore(real)

    def fake_collect(self, power_fn):
        real = self.patched(run=lambda args, timeout=25: "", bench_io=lambda size_mb: {"seq_size_mb": size_mb},
                            bench_sqlite=lambda: {}, bench_cpu=lambda: {}, power_metrics=power_fn)
        try:
            return benchmark.collect(1)
        finally:
            self.restore(real)

    def test_schema_version_tool_version_and_power(self):
        rep = self.fake_collect(lambda: {"has_battery": False, "live_draw_w": None})
        self.assertEqual(rep["schema_version"], 2)
        with open(os.path.join(REPO, "VERSION"), encoding="utf-8") as f:
            self.assertEqual(rep["tool_version"], f.read().strip())
        self.assertEqual(rep["power"], {"has_battery": False, "live_draw_w": None})
        self.assertIsNone(rep["cpu_bg"]["login_items_count"])

    def test_power_failure_still_yields_a_full_report(self):
        rep = self.fake_collect(lambda: None)
        self.assertIsNone(rep["power"])
        for key in ("system", "disk", "memory", "cpu_bg", "bench_disk", "bench_sqlite", "bench_cpu"):
            self.assertIn(key, rep)

    def test_power_metrics_never_raises(self):
        real_path = list(sys.path)
        real_mod = sys.modules.pop("power", None)
        sys.modules["power"] = None  # makes `import power` raise ImportError
        try:
            self.assertIsNone(benchmark.power_metrics())
        finally:
            del sys.modules["power"]
            if real_mod is not None:
                sys.modules["power"] = real_mod
            sys.path[:] = real_path

    def test_power_metrics_on_a_mac_without_battery(self):
        res = benchmark.power_metrics()  # Linux CI / VM: commands missing -> no battery, all fields None
        if sys.platform == "darwin" and res and res.get("has_battery"):
            self.skipTest("this Mac has a battery")
        self.assertIsNotNone(res)
        self.assertFalse(res["has_battery"])
        self.assertIsNone(res["live_draw_w"])

    def test_purgeable(self):
        text = "   Purgeable Space:  12.3 GB (12300000000 Bytes) (exactly 1)"
        self.assertEqual(benchmark.parse_purgeable(text), 12.3)
        self.assertIsNone(benchmark.parse_purgeable(DISKUTIL_APFS))

    def test_tool_version_fallback(self):
        real = benchmark.HERE
        benchmark.HERE = "/nonexistent/scripts"
        try:
            self.assertEqual(benchmark.tool_version(), "2.0.0")
        finally:
            benchmark.HERE = real


class CommandLine(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)

    def test_compare_works_on_any_platform(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = os.path.join(tmp, "a.json"), os.path.join(tmp, "b.json")
            for path, free in ((a, 1.0), (b, 2.0)):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"disk": {"container_free_gb": free}}, f)
            res = self.cli("--compare", a, b)
        self.assertEqual(res.returncode, 0)
        self.assertIn("| APFS Free Space | 1.0 GB | 2.0 GB | +1.0 GB (+100.0%) | better |", res.stdout)

    def test_compare_explains_a_missing_or_broken_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = os.path.join(tmp, "broken.json")
            with open(broken, "w", encoding="utf-8") as f:
                f.write("{not json")
            for args in (("--compare", os.path.join(tmp, "missing.json"), broken), ("--compare", broken, broken)):
                res = self.cli(*args)
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("benchmark.py:", res.stderr)
                self.assertNotIn("Traceback", res.stderr)

    def test_out_keeps_the_previous_report_when_the_new_one_cannot_be_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "before.json")
            with open(out, "w", encoding="utf-8") as f:
                f.write('{"baseline": true}\n')
            real_replace, real_system, real_collect = os.replace, benchmark.platform.system, benchmark.collect

            def disk_full(src, dst):
                raise OSError(errno.ENOSPC, "No space left on device")

            benchmark.os.replace, benchmark.platform.system = disk_full, lambda: "Darwin"
            benchmark.collect = lambda size_mb, login_items=False: {"disk": {}, "memory": {}, "bench_disk": {}}
            argv, sys.argv = sys.argv, ["benchmark.py", "--out", out]
            try:
                with self.assertRaises(SystemExit) as ctx:
                    benchmark.main()
            finally:
                os.replace, benchmark.platform.system, benchmark.collect = real_replace, real_system, real_collect
                sys.argv = argv
            self.assertIn("cannot write", str(ctx.exception.code))
            with open(out, encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"baseline": true}\n')
            self.assertEqual(os.listdir(tmp), ["before.json"])

    def test_report_replaces_the_old_one_and_keeps_its_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "report.json")
            with open(out, "w", encoding="utf-8") as f:
                f.write("old")
            os.chmod(out, 0o600)
            decoy = os.path.join(tmp, f"report.json.{os.getpid()}.tmp")  # the name an earlier version wrote through
            with open(decoy, "w", encoding="utf-8") as f:
                f.write("not ours")
            benchmark.write_report(out, "new\n")
            with open(out, encoding="utf-8") as f:
                self.assertEqual(f.read(), "new\n")
            self.assertEqual(os.stat(out).st_mode & 0o777, 0o600)
            with open(decoy, encoding="utf-8") as f:
                self.assertEqual(f.read(), "not ours")
            self.assertEqual(sorted(os.listdir(tmp)), sorted(["report.json", os.path.basename(decoy)]))

    def test_a_write_protected_report_is_not_replaced(self):
        if os.geteuid() == 0:
            self.skipTest("root can write anywhere")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "locked.json")
            with open(out, "w", encoding="utf-8") as f:
                f.write("keep")
            os.chmod(out, 0o400)
            with self.assertRaises(PermissionError):
                benchmark.write_report(out, "new\n")
            with open(out, encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep")

    def test_report_written_through_a_symlink_keeps_the_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            real, link = os.path.join(tmp, "real.json"), os.path.join(tmp, "link.json")
            with open(real, "w", encoding="utf-8") as f:
                f.write("old")
            os.symlink(real, link)
            benchmark.write_report(link, "new\n")
            self.assertTrue(os.path.islink(link))
            with open(real, encoding="utf-8") as f:
                self.assertEqual(f.read(), "new\n")

    def test_size_must_be_positive(self):
        res = self.cli("--size-mb", "0")
        self.assertEqual(res.returncode, 2)
        self.assertIn("--size-mb must be 1 or more", res.stderr)


if __name__ == "__main__":
    unittest.main()
