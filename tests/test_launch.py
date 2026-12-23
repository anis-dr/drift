"""Drive the no-argument launcher in a disposable home, without granting consent."""
import json
import unittest

from terminal_session import Terminal
from test_cli import BINARY
import test_storage


class Launch(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make

    def test_bare_launch_shortcuts_and_foreground_status(self):
        view = Terminal(self, self.env, BINARY, cols=80, rows=20)
        page = view(until="Q Quit")
        self.assertIn("➤ 1. Clean", page)
        self.assertIn("M More", page)
        self.assertIn("V Version", page)
        for index, label in enumerate(["Clean", "Uninstall", "Optimize", "Analyze", "Status"], 1):
            self.assertIn(f"{index}. {label}", page)
        view(b"\x1b[B", until="➤ 2. Uninstall")
        view(b"\x1b[A", until="➤ 1. Clean")
        view(b"V", until="drift --version")
        view(b"\x1b", until="Q Quit")
        page = view(b"M", until=("Command reference", "q quit"))
        for command in ["clean", "uninstall", "optimize", "analyze", "status"]:
            self.assertIn("drift " + command, page)
        self.assertIn("drift installers", page)
        self.assertIn("drift purge", page)
        view(b"\x1b", until="Q Quit")
        page = view(b"5", until="R Refresh")
        self.assertIn("Volume capacity", page)
        self.assertIn("Memory", page)
        self.assertIn("Uptime", page)
        self.assertNotEqual(page, view(b"R", until="R Refresh"))
        narrow = view.resize(44, 16, until=("Uptime", "R Refresh"))
        self.assertNotIn("…", narrow)
        self.assertRegex(narrow, r"[0-9.]+ [KMGT]iB available")
        self.assertRegex(narrow, r"Load +[0-9]+[.][0-9]{2} ")
        view(b"\x1b", until="Q Quit")
        self.assertIn("drift --help", view(b"M", until=("Command reference", "q quit")))
        view(b"\x1b", until="Q Quit")
        view(b"q")
        data = json.loads(self.cli("status", "--json"))
        self.assertGreater(data["system"]["memory_bytes"], 0)
        self.assertGreater(data["system"]["logical_cpus"], 0)
        self.assertFalse(self.state.exists())

    def test_summary_drill_and_enter_review(self):
        file = self.make("Downloads/note.txt")
        file.write_text("personal")
        self.make("Downloads/archive.dmg").write_text("fixture")
        view = Terminal(self, self.env, BINARY, cols=44, rows=16)
        view(until="Q Quit")
        page = view(b"\r", until="v review")
        self.assertIn("Scan complete", page)
        self.assertIn("Installers", page)
        self.assertIn("Personal", page)
        self.assertIn("2 candidates", page)
        self.assertNotIn("note.txt", page)
        view(b" ", until="Enter opens")
        page = view(b"\r", until="note.txt")
        self.assertIn("0 selected", page)
        view(b" ", until="1 selected")
        page = view(b"\r", until="Final review")
        self.assertIn("Back", page)
        view(b"\x1b", until="Marked")
        view(b"\x1b", until="Scan complete")
        view(b"\x1b[A", until="1 blocked")
        view(b"\r", until="archive.dmg")
        view(b"p", until="Blocked · no action")
        view(b"\r", until="1 selected")
        view(b"q", until="Discard marks and leave")
        view(b"\r", until="1 selected")
        view(b"q", until="Discard marks and leave")
        view(b"j\r", until="Q Quit")
        self.assertIn("0 selected", view(b"1", until="v review"))
        view(b"q", until="Q Quit")
        view(b"q")
        self.assertEqual(file.read_text(), "personal")
        self.assertFalse(self.state.exists())

    def test_optimize_scope_and_no_changes(self):
        self.root = self.home
        self.env["DRIFT_ROOT"] = str(self.home)
        file = self.make("Library/Caches/org.videolan.vlc/player.cache")
        file.write_text("fixture")
        self.make("Downloads/private.txt").write_text("private")
        report = json.loads(self.cli("optimize", "--json"))
        self.assertTrue(report["read_only"] and report["complete"])
        group, = report["groups"]
        self.assertEqual(group["name"], "Caches & logs")
        self.assertEqual(group["allocated_bytes"], file.stat().st_blocks * 512)
        self.assertEqual(group["ready"], 1)
        self.assertIn("Caches & logs", self.cli("optimize"))
        self.assertNotIn("private.txt", str(report))
        view = Terminal(self, self.env, BINARY)
        view(until="Q Quit")
        page = view(b"3", until=("Diagnosis complete", "Enter open Clean"))
        self.assertNotIn("Personal", page)
        self.assertIn("Caches & logs", page)
        view(b"\r", until="player.cache")
        view(b" ", until="1 selected")
        view(b"\r", until="Final review")
        view(b"\x1b", until="Marked")
        view(b"q", until="Discard marks and leave")
        view(b"j\r", until="Q Quit")
        view(b"q")
        self.assertEqual(file.read_text(), "fixture")
        self.assertFalse(self.state.exists())
        for cmd in ("optimize", "analyze", "uninstall"):
            self.cli(cmd, "--apply", status=1)
            self.cli(cmd, "--root", self.home / "missing", status=1)
