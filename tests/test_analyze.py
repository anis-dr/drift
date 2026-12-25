"""Analyze is a read-only view of one measured tree, including its shortcuts."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from terminal_session import Terminal
from test_cli import BINARY


class Analyze(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "sample"
        self.root.mkdir()
        self.state = self.base / "state"
        self.env = dict(os.environ, HOME=str(self.base), DRIFT_ROOT=str(self.root),
                        DRIFT_STATE_DIR=str(self.state), TERM="xterm", NO_COLOR="1")

    def file(self, name, size=4096):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(size))
        return path

    def only_scans(self):
        """Marks, pages and shortcuts save nothing. Finished scans are kept."""
        self.assertEqual([p.name for p in self.state.iterdir()], ["history"])
        for path in (self.state / "history").iterdir():
            self.assertRegex(path.name, r"^(history\.lock|scan-[\d-]+\.drift)$")

    def test_scoped_locations_and_old_downloads(self):
        self.env["HOME"] = str(self.root)
        for name in ("Library/Caches/cache", "Applications/demo", "System/Library/item",
                     "private/var/log/system.log", "Downloads/new", "Downloads/archive/nested"):
            self.file(name)
        old = self.file("Downloads/old")
        os.utime(old, (1, 1))
        os.link(old, self.root / "Downloads/alias")
        view = Terminal(self, self.env, BINARY, "analyze")
        view(until=("[Size]", "LOCATION", "Read only"))
        # The tree shows files beside folders at every level.
        self.assertIn("Downloads/", view(b"b", until=("Downloads/", "Tab views")))
        page = view(b"l", until=("Select a location", "System Logs", "q quit"))
        self.assertIn("Analyze · Locations", page)
        self.assertIn("100.0%", page)
        for i, name in enumerate(("Home", "User Library", "~/Applications", "System Library",
                                  "Old Downloads (90d+)", "System Logs"), 1):
            self.assertRegex(page, rf"(?m){i}\. .*{re.escape(name)} ")
        self.assertIn("Preview · User Library", view(b"\x1b[BP", until="Preview · User Library"))
        self.assertIn("› Caches/", view(b"\r\x1b[C", until="Caches/"))
        view(b"\x1b[D", until=("Select a location", "› 2.", "q quit"))
        filtered = view(b"5", until="› alias")
        self.assertIn("4 KiB logical", filtered)
        self.assertIn("old", filtered)
        self.assertNotIn("new", filtered)
        self.assertNotIn("archive/", filtered)
        self.assertIn("4 KiB logical", view(b"a j ", until="2 selected"))
        view(b"\x1b", until="Select a location")
        view(b"1", until=("Downloads/", "Tab views"))
        all_files = view(b"/Downloads\r\r", until="archive/")
        self.assertIn("new", all_files)
        self.assertIn("2 selected", all_files)
        view(b"q")
        self.only_scans()

    def test_drill_mark_preview_filter_and_refresh(self):
        self.file("Library/nested/data", 16384)
        self.file("Library/quick")
        view = Terminal(self, self.env, BINARY, "analyze", "--root", str(self.root))
        view(until=("[Size]", "LOCATION", "Read only"))
        self.assertIn("Current root", view(b"l", until=("Current root", "User Library")))
        view(b"2", until=("1. › nested/", "Space mark"))
        preview = view(b" P", until="Preview · Folder")
        self.assertIn("Library/nested", preview)
        self.assertIn("16 KiB logical", preview)
        view(b"\rO", until="› data")
        view(b"p", until="Preview · File")
        view(b"\r\x1b[D", until="›●nested/")
        files = view(b"F", until="Files only")
        self.assertNotIn("nested/", files)
        self.assertIn("› quick", files)
        view(b"f/quick\r ", until="2 selected")
        view(b"\x7f\x7f", until="Select a location")
        self.file("Applications/app")
        view(b"R", until=("Applications/", "Library/"))
        self.assertIn("User Library", view(b"l", until=("Select a location", "User Library")))
        view(b"2\r", until="› data")
        self.file("Library/nested/larger", 32768)
        refreshed = view(b"r", until="larger")
        self.assertIn("› data", refreshed)
        self.assertNotIn("selected", refreshed)
        self.assertIn("› nested/", view(b"\x7f", until="› nested/"))
        view(b"q")
        self.only_scans()

    def test_shortcuts_never_reopen_external_paths(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret").write_text("unrelated")
        self.file("Library/inside")
        view = Terminal(self, self.env, BINARY, "analyze")
        view(until=("[Size]", "LOCATION", "Read only"))
        self.assertIn("User Library", view(b"l", until="User Library"))
        (self.root / "Library").rename(self.base / "moved")
        for name in ("Applications", "Library", "Downloads", "System"):
            (self.root / name).symlink_to(outside)
        refused = view(b"2", until="Folder changed or unavailable")
        self.assertNotIn("secret", refused)
        view(b"q")
        self.file("ordinary")
        view = Terminal(self, self.env, BINARY, "analyze", cols=80, rows=18)
        view(until=("[Growth]", "Library/ · gone", "Read only"))
        view(b"\t", until=("Only smaller files · b browse", "Read only"))
        page = view(b"l", until="Select a location")
        self.assertIn("Current root", page)
        self.assertNotIn("Library", page)
        self.assertNotIn("Downloads", page)
        self.assertNotIn("Applications", page)
        self.assertNotIn("secret", view(b"\r", until="› ordinary"))
        view(b"q")
        run = subprocess.run([BINARY, "analyze", "--json"], cwd=self.root, env=self.env,
                             text=True, capture_output=True, check=True, timeout=10)
        report = json.loads(run.stdout)
        self.assertEqual(report["root"], str(self.root))
        self.assertEqual(report["files"], 1)
        self.assertEqual((report["locations"], report["other"]["files"]), ([], 1))
        self.only_scans()
