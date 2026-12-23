import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from terminal_session import Terminal
import test_storage
from test_cli import BINARY


class Review(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory
    project = test_storage.Storage.project
    preview = test_storage.Storage.preview
    confirm = test_storage.Storage.confirm

    def test_protection_is_live_alias_aware_and_blocks_both_directions(self):
        file = self.project()
        alias = self.home / "alias"
        alias.symlink_to(file.parent)
        self.assertEqual(self.confirm(during=lambda: self.cli("protect", alias)), 1)
        self.assertTrue(file.exists())
        self.assertFalse(self.preview()["eligible"])
        self.assertEqual(json.loads(self.cli("purge", "--json")), [])
        self.assertIn(str(file.parent), self.cli("protect", "--list"))
        self.assertEqual(self.inventory()["findings"][0]["rule"]["risk"], "Protected")
        self.cli("protect", "--remove", alias)
        self.assertTrue(self.preview()["eligible"])
        self.cli("protect", self.root / "app")
        self.assertFalse(self.preview()["eligible"])
        self.assertFalse(list(self.trash.iterdir()))

    def test_expected_growth_remains_measured(self):
        self.make("quiet/a.log", 1)
        self.make("other/b.log", 1)
        self.inventory()
        self.cli("mute", self.root / "quiet")
        self.make("quiet/a.log", 111)
        self.make("other/b.log", 113)
        report = self.inventory()
        self.assertEqual(report["logical_bytes"], 224 * 1024**2)
        self.assertEqual([f["path"] for f in json.loads(self.cli("alerts", "--json"))["findings"]], ["other/b.log"])
        self.cli("mute", "--remove", self.root / "quiet")
        self.assertEqual(len(json.loads(self.cli("alerts", "--json"))["findings"]), 2)

    def prepare_batch(self):
        for name in ("one", "two"):
            self.make(name + "/.pytest_cache/CACHEDIR.TAG").write_text("tag")
            self.make(name + "/.gitignore").write_text(".pytest_cache/\n")
            subprocess.run(["/usr/bin/git", "init", "-q", self.root / name], check=True, env=self.env)
        self.inventory()
        plans = json.loads(self.cli("purge", "--json"))
        self.assertEqual(len(plans), 2)
        self.assertTrue(all(x["plan"]["eligible"] for x in plans), plans)
        return Terminal(self, self.env, BINARY, "purge")

    def test_batch_review_partial_success(self):
        view = self.prepare_batch()
        self.assertIn("Project artifacts", view())
        self.assertNotIn("two/", view(b"/one", until="Enter done"))
        view(b"\x1b", until="two/")
        view(b" j ", until="2 selected")
        review = view(b"\r", until="to confirm")
        self.cli("protect", self.root / "two")
        phrase = re.search(r"Type (TRASH \d+)", review).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        self.assertFalse((self.root / "one/.pytest_cache").exists())
        self.assertTrue((self.root / "two/.pytest_cache").exists())

    def test_whole_batch_and_partial_restore(self):
        view = self.prepare_batch()
        view()
        view(b" j ", until="2 selected")
        review = view(b"\r", until="to confirm")
        for name in ("one", "two"):
            self.assertIn(str(self.root / name / ".pytest_cache"), review)
        phrase = re.search(r"Type (TRASH \d+)", review).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        plans = json.loads(self.cli("undo", "--json"))
        self.assertEqual(len(plans), 2)
        self.assertEqual(len({row["batch"] for row in plans}), 1)
        self.assertTrue(all(row["available"] for row in plans))
        view = Terminal(self, self.env, BINARY, "undo", "--apply")
        prompt = view(until="to confirm")
        conflict = Path(plans[0]["original"])
        conflict.mkdir()
        (conflict / "keep").write_text("preserve")
        phrase = re.search(r"Type (RESTORE \d+)", prompt).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        remaining, = json.loads(self.cli("undo", "--json"))
        self.assertEqual(remaining["original"], str(conflict))
        self.assertFalse(remaining["available"])
        self.assertEqual((conflict / "keep").read_text(), "preserve")
        self.assertTrue((Path(plans[1]["original"]) / "CACHEDIR.TAG").is_file())

    def test_undo_rechecks_identity_conflicts_and_protection(self):
        file = self.project()
        self.assertEqual(self.confirm(), 0)
        row, = json.loads(self.cli("clean", "history", "--json"))
        self.assertTrue(row["available"])
        original = Path(row["original"])
        original.mkdir()
        self.assertIn("occupied", self.cli("undo"))
        original.rmdir()
        self.cli("protect", original.parent)
        self.assertIn("Protected", self.cli("undo"))
        self.cli("protect", "--remove", original.parent)
        self.cli("undo", "--apply", status=1)
        view = Terminal(self, self.env, BINARY, "undo", "--apply")
        screen = view(until="to confirm")
        phrase = re.search(r"Type (RESTORE \d+)", screen).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        self.assertTrue(file.exists())
        self.assertFalse(Path(row["trash"]).exists())
        self.assertEqual(json.loads(self.cli("clean", "history", "--json"))[0]["state"], "restored")

    def test_undo_refuses_changed_or_missing_trash(self):
        self.project()
        self.assertEqual(self.confirm(), 0)
        trash = Path(json.loads(self.cli("undo", "--json"))[0]["trash"])
        (trash / "extra").touch()
        self.assertIn("changed", self.cli("undo"))
        trash.rename(self.trash / "different")
        self.assertIn("Missing", self.cli("undo"))

    def test_volume_status_matches_macos_and_coalesces_hourly(self):
        raw = json.loads(self.cli("status", "--json"))
        self.assertFalse(self.state.exists())
        self.assertIsNone(raw["days_until_full"])
        self.assertIsNone(raw["seven_day_change_bytes"])
        fields = subprocess.check_output(["df", "-k", self.root], text=True).splitlines()[-1].split()
        for n, name in enumerate(("capacity_bytes", "used_bytes", "available_bytes"), 1):
            self.assertAlmostEqual(raw["current"][name], int(fields[n]) * 1024, delta=64 * 1024**2)
        for i in range(2):
            self.make("growth", i + 1)
            saved = json.loads(self.cli("status", "--record", "--json"))
            self.assertEqual(saved["volume"], raw["volume"])
            self.assertEqual(saved["samples"], 1)
        view = Terminal(self, self.env, BINARY, "status")
        self.assertIn("Volume health", view())
        view(b"q")

    def test_application_evidence_and_review_only_boundaries(self):
        import plistlib
        import time
        self.make("Applications/Example.app/Contents/Info.plist").write_bytes(
            plistlib.dumps({"CFBundleIdentifier": "com.demo.Example"}, fmt=plistlib.FMT_BINARY))
        old = time.time() - 120 * 86400
        for path in ["Library/Caches/com.demo.Example", "Library/Application Support/org.gone.app",
                     "Library/Group Containers/group.demo.shared", "Library/Logs/uncertain",
                     "Library/Caches/com.apple.TextEdit", "Library/Caches/org.bad.name with spaces",
                     "Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 15.0.simruntime"]:
            file = self.make(path + "/data", 1)
            os.utime(file, (old, old))
            os.utime(file.parent, (old, old))
        self.make("Library/Logs/DiagnosticReports/failure.ips", 1)
        self.make("Library/Application Support/Code/Cache/blob", 1)
        installer = self.make("Downloads/old.dmg", 1)
        os.utime(installer, (old, old))
        report = self.inventory()
        reasons = {x["path"]: x["rule"]["evidence"] for x in report["findings"]}
        self.assertIn("Matching application", reasons["Library/Caches/com.demo.Example"])
        # TextEdit lives under /System/Applications, outside the disposable scan.
        self.assertIn("registered with macOS", reasons["Library/Caches/com.apple.TextEdit"])
        self.assertIn("uncertain", reasons["Library/Caches/org.bad.name with spaces"])
        self.assertIn("Possible orphan", reasons["Library/Application Support/org.gone.app"])
        self.assertIn("Shared", reasons["Library/Group Containers/group.demo.shared"])
        self.assertIn("uncertain", reasons["Library/Logs/uncertain"])
        self.assertIn("Library/Application Support/Code/Cache", reasons)
        self.assertIn("Diagnostic", reasons["Library/Logs/DiagnosticReports/failure.ips"])
        self.assertIn("Old installer", reasons["Downloads/old.dmg"])
        self.assertIn("runtime bundle", reasons["Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 15.0.simruntime"])
        self.assertEqual(json.loads(self.cli("purge", "--json")), [])
        for path in reasons:
            self.assertFalse(json.loads(self.cli("clean", path, "--json"))["eligible"])
