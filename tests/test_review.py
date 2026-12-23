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

    def test_batch_review_partial_success(self):
        for name in ("one", "two"):
            self.make(name + "/.pytest_cache/CACHEDIR.TAG").write_text("tag")
            self.make(name + "/.gitignore").write_text(".pytest_cache/\n")
            subprocess.run(["/usr/bin/git", "init", "-q", self.root / name], check=True, env=self.env)
        self.inventory()
        plans = json.loads(self.cli("purge", "--json"))
        self.assertEqual(len(plans), 2)
        self.assertTrue(all(x["plan"]["eligible"] for x in plans), plans)
        view = Terminal(self, self.env, BINARY, "purge")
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
