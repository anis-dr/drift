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
