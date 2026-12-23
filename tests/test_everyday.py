"""General scans and reviews use only an isolated home and state."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from terminal_session import Terminal
from test_cli import BINARY


class Everyday(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "Personal"
        self.root.mkdir()
        self.state = self.home / "state"
        self.env = dict(os.environ, HOME=str(self.home), DRIFT_STATE_DIR=str(self.state),
                        TERM="xterm-256color", NO_COLOR="1")
        self.env.pop("DRIFT_ROOT", None)

    def cli(self, *args, status=0):
        proc = subprocess.run([BINARY, *args], cwd=self.home, env=self.env, capture_output=True,
                              text=True, timeout=15)
        self.assertEqual(proc.returncode, status, proc)
        return proc.stdout if status != 1 else proc.stderr

    def test_locations_normalize_and_share_accounting(self):
        child = self.root / "Nested"
        child.mkdir()
        second = self.home / "Personal2"
        second.mkdir()
        alias = self.home / "alias"
        alias.symlink_to(child)
        original = child / "item"
        original.write_bytes(b"hello")
        os.link(original, second / "again")
        for path in [alias, self.root, child, second]:
            self.cli("settings", "--add", path)
        data = json.loads(self.cli("settings", "--json"))
        self.assertEqual([r["path"] for r in data["locations"]], [str(self.root), str(second)])
        report = json.loads(self.cli("scan", "--json"))
        self.assertTrue(report["complete"])
        self.assertEqual(report["logical_bytes"], 5)
        self.assertEqual([i["logical_bytes"] for i in report["inventories"]], [5, 5])
        self.cli("settings", "--remove", second)
        self.assertEqual(json.loads(self.cli("scan", "--json"))["root"], str(self.root))
        self.root.rename(self.home / "moved")
        self.root.mkdir()
        self.assertIn("Location changed", self.cli("scan", "--json", status=1))

    def test_home_scan_without_worktrees(self):
        (self.root / "note").write_text("Hello")
        report = json.loads(self.cli("scan", "--json"))
        self.assertEqual(report["root"], str(self.home))
        self.assertEqual(report["logical_bytes"], 5)
        self.assertEqual(json.loads(self.cli("scan", "--json"))["net_logical_bytes"], 0)

    def test_overview_recovers_missing_drive_and_edits_rules(self):
        self.cli("settings", "--add", self.root)
        drive = self.home / "Offline"
        drive.mkdir()
        self.cli("settings", "--add", drive)
        drive.rmdir()
        view = Terminal(self, self.env, BINARY)
        self.assertIn("1 unavailable", view())
        view.resize(30, 8, "Enlarge")
        view.resize(100, 32)
        view(b"G", until="› Settings")
        view(b"\r", until="Add location")
        view(b"G", until="› /")
        view(b"\r", until="Remove this setting?")
        view(b"j\r", until="Add location")
        self.assertEqual(len(json.loads(self.cli("settings", "--json"))["locations"]), 1)
        view(b"j\r", until="Enter save")
        view(os.fsencode(self.root) + b"\r", until="Protected")
        self.assertEqual(json.loads(self.cli("settings", "--json"))["protected"][0]["path"], str(self.root))
        view(b"q", until="Explore")
        view(b"q")

    def test_scan_from_home_and_return(self):
        self.cli("settings", "--add", self.root)
        (self.root / "sample.dmg").write_bytes(b"binary")
        view = Terminal(self, self.env, BINARY)
        view()
        view(b"\r", until="[Storage]")
        view(b"q", until="Explore")
        self.assertTrue(list(self.state.glob("storage-*.json")))
        view(b"q")
