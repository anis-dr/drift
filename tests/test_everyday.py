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
        self.assertEqual(report["allocated_bytes"], original.stat().st_blocks * 512)
        self.assertEqual([i["allocated_bytes"] for i in report["inventories"]], [report["allocated_bytes"]]*2)
        self.assertEqual([i["logical_bytes"] for i in report["inventories"]], [5, 5])
        self.cli("settings", "--remove", second)
        self.assertEqual(json.loads(self.cli("scan", "--json"))["root"], str(self.root))
        self.root.rename(self.home / "moved")
        self.root.mkdir()
        self.assertIn("Location changed", self.cli("scan", "--json", status=1))

        self.cli("settings", "--add", self.root)
        self.assertEqual(json.loads(self.cli("scan", "--json"))["root"], str(self.root))

    def test_remove_stale_rule_without_following_replacement(self):
        old = self.home / "old"
        old.mkdir()
        for path in (old, self.root):
            self.cli("protect", path)
        old.rmdir()
        old.symlink_to(self.root)
        self.cli("protect", "--remove", old)
        rules = json.loads(self.cli("settings", "--json"))["protected"]
        self.assertEqual([r["path"] for r in rules], [str(self.root)])

    def test_home_and_direct_clean_show_blocked_installer(self):
        self.env["DRIFT_ROOT"] = str(self.root)
        path = self.root / "gift.dmg"
        path.write_bytes(b"hello")
        data = json.loads(self.cli("review", "--json"))
        self.assertTrue(data["read_only"])
        row, = data["entries"]
        self.assertFalse(row["eligible"])
        self.assertIn(row["reason"], self.cli("review"))
        for args in [(), ("review",)]:
            view = Terminal(self, self.env, BINARY, *args)
            if not args:
                menu = view(until="Q Quit")
                self.assertIn("➤ 1. Clean", menu)
                self.assertNotIn("Installers", menu)
                view(b"m", until="› Storage")
            page = view(b"j\r" if not args else b"", until="v review")
            self.assertIn("BLOCKED", page)
            page = view(b"\r", until="gift.dmg")
            self.assertIn("gift.dmg", page)
            self.assertIn("Blocked", page)
            self.assertIn("verified Downloads", page)
            view(b" \r", until="Blocked · no action")
            view(b"\r", until="0 selected")
            if not args:
                view(b"q", until="Analyze")
            view(b"q")
        self.assertEqual(path.read_bytes(), b"hello")
        self.assertFalse(self.state.exists())

    def test_media_is_metadata_only(self):
        for name in ["x.heic", "x.cr3", "Exports/x.mov", "Recordings/x.m4a", "a.pages",
                     "x.photoslibrary/db", "MobileSync/Backup/x", ".snapshots/x",
                     "Library/CloudStorage/GoogleDrive-user/object"]:
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"abc")
        data = json.loads(self.cli("media", "--json"))
        self.assertTrue(data["review_only"])
        self.assertEqual({e["kind"] for e in data["entries"]}, {"photo", "raw", "video", "audio", "document",
                         "photo-library", "device-backup", "snapshot-backup", "cloud"})

    def test_home_scan_without_worktrees(self):
        (self.root / "note").write_text("Hello")
        report = json.loads(self.cli("scan", "--json"))
        self.assertEqual(report["root"], str(self.home))
        self.assertEqual(report["logical_bytes"], 5)
        self.assertEqual(json.loads(self.cli("scan", "--json"))["logical_bytes"], 5)

    def test_overview_recovers_missing_drive_and_edits_rules(self):
        self.cli("settings", "--add", self.root)
        drive = self.home / "Offline"
        drive.mkdir()
        self.cli("settings", "--add", drive)
        drive.rmdir()
        view = Terminal(self, self.env, BINARY)
        self.assertIn("1 unavailable", view(until="Q Quit"))
        view(b"m", until="› Storage")
        view(b"jjj\r", until="Partial")
        view(b"s", until="Offline")
        view(b"q", until="Analyze")
        view.resize(30, 8, "Enlarge")
        view.resize(100, 32, "More")
        view(b"m", until="› Storage")
        view(b"G", until="› Settings")
        view(b"\r", until="Add location")
        view(b"G", until="› /")
        view(b"\r", until="Remove this setting?")
        view(b"j\r", until="Add location")
        self.assertEqual(len(json.loads(self.cli("settings", "--json"))["locations"]), 1)
        view(b"j\r", until="Enter save")
        view(b"\x1b[200~" + os.fsencode(self.root) + b"\x1b[201~\r", until="Protected")
        self.assertEqual(json.loads(self.cli("settings", "--json"))["protected"][0]["path"], str(self.root))
        view(b"q", until="Analyze")
        view(b"q")

    def test_scan_from_home_and_return(self):
        self.cli("settings", "--add", self.root)
        (self.root / "sample.dmg").write_bytes(b"binary")
        view = Terminal(self, self.env, BINARY)
        view(until="Q Quit")
        view(b"m", until="› Storage")
        page = view(b"\r", until="Recoverable space unknown")
        self.assertIn("allocated", page)
        self.assertNotIn("ASSESSMENT", page)
        view(b"q", until="Analyze")
        self.assertFalse(self.state.exists())
        view(b"q")

    def test_installer_scope_and_caches(self):
        import zipfile
        self.env["DRIFT_ROOT"] = str(self.root)
        for path in ["Downloads/a.dmg", "Desktop/b.pkg", "Library/Caches/Homebrew/c.iso",
                     "Library/Mail Downloads/d.mpkg", "Telegram/e.xip", "Library/CloudStorage/Dropbox/f.dmg",
                     "Library/Caches/Chrome/cache", "Library/Caches/Slack/obj", "Library/Logs/sample.log",
                     "Library/Logs/DiagnosticReports/new.ips", "temporary.tmp"]:
            dest = self.root / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"abc")
        for name, member in [("installer.zip", "Example.app/Contents/Info.plist"), ("ordinary.zip", "note.txt")]:
            with zipfile.ZipFile(self.root / name, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(member, b"fixture")
        data = json.loads(self.cli("installers", "--json"))
        self.assertTrue(data["review_only"])
        self.assertEqual(len(data["entries"]), 7)
        self.assertEqual({e["source"] for e in data["entries"] if not e["path"].endswith("zip")},
                         {"Downloads", "Desktop", "Homebrew cache", "Mail", "Telegram", "Dropbox"})
        self.assertEqual(next(e for e in data["entries"] if e["source"] == "Dropbox")["locality"], "unknown")
        self.assertTrue({"browser-cache", "communication-cache", "log", "crash", "temporary"} <=
                        {e["kind"] for e in json.loads(self.cli("junk", "--json"))["entries"]})
        view = Terminal(self, self.env, BINARY, "installers")
        view(until="installer.zip")
        view(b"\r", until="Recoverable space unknown")
        view(b"\r", until="installer.zip")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_filters_and_treemap(self):
        self.env["DRIFT_ROOT"] = str(self.root)
        movie = self.root / "Exports" / "clip.mov"
        movie.parent.mkdir()
        with movie.open("wb") as f:
            f.truncate(125 * 1048576)
        (self.root / "tiny.txt").write_text("example")
        os.utime(movie, (1, 1))
        report = json.loads(self.cli("files", "--kind", "video", "--older", "90", "--min-mib", "100", "--json"))
        row, = report["entries"]
        self.assertEqual(row["path"], str(movie))
        self.assertEqual(row["modified_ns"], 1000000000)
        self.assertFalse(json.loads(self.cli("files", "--max-mib", "100", "--older", "90", "--json"))["entries"])
        self.cli("files", "--newer", "2", "--older", "3", status=1)
        view = Terminal(self, self.env, BINARY, "usage", "--logical")
        view()
        view(b"t", until="Treemap")
        view(b"\r", until="clip.mov")
        view.resize(48, 14, until="Treemap")
        view(b"t", until="SHARE")
        view(b"q")
