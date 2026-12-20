import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check


def sample(free):
    return {"disk": {"container_total_gb": 250, "container_free_gb": free},
            "areas": {"codex_logs": 200}, "private": "/Users/secret",
            "power": {"sleep_battery_hours": 1}, "skipped": 1}


class TestCheck(unittest.TestCase):
    def test_share_only_storage(self):
        for old, expected in [(None, "25.00 GB free"), (10, "15.00 GB more free"),
                              (25, "No change"), (45, "20.00 GB less free")]:
            text, svg = check.card(sample(old) if old else None, sample(25))
            ET.fromstring(svg)
            self.assertIn(expected, text)
            for hidden in ["secret", "Codex", "codex_logs", "sleep_battery_hours"]:
                self.assertNotIn(hidden, svg)

    def test_refuse_invalid_data(self):
        for n in (None, float('nan'), True, -1, 299, "8"):
            with self.assertRaises(ValueError):
                check.card(None, sample(n))
        old = sample(10)
        old["disk"]["container_total_gb"] = 500
        with self.assertRaises(ValueError):
            check.card(old, sample(10))

    def test_details(self):
        old = sample(4)
        old["areas"]["<script>"] = 2048
        report = check.details(old, sample(3))
        self.assertIn("Codex logs", report)
        self.assertNotIn("<script>", report)
        self.assertIn("—", report)
        self.assertNotIn("secret", report)

    def test_live_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "my report"
            args = ["check", "--out", str(path)]
            with patch.object(sys, "platform", "darwin"), patch.object(check, "snapshot", return_value=sample(5)):
                with patch.object(sys, "argv", args):
                    check.main()
                after = Path(tmp) / "after"
                with patch.object(sys, "argv", ["check", "--out", str(after), "--since", str(path/"snapshot.json")]):
                    check.main()
                self.assertIn("No change", (after/"share.svg").read_text(encoding="utf-8"))

    def test_demo_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "case"
            cmd = ["bash", str(ROOT / "bin/mac-tune"), "check", "--demo", "--out", str(dest)]
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE)
            self.assertIn("117.29 GB more free", (dest/"share.svg").read_text(encoding="utf-8"))
            self.assertEqual((dest/"share.svg").read_bytes(), (ROOT/"assets/storage-card.svg").read_bytes())
            self.assertIn("example", json.loads((dest/"snapshot.json").read_text(encoding="utf-8")))
            self.assertIn("13.5 GB", (dest/"report.html").read_text(encoding="utf-8"))
            self.assertNotEqual(subprocess.run(cmd, stderr=subprocess.PIPE).returncode, 0)
