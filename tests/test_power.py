"""Unit tests for scripts/power.py. Standard library only; Python 3.8+; runs on macOS and Linux."""
import datetime
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "scripts", "power.py")
FIX = os.path.join(REPO, "tests", "fixtures", "power")
M4 = os.path.join(FIX, "m4-27.0.1")
NOBATT = os.path.join(FIX, "no-battery")
EDGE = os.path.join(FIX, "edge")

spec = importlib.util.spec_from_file_location("power", SCRIPT)
power = importlib.util.module_from_spec(spec)
spec.loader.exec_module(power)


def text(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def raw(*parts):
    with open(os.path.join(*parts), "rb") as f:
        return f.read()


def line(ts, kind, msg, off="+0000"):
    return f"{ts} {off} {kind:<20}\t{msg}\n"


class Batt(unittest.TestCase):
    def test_on_battery(self):
        b = power.parse_batt(text(M4, "pmset-batt.txt"))
        self.assertEqual(b, {"has_battery": True, "source": "Battery Power", "on_battery": True,
                             "charge_pct": 65, "state": "discharging", "time_remaining": "1:56"})

    def test_on_ac_charging(self):
        b = power.parse_batt("Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t80%; charging; "
                             "0:40 remaining present: true\n")
        self.assertFalse(b["on_battery"])
        self.assertEqual((b["charge_pct"], b["state"]), (80, "charging"))

    def test_no_battery(self):
        b = power.parse_batt(text(NOBATT, "pmset-batt.txt"))
        self.assertFalse(b["has_battery"])
        self.assertIsNone(b["charge_pct"])
        self.assertEqual(power.parse_batt("")["has_battery"], False)


class Ioreg(unittest.TestCase):
    def test_watts_from_voltage_and_amperage(self):
        io = power.parse_ioreg_plist(raw(M4, "ioreg-battery.plist"))
        self.assertTrue(io["has_battery"])
        self.assertEqual(io["amperage_ma"], -1161)
        self.assertEqual(io["live_draw_w"], round(11742 * 1161 / 1e6, 2))
        self.assertEqual(io["live_draw_source"], "voltage_x_amperage")
        self.assertEqual(io["health_pct"], 85.9)  # NominalChargeCapacity / DesignCapacity
        self.assertEqual(io["cycle_count"], 177)

    def test_unsigned_64_bit_amperage_is_negative(self):
        self.assertEqual(power._u64(18446744073709550616), -1000)
        self.assertEqual(power._u64(5), 5)
        io = power.parse_ioreg_plist(raw(EDGE, "ioreg-negative-amperage.plist"))
        self.assertEqual(io["amperage_ma"], -1000)
        self.assertEqual(io["live_draw_w"], 12.0)
        self.assertEqual(io["health_pct"], 90.0)  # AppleRawMaxCapacity preferred
        self.assertEqual(io["temperature_c"], 30.5)

    def test_telemetry_fallback_while_charging(self):
        io = power.parse_ioreg_plist(raw(EDGE, "ioreg-charging-telemetry.plist"))
        self.assertEqual(io["live_draw_w"], 7.5)
        self.assertEqual(io["live_draw_source"], "telemetry_system_load")
        self.assertTrue(io["external_connected"])

    def test_no_battery_and_garbage(self):
        for data in (b"", raw(NOBATT, "ioreg-battery.plist"), b"<plist><array/></plist>"):
            io = power.parse_ioreg_plist(data)
            self.assertFalse(io["has_battery"])
            self.assertIsNone(io["live_draw_w"])
        bad = power.parse_ioreg_plist(raw(EDGE, "ioreg-malformed.plist"))
        self.assertFalse(bad["has_battery"])
        self.assertIn("error", bad)


class Stats(unittest.TestCase):
    def test_counts_and_ratio(self):
        s = power.parse_stats(text(M4, "pmset-stats.txt"))
        self.assertEqual(s, {"sleep_count": 111, "darkwake_count": 102, "userwake_count": 17,
                             "darkwake_ratio": 6.0, "ratio_severity": "critical"})

    def test_thresholds(self):
        self.assertEqual(power.parse_stats("Dark Wake Count:4\nUser Wake Count:1")["ratio_severity"], "warn")
        self.assertEqual(power.parse_stats("Dark Wake Count:3\nUser Wake Count:1")["ratio_severity"], "ok")

    def test_zero_user_wakes_is_not_a_division_by_zero(self):
        s = power.parse_stats(text(EDGE, "pmset-stats-no-user-wakes.txt"))
        self.assertIsNone(s["darkwake_ratio"])
        self.assertEqual(s["ratio_severity"], "critical")

    def test_empty(self):
        self.assertIsNone(power.parse_stats("")["darkwake_count"])


class Log(unittest.TestCase):
    def test_darkwake_reasons_are_normalised_and_counted(self):
        log = power.parse_log(text(EDGE, "pmset-log-darkwake.txt"))
        self.assertEqual(log["darkwake_count_window"], 47)
        reasons = {r["reason"]: r["count"] for r in log["top_darkwake_reasons"]}
        self.assertEqual(log["top_darkwake_reasons"][0]["reason"], "SMC.OutboxNotEmpty wifibt")
        self.assertEqual(reasons["SMC.OutboxNotEmpty wifibt"], 36)  # both wifibt variants grouped
        self.assertIn("rtc/Maintenance", reasons)
        self.assertIn("rtc/SleepService", reasons)
        self.assertIn("EC.ARPT", reasons)
        self.assertEqual(log["darkwake_median_interval_s"], 600.0)

    def test_sleep_drain_includes_darkwakes_inside_the_sleep(self):
        log = power.parse_log(text(EDGE, "pmset-log-darkwake.txt"))
        self.assertEqual(log["sleep_battery_hours"], 8.0)
        self.assertEqual(log["sleep_drain_pct_per_hr"], round(15 / 8, 2))
        self.assertEqual(log["sleep_drain_status"], "high")
        self.assertEqual(log["process_mentions"]["corespeechd"], 1)

    def test_wake_requests_lines_are_not_wakes(self):
        log = power.parse_log(text(EDGE, "pmset-log-darkwake.txt"), hours=48)
        # Wake 07:00 (95%) -> Sleep 23:00 (80%): one awake span, not broken by "Wake Requests"
        self.assertEqual(log["awake_pairs"], 1)
        self.assertEqual(log["awake_drain_pct_per_hr"], round(15 / 16, 2))

    def test_window_filter(self):
        log = power.parse_log(text(EDGE, "pmset-log-darkwake.txt"), hours=1)
        self.assertLess(log["darkwake_count_window"], 10)
        now = datetime.datetime(2026, 12, 12, 23, 35, tzinfo=datetime.timezone.utc)
        self.assertEqual(power.parse_log(text(EDGE, "pmset-log-darkwake.txt"), hours=1, now=now)
                         ["darkwake_count_window"], 3)
        naive = datetime.datetime(2026, 12, 12, 23, 35)
        self.assertEqual(power.parse_log(text(EDGE, "pmset-log-darkwake.txt"), hours=1, now=naive)
                         ["darkwake_count_window"], 3)

    def test_ac_transitions_and_short_spans_are_discarded(self):
        log = power.parse_log(text(EDGE, "pmset-log-ac-transition.txt"))
        self.assertEqual(log["sleep_pairs"], 1)  # only 08:00 -> 10:00
        self.assertEqual(log["sleep_battery_hours"], 2.0)
        self.assertEqual(log["sleep_drain_pct_per_hr"], 1.0)
        self.assertEqual(log["awake_pairs"], 1)
        self.assertEqual(log["awake_drain_pct_per_hr"], 0.0)

    def test_dst_offsets(self):
        log = power.parse_log(text(EDGE, "pmset-log-dst.txt"))
        self.assertEqual(log["sleep_battery_hours"], 6.0)  # 23:30+0100 -> 04:30+0000 is 6 real hours
        self.assertEqual(log["sleep_drain_pct_per_hr"], 0.5)
        self.assertEqual(log["darkwake_median_interval_s"], 3600.0)

    def test_empty_log_is_insufficient_data(self):
        for data in (text(EDGE, "pmset-log-empty.txt"), "garbage\nmore garbage\n"):
            log = power.parse_log(data)
            self.assertIsNone(log["sleep_drain_pct_per_hr"])
            self.assertEqual(log["sleep_drain_status"], "insufficient data")
            self.assertEqual(log["top_darkwake_reasons"], [])

    def test_real_capture_counts_daemon_mentions(self):
        log = power.parse_log(text(M4, "pmset-log.txt"))
        self.assertGreater(log["process_mentions"]["nsurlsessiond"], 100)
        self.assertGreater(log["process_mentions"]["cloudd"], 0)

    def test_normalize_reason(self):
        self.assertEqual(power.normalize_reason("SMC.OutboxNotEmpty smc.70070000 wifibt/"),
                         "SMC.OutboxNotEmpty wifibt")
        self.assertEqual(power.normalize_reason("NUB.SPMI0.SW3 RTC/Maintenance"), "rtc/Maintenance")
        self.assertEqual(power.normalize_reason("EC.ARPT/"), "EC.ARPT")
        self.assertEqual(power.normalize_reason(""), "unknown")

    def test_drain_needs_battery_at_both_ends(self):
        log = power.parse_log(line("2026-01-01 00:00:00", "Sleep", "x Using Batt (Charge:50%)")
                              + line("2026-01-01 06:00:00", "Wake", "x Using AC (Charge:60%)"))
        self.assertIsNone(log["sleep_drain_pct_per_hr"])


class Custom(unittest.TestCase):
    def keys(self, parsed):
        return {r["key"]: r for r in parsed["risky"]}

    def test_battery_section_only(self):
        c = power.parse_custom(text(M4, "pmset-custom.txt"))
        self.assertEqual(c["settings"]["womp"], 0)        # AC has womp 1: must be ignored
        self.assertEqual(c["settings"]["displaysleep"], 60)
        self.assertEqual(set(self.keys(c)), {"powernap", "displaysleep", "tcpkeepalive", "lowpowermode"})
        self.assertEqual(self.keys(c)["displaysleep"]["suggested"], 5)
        self.assertEqual(self.keys(c)["tcpkeepalive"]["tier"], 2)
        self.assertEqual(self.keys(c)["lowpowermode"]["tier"], 0)

    def test_each_rule_fires_on_its_condition(self):
        c = power.parse_custom(text(EDGE, "pmset-custom-intel.txt"), arch="x86_64")
        k = self.keys(c)
        self.assertEqual(set(k), {"proximitywake", "womp", "sleep", "standby"})
        self.assertEqual((k["proximitywake"]["tier"], k["womp"]["tier"]), (1, 1))
        self.assertEqual((k["sleep"]["tier"], k["standby"]["tier"]), (2, 2))
        # standby=0 is only an Intel concern
        self.assertNotIn("standby", self.keys(power.parse_custom(text(EDGE, "pmset-custom-intel.txt"))))

    def test_displaysleep_threshold(self):
        base = "Battery Power:\n displaysleep         %d\n"
        self.assertNotIn("displaysleep", self.keys(power.parse_custom(base % 10)))
        self.assertIn("displaysleep", self.keys(power.parse_custom(base % 11)))

    def test_never_hibernatemode(self):
        for arch in ("arm64", "x86_64"):
            for f in (os.path.join(M4, "pmset-custom.txt"), os.path.join(EDGE, "pmset-custom-intel.txt")):
                c = power.parse_custom(text(f), arch=arch)
                self.assertNotIn("hibernatemode", self.keys(c))
                self.assertFalse(any("hibernatemode" in p["line"] for p in power.build_fix_plan(c["risky"])))

    def test_ac_only(self):
        c = power.parse_custom(text(EDGE, "pmset-custom-ac-only.txt"))
        self.assertEqual((c["settings"], c["risky"], c["has_battery_section"]), ({}, [], False))


class Assertions(unittest.TestCase):
    def test_holders_ages_and_flags(self):
        a = power.parse_assertions(text(M4, "pmset-assertions.txt"))
        self.assertEqual(a["system"]["PreventUserIdleSystemSleep"], 1)
        self.assertEqual(len(a["holders"]), 4)
        first = a["holders"][0]
        self.assertEqual((first["process"], first["age_s"], first["type"]),
                         ("powerd", 5 * 3600 + 31 * 60 + 59, "PreventUserIdleSystemSleep"))
        self.assertEqual(a["top_creators"][0], {"process": "powerd", "count": 2})
        self.assertEqual(a["flagged"], [])  # powerd while the display is on is normal

    def test_long_and_watched_holders_are_flagged(self):
        data = ("Listed by owning process:\n"
                '   pid 412(corespeechd): [0x1] 00:00:10 PreventUserIdleSystemSleep named: "Hey Siri"\n'
                '   pid 900(caffeinate): [0x2] 02:00:00 PreventSystemSleep named: "caffeinate"\n'
                '   pid 901(Music): [0x3] 00:10:00 PreventUserIdleSystemSleep named: "playing"\n')
        a = power.parse_assertions(data)
        self.assertEqual({h["process"] for h in a["flagged"]}, {"corespeechd", "caffeinate"})


class Ps(unittest.TestCase):
    def test_parse_rows_and_times(self):
        rows = power.parse_ps(text(M4, "ps.txt"))
        self.assertEqual(rows[0]["name"], "syncthing")
        self.assertEqual(rows[0]["cpu_pct"], 112.9)
        self.assertEqual(rows[0]["time_s"], 3369 * 60 + 50.19)
        self.assertTrue(any(r["name"].startswith("Brave Browser Helper (Aperitif Renderer)") for r in rows))
        self.assertEqual(power._cputime_s("1-02:00:00"), 86400 + 7200)
        self.assertIsNone(power._cputime_s(""))
        self.assertEqual(power.parse_ps(""), [])
        self.assertEqual(power.parse_ps("no header\n1 2 3"), [])


class Sync(unittest.TestCase):
    HOME = "/Users/demo"

    def test_syncthing_folder_in_icloud_overlaps(self):
        st = power.parse_syncthing_config(text(M4, "syncthing-config.xml"), self.HOME)
        self.assertIsNone(st["error"])
        self.assertEqual([f["path"] for f in st["folders"]],
                         ["/Users/demo/Library/Mobile Documents/com~apple~CloudDocs/notes",
                          "/Users/demo/Sync/projects"])
        res = power.detect_sync_overlap(power.parse_ps(text(M4, "ps.txt")), st["folders"], self.HOME,
                                        cloudkit_bytes=15_100_000_000, syncthing_db_bytes=924_000_000,
                                        icloud_desktop_documents=False)
        self.assertTrue(res["overlap"])
        self.assertEqual(len(res["overlaps"]), 1)
        o = res["overlaps"][0]
        self.assertEqual((o["folder"], o["cloud"]), ("notes", "iCloud Drive"))
        self.assertEqual(o["engines"], ["syncthing", "fileproviderd"])
        self.assertEqual([e["engine"] for e in res["engines"]][:2], ["syncthing", "fileproviderd"])
        self.assertEqual(res["cloudkit_cache_bytes"], 15_100_000_000)
        self.assertTrue(res["hints"])

    def test_outside_cloud_no_overlap(self):
        folders = [{"id": "a", "label": "a", "path": "/Users/demo/Sync/a"},
                   {"id": "b", "label": "b", "path": "/Users/demo/Library/Mobile DocumentsX/b"}]
        res = power.detect_sync_overlap([], folders, self.HOME, icloud_desktop_documents=False)
        self.assertFalse(res["overlap"])
        self.assertEqual(res["hints"], [])

    def test_cloudstorage_and_desktop_documents(self):
        folders = [{"id": "d", "label": "drive", "path": "/Users/demo/Library/CloudStorage/GoogleDrive-x/p"},
                   {"id": "e", "label": "docs", "path": "/Users/demo/Documents/work"}]
        res = power.detect_sync_overlap([], folders, self.HOME, icloud_desktop_documents=False)
        self.assertEqual([o["cloud"] for o in res["overlaps"]], ["CloudStorage/GoogleDrive-x"])
        res = power.detect_sync_overlap([], folders, self.HOME, icloud_desktop_documents=True)
        self.assertEqual([o["cloud"] for o in res["overlaps"]],
                         ["CloudStorage/GoogleDrive-x", "iCloud Desktop & Documents"])

    def test_desktop_documents_autodetect(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, "Library", "Mobile Documents", "com~apple~CloudDocs", "Desktop"))
            folders = [{"id": "x", "label": "x", "path": os.path.join(home, "Desktop", "x")}]
            self.assertTrue(power.detect_sync_overlap([], folders, home)["overlap"])

    def test_tilde_paths_and_missing_config(self):
        st = power.parse_syncthing_config('<configuration><folder id="a" path="~/x"/></configuration>', "/Users/q")
        self.assertEqual(st["folders"][0]["path"], "/Users/q/x")
        self.assertEqual(power.parse_syncthing_config(None, "/Users/q"), {"folders": [], "error": None})
        res = power.detect_sync_overlap(power.parse_ps(text(M4, "ps.txt")), [], self.HOME)
        self.assertFalse(res["overlap"])
        self.assertTrue(res["engines"])  # engines-only report

    def test_malformed_xml_is_a_warning(self):
        st = power.parse_syncthing_config(text(EDGE, "syncthing-config-malformed.xml"), self.HOME)
        self.assertEqual(st["folders"], [])
        self.assertIn("malformed", st["error"])

    def test_engine_detection(self):
        ps = ("  PID  %CPU      TIME COMM\n"
              "   10   5.0   1:00.00 /Applications/Dropbox.app/Contents/MacOS/Dropbox\n"
              "   11   1.0   0:10.00 /Applications/Google Drive.app/Contents/MacOS/Google Drive\n"
              "   12   2.0   0:10.00 /System/Library/PrivateFrameworks/CloudDocsDaemon.framework/bird\n"
              "   13   9.0   0:10.00 /usr/bin/boxer\n")
        names = {e["engine"] for e in power.detect_sync_overlap(power.parse_ps(ps), [], self.HOME)["engines"]}
        self.assertEqual(names, {"Dropbox", "Google Drive", "bird"})


class FixPlan(unittest.TestCase):
    def test_every_line_has_undo_and_uses_battery_profile(self):
        risky = power.parse_custom(text(M4, "pmset-custom.txt"))["risky"]
        plan = power.build_fix_plan(risky)
        self.assertEqual([p["key"] for p in plan], ["powernap", "displaysleep", "tcpkeepalive"])
        for p in plan:
            self.assertTrue(p["command"].startswith("sudo pmset -b "))
            self.assertTrue(p["undo"].startswith("sudo pmset -b "))
            self.assertIn("# undo: " + p["undo"], p["line"])
        self.assertIn("sudo pmset -b displaysleep 60", plan[1]["undo"])
        tcp = plan[2]
        self.assertFalse(tcp["auto_apply"])
        self.assertIn("Find My", tcp["note"])
        self.assertTrue(plan[0]["auto_apply"])

    def test_info_only_and_empty(self):
        self.assertEqual(power.build_fix_plan([]), [])
        self.assertEqual(power.build_fix_plan([{"key": "lowpowermode", "value": 0, "tier": 0,
                                                "suggested": None}]), [])


class Report(unittest.TestCase):
    def collect(self, d, **kw):
        return power.collect(power.Source(d), **kw)

    def test_full_report_from_fixtures(self):
        r = self.collect(M4)
        self.assertTrue(r["read_only"])
        self.assertTrue(r["has_battery"])
        self.assertEqual(r["battery"]["charge_pct"], 65)
        self.assertEqual(r["sleep"]["darkwake_ratio"], 6.0)
        self.assertTrue(r["sync"]["overlap"])
        json.dumps(r)  # serialisable
        out = power.render_text(r)
        self.assertTrue(out.startswith("mac-tune battery · read-only · nothing is changed"))
        self.assertIn("102 DarkWakes vs 17 user wakes (6.0×)  ✗ critical", out)
        self.assertIn("OVERLAP", out)
        fix = out[out.index("FIX"):].splitlines()[1:]
        self.assertTrue(fix)
        for ln in fix:
            self.assertIn("# undo:", ln)

    def test_no_battery_mac(self):
        r = self.collect(NOBATT)
        self.assertFalse(r["has_battery"])
        self.assertIsNone(r["battery"])
        self.assertEqual(r["risky_settings"], [])
        self.assertEqual(r["fix_plan"], [])
        self.assertIn("no battery found", power.render_text(r))
        s = power.summary(r)
        self.assertFalse(s["has_battery"])
        self.assertTrue(all(v is None for k, v in s.items() if k != "has_battery"))

    def test_summary_fields(self):
        s = power.summary(self.collect(M4))
        self.assertEqual((s["charge_pct"], s["darkwake_ratio"], s["cycle_count"]), (65, 6.0, 177))
        self.assertIn("tcpkeepalive=1", s["risky_settings"])
        self.assertIsNone(power.summary(None)["live_draw_w"])

    def test_zero_user_wakes_shows_infinity(self):
        with tempfile.TemporaryDirectory() as d:
            for name in os.listdir(M4):
                with open(os.path.join(M4, name), "rb") as src, open(os.path.join(d, name), "wb") as dst:
                    dst.write(src.read())
            with open(os.path.join(d, "pmset-stats.txt"), "w") as f:
                f.write(text(EDGE, "pmset-stats-no-user-wakes.txt"))
            self.assertIn("(∞)", power.render_text(self.collect(d)))


class CommandLine(unittest.TestCase):
    def cli(self, *args, env=None):
        e = {k: v for k, v in os.environ.items() if not k.startswith("MACTUNE_")}
        e.update(env or {})
        return subprocess.run([sys.executable, SCRIPT, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, env=e)

    def test_json_from_fixture_dir(self):
        res = self.cli("--fixture-dir", M4, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["tool"], "mac-tune battery")
        self.assertTrue(data["read_only"])
        self.assertEqual(data["battery"]["live_draw_w"], 13.63)

    def test_no_battery_exit_0(self):
        res = self.cli("--fixture-dir", NOBATT, "--json")
        self.assertEqual(res.returncode, 0)
        self.assertIsNone(json.loads(res.stdout)["battery"])

    def test_text_is_default(self):
        res = self.cli("--fixture-dir", M4)
        self.assertEqual(res.returncode, 0)
        self.assertIn("read-only", res.stdout.splitlines()[0])

    def test_unknown_flag_exits_2(self):
        self.assertEqual(self.cli("--bogus").returncode, 2)
        self.assertEqual(self.cli("--hours", "0", "--fixture-dir", M4).returncode, 2)

    def test_help(self):
        res = self.cli("--help")
        self.assertEqual(res.returncode, 0)
        self.assertIn("--apply-safe", res.stdout)

    def test_apply_safe_with_json_is_refused(self):
        res = self.cli("--apply-safe", "--json", env={"MACTUNE_TEST_ROOT": "/nonexistent"})
        self.assertEqual(res.returncode, 2)
        self.assertIn("--json", res.stderr)

    @unittest.skipIf(sys.platform == "darwin", "the non-macOS guard only applies off macOS")
    def test_non_macos_exits_3(self):
        self.assertEqual(self.cli().returncode, 3)

    def test_hooks_need_test_root(self):
        env = {"MACTUNE_PMSET": "/nonexistent/pmset", "MACTUNE_HOME": "/nonexistent"}
        old = {k: os.environ.pop(k, None) for k in ("MACTUNE_TEST_ROOT",) + tuple(env)}
        try:
            os.environ.update(env)
            self.assertEqual(power._cmd("pmset"), "pmset")
            os.environ["MACTUNE_TEST_ROOT"] = "/tmp"
            self.assertEqual(power._cmd("pmset"), "/nonexistent/pmset")
            self.assertEqual(power.home_dir(), "/nonexistent")
        finally:
            for k in ("MACTUNE_TEST_ROOT",) + tuple(env):
                os.environ.pop(k, None)
                if old.get(k) is not None:
                    os.environ[k] = old[k]

    def test_live_run_with_stubs(self):
        with tempfile.TemporaryDirectory() as tmp:
            stubs = {}
            for tool, body in (("pmset", 'case "$2" in batt) f=pmset-batt.txt;; stats) f=pmset-stats.txt;; '
                                         'log) f=pmset-log.txt;; custom) f=pmset-custom.txt;; '
                                         'assertions) f=pmset-assertions.txt;; esac; cat "$FIX/$f"'),
                               ("ioreg", 'cat "$FIX/ioreg-battery.plist"'), ("ps", 'cat "$FIX/ps.txt"')):
                p = os.path.join(tmp, tool)
                with open(p, "w") as f:
                    f.write("#!/bin/sh\n" + body + "\n")
                os.chmod(p, 0o755)
                stubs["MACTUNE_" + tool.upper()] = p
            home = os.path.join(tmp, "home")
            cfg = os.path.join(home, "Library", "Application Support", "Syncthing")
            os.makedirs(cfg)
            with open(os.path.join(cfg, "config.xml"), "w") as f:
                f.write(text(M4, "syncthing-config.xml").replace("/Users/demo", home))
            os.makedirs(os.path.join(cfg, "index-v0.14.0.db"))
            with open(os.path.join(cfg, "index-v0.14.0.db", "000001.ldb"), "wb") as f:
                f.write(b"x" * 2048)
            env = dict(stubs, MACTUNE_TEST_ROOT=tmp, MACTUNE_HOME=home, FIX=M4)
            res = self.cli("--json", "--sample", "2", env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            data = json.loads(res.stdout)
            self.assertEqual(data["battery"]["live_draw_samples"], 2)
            self.assertEqual(data["battery"]["live_draw_range_w"], [13.63, 13.63])
            self.assertTrue(data["sync"]["overlap"])
            self.assertEqual(data["sync"]["syncthing_index_bytes"], 2048)


if __name__ == "__main__":
    unittest.main()
