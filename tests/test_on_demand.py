"""Release-critical behavior. All targets are owned by disposable fixtures."""

import json
import os
from pathlib import Path
import subprocess
import unittest

from terminal_session import Terminal
from test_cli import BINARY
import test_storage


def fnv(text):
    value = 14695981039346656037
    for byte in text.encode():
        value = ((value ^ byte) * 1099511628211) % 2**64
    return str(value)


class OnDemand(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory
    project = test_storage.Storage.project

    def test_retired_surfaces_and_side_effects(self):
        verbs = "watch daemon monitor history alerts mute snapshot compare diff".split()
        for args in [[v] for v in verbs] + [
            ["monitor", "start"], ["daemon", "start"], ["status", "--record"],
            ["usage", "--cached"], ["usage", "--refresh"], ["usage", "--invalidate"],
            ["storage", "--since", "1"], ["scan", "--reset"], ["scan", "--processes"],
            ["scan", "--notify"], ["clean", "history", "--json"],
        ]:
            with self.subTest(args=args):
                self.cli(*args, status=1)
        self.assertFalse(self.state.exists())
        self.assertFalse((self.home / "Library").exists())
        self.assertFalse((self.home / ".config").exists())
        for text in (self.cli("--help"), self.cli("settings"), self.cli("usage", "--help"),
                     self.cli("--completions", "zsh"), self.cli("--json")):
            # snapshot-backup is a kind of file, which the completions list.
            self.assertNotRegex(text.lower(), r"\b(watch|monitor|daemon|history|alerts|mute|snapshot(?!-backup\b)|compare|diff|growth|cached)\b")
        view = Terminal(self, self.env, BINARY, rows=46)
        menu = view(until="Q Quit")
        self.assertIn("1. Clean", menu)
        self.assertNotRegex(menu, r"History|Monitor|Alerts|Activity")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_current_data_ignores_old_state(self):
        self.state.mkdir()
        guard = dict(path=str(self.root), device=self.root.stat().st_dev, inode=self.root.stat().st_ino)
        rules = self.home / ".config/drift/rules.json"
        rules.parent.mkdir(parents=True)
        before = json.dumps(dict(protected=[guard], locations=[guard]))
        rules.write_text(before)
        self.assertEqual(json.loads(self.cli("settings", "--json")), dict(protected=[guard], locations=[guard], excluded=[]))
        key = fnv(str(self.root))
        for name in (f"storage-{key}.json", f"usage-{key}.json", f"{key}.json", "activity.json"):
            (self.state / name).write_text("not valid")
        for verb in ("scan", "storage", "usage", "discover", "status", "settings"):
            file = self.make("folder/file")
            file.write_bytes(verb.encode())
            data = json.loads(self.cli(verb, "--json"))
            self.assertNotRegex(json.dumps(data), r'"(delta_bytes|previous|net_\w+|observations|last_scan|history|alerts|cached|samples|muted|cleanup|daily_growth_bytes)"')
            if verb not in ("status", "settings"):
                self.assertEqual(data["logical_bytes"], len(verb))
        self.assertEqual(rules.read_text(), before)
        # Settings have one format too. An entry that Drift does not know
        # could be a misspelled protection.
        rules.write_text(json.dumps(dict(protected=[guard], muted=[guard])))
        self.cli("settings", "--json", status=1)
        self.assertEqual(len(list(self.state.iterdir())), 4)
        self.assertTrue(all(p.read_text() == "not valid" for p in self.state.iterdir()))

    def apply(self, args, phrase, status=1):
        return json.loads(self.cli("clean", *args, "--apply", "--json", "--confirm", phrase, status=status))

    def test_exact_approval_no_state(self):
        item = self.make("Downloads/only copy.txt")
        item.write_bytes(b"one")
        entry, = json.loads(self.cli("downloads", "--all", "--json"))["entries"]
        self.assertEqual(Path(entry["path"]).name, item.name)
        args = (str(item.relative_to(self.root)), "--kind", "personal")
        review = json.loads(self.cli("clean", *args, "--json"))
        self.assertTrue(review["eligible"], review)
        self.assertIn(review["reason"], self.cli("clean", *args))
        phrase = review["confirmation"]
        self.assertTrue(phrase.startswith("DELETE "))
        self.assertFalse(self.state.exists())
        self.assertFalse(self.apply(args, phrase + " ")["accepted"])
        self.assertTrue(item.is_file())
        self.assertFalse(self.state.exists())
        result = self.apply(args, phrase, 0)
        self.assertEqual(result["done"], 1)
        self.assertEqual(result["outcomes"][0]["state"], "deleted")
        self.assertFalse(item.exists())
        self.assertEqual(json.loads(self.cli("receipts", "--json")), result["outcomes"])

    def test_project_preview_parity_and_legacy_state(self):
        file = self.project()
        self.assertFalse(self.state.exists())
        candidate, = json.loads(self.cli("purge", "--json"))
        path = candidate["path"]
        plan = json.loads(self.cli("clean", path, "--json"))
        self.assertTrue(plan["eligible"], plan)
        self.assertEqual({**plan, "confirmation": None}, candidate["plan"])
        self.assertIn(plan["reason"], self.cli("clean", path))
        view = Terminal(self, self.env, BINARY, "scan", "--logical", cols=145)
        screen = view(until="Recoverable space unknown")
        self.assertIn(path, screen)
        self.assertNotRegex(screen, "CHANGE|History|Alerts")
        self.assertIn(plan["reason"], view(b"p", until="Permanent deletion"))
        view(b"q")
        self.state.mkdir()
        old = self.state / f"storage-{fnv(str(self.root))}.json"
        old.write_bytes(b"broken")
        self.assertEqual(self.apply([path], plan["confirmation"], 0)["done"], 1)
        self.assertFalse(file.exists())
        self.assertEqual(old.read_bytes(), b"broken")

    def test_changed_target_keeper_action_and_protection(self):
        target = self.make("Downloads/file.txt")
        keeper = self.make("Downloads/other.txt")
        for p in (target, keeper):
            p.write_bytes(b"same")
        a, b = (str(p.relative_to(self.root)) for p in (target, keeper))
        args = [a, "--kind", "personal"]
        phrase = json.loads(self.cli("clean", *args, "--json"))["confirmation"]
        self.assertFalse(self.apply([b, "--kind", "personal"], phrase)["accepted"])
        duplicate = [a, "--kind", "duplicate", "--keep", b]
        self.assertFalse(self.apply(duplicate, phrase)["accepted"])
        keep_phrase = json.loads(self.cli("clean", *duplicate, "--json"))["confirmation"]
        self.assertTrue(keep_phrase)
        keeper.write_bytes(b"edit")
        self.assertFalse(self.apply(duplicate, keep_phrase)["accepted"])
        target.write_bytes(b"edit")
        self.assertFalse(self.apply(args, phrase)["accepted"])
        approval = json.loads(self.cli("clean", *args, "--json"))["confirmation"]
        self.cli("protect", target.parent)
        blocked = json.loads(self.cli("clean", *args, "--json"))
        self.assertFalse(blocked["eligible"])
        self.assertIsNone(blocked["confirmation"])
        self.assertIn(blocked["reason"], self.cli("clean", *args))
        self.assertFalse(self.apply(args, approval)["accepted"])
        self.assertEqual([p.read_bytes() for p in (target, keeper)], [b"edit", b"edit"])
        self.assertFalse(self.state.exists())

    def test_depth_and_hard_link_replay(self):
        leaf = self.make("/".join(["a"] * 97 + ["leaf"]))
        leaf.write_bytes(b"123456789")
        source = self.make("b/file")
        source.write_bytes(b"abc")
        (self.root / "c").mkdir()
        os.link(source, self.root / "c/alias")
        extra = self.home / "empty"
        extra.mkdir()
        self.cli("settings", "--add", self.root)
        self.cli("settings", "--add", extra)
        for backend in ("bulk", "stat"):
            for workers in (1, 2, 4, 8):
                self.env.update(DRIFT_METADATA=backend, DRIFT_WORKERS=str(workers))
                single = self.inventory(status=2)
                self.assertEqual(single["logical_bytes"], 3)
                self.assertEqual(single["skipped"], ["/".join(["a"] * 97) + " (depth limit)"])
                env = self.env.copy()
                del env["DRIFT_ROOT"]
                proc = subprocess.run([BINARY, "scan", "--json"], env=env, capture_output=True, timeout=12)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                report = json.loads(proc.stdout)
                self.assertFalse(report["complete"])
                self.assertEqual(report["logical_bytes"], 3)
                self.assertEqual(report["inventories"][0]["skipped"], single["skipped"])

    def test_environment_order(self):
        self.make(".venv/pyvenv.cfg")
        for branch, package in (("a", "z"), ("b", "a")):
            self.make(f".venv/{branch}/site-packages/{package}.dist-info/METADATA")
        expected = fnv('["a.dist-info","z.dist-info"]')
        for backend in ("bulk", "stat"):
            for workers in (1, 2, 4, 8):
                self.env.update(DRIFT_METADATA=backend, DRIFT_WORKERS=str(workers))
                row, = self.inventory()["findings"]
                self.assertEqual(row["fingerprint"], expected)
