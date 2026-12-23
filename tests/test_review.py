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

    def test_nested_protection_survives_rescans_and_invalidates_open_confirmation(self):
        file = self.project()
        rules = self.home / "detectors.json"
        rules.write_text(json.dumps([dict(owner="Private", kind="data", target="file", suffix="file", impact="Keep")]))
        self.assertEqual(self.confirm(during=lambda: self.inventory("--detectors", rules)), 1)
        self.assertTrue(file.exists())
        self.assertFalse(self.preview()["eligible"])
        self.assertEqual(self.inventory()["findings"][0]["rule"]["risk"], "Protected")
        view = Terminal(self, self.env, BINARY)
        view()
        view(b"\r", until="[Storage]")
        view(b"q", until="Explore")
        view(b"q")
        self.assertFalse(self.preview()["eligible"])
        rules.write_text("[]")
        self.inventory("--detectors", rules)
        self.assertTrue(self.preview()["eligible"])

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

    def test_select_retained_batch_behind_missing_latest(self):
        for name in ("one", "two"):
            self.make(name + "/.pytest_cache/CACHEDIR.TAG").write_text("tag")
            self.make(name + "/.gitignore").write_text(".pytest_cache/\n")
            subprocess.run(["/usr/bin/git", "init", "-q", self.root / name], check=True, env=self.env)
        self.inventory()
        for name in ("one", "two"):
            self.target = name + "/.pytest_cache"
            self.assertEqual(self.confirm(), 0)
        old, new = json.loads(self.cli("clean", "history", "--json"))
        batch = old["batch_id"]
        self.assertEqual(batch, str(old["batch"]))
        self.assertNotEqual(batch, new["batch_id"])
        Path(new["trash"]).rename(self.home / "missing")
        latest, = json.loads(self.cli("undo", "--json"))
        self.assertEqual(latest["batch_id"], new["batch_id"])
        self.assertFalse(latest["available"])
        self.cli("undo", "--batch", "0" + batch, "--json", status=1)
        args = ["undo", "--batch", batch]
        row, = json.loads(self.cli(*args, "--json"))
        self.assertTrue(row["available"])
        self.assertEqual(row["original"], old["original"])
        self.cli(*args, "--apply", status=1)
        view = Terminal(self, self.env, BINARY, *args, "--apply")
        self.assertIn("RESTORE " + batch, view(until="to confirm"))
        subprocess.run([*view.tmux, "send-keys", "RESTORE " + batch, "Enter"], check=True)
        view(b"q")
        self.assertTrue(Path(old["original"]).is_dir())
        self.assertFalse(Path(new["original"]).exists())
        self.assertEqual(json.loads(self.cli(*args, "--json")), [])
        self.assertIn("Missing from Trash", self.cli("undo"))

    def test_status_one_jump_is_not_sustained(self):
        now = json.loads(self.cli("status", "--record", "--json"))["current"]
        file, = self.state.glob("volume-*.json")
        jump = min(100 * 2**30, now["used_bytes"], now["capacity_bytes"] - now["available_bytes"])
        samples = []
        for age in range(7, 0, -1):
            adjustment = jump if age >= 4 else 0
            samples.append(dict(now, ns=now["ns"] - age * 86400 * 10**9,
                                used_bytes=now["used_bytes"] - adjustment,
                                available_bytes=now["available_bytes"] + adjustment))
        file.write_text(json.dumps(samples))
        status = json.loads(self.cli("status", "--json"))
        self.assertEqual(status["trend_intervals"], 7)
        self.assertEqual(status["daily_available_loss_bytes"], 0)
        self.assertIsNone(status["days_until_full"])
        self.assertIn("Trend confidence · low", self.cli("status"))

    def test_group_nested_projects_linked_worktrees_and_guarded_selection(self):
        repo = self.root / "app"
        repo.mkdir()
        git = ["/usr/bin/git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org"]
        for args in [["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "start"],
                     ["worktree", "add", "-q", "--detach", str(self.root / "linked")]]:
            subprocess.run([*git, *args], env=self.env, check=True)
        for name in ("app", "app/pkg", "linked", "app2"):
            self.make(name + "/package.json").write_text("{}")
            self.make(name + "/.gitignore").write_text(".pytest_cache/\n")
            self.make(name + "/.pytest_cache/CACHEDIR.TAG").write_text("tag")
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "app2"], check=True, env=self.env)
        self.make("app/pkg/dist/output", 1)
        self.inventory()
        self.make("app/pkg/dist/output", 3)
        self.inventory()
        rows = json.loads(self.cli("purge", "--json"))
        self.assertEqual(len(rows), 5, rows)
        linked, = [r for r in rows if r["checkout"] == "linked"]
        self.assertTrue(linked["linked_checkout"])
        self.assertEqual(linked["repository"], "app")
        total = linked["repository_total"]
        self.assertEqual((total["count"], total["eligible"], total["changed"]), (4, 3, 1))
        self.assertEqual(total["logical_bytes"], sum(r["plan"]["logical_bytes"] for r in rows
                                                   if r["repository"] == "app"))
        nested, = [r for r in rows if r["path"] == "app/pkg/dist"]
        self.assertEqual(nested["project"], "app/pkg")
        self.assertEqual(nested["checkout"], "app")
        self.assertEqual(nested["checkout_total"]["count"], 3)
        self.assertEqual(nested["project_total"]["count"], 2)
        self.assertEqual(nested["delta_bytes"], 2 * 2**20)
        view = Terminal(self, self.env, BINARY, "purge")
        view()
        view(b"\t", until="Projects")
        view(b"\t", until="Worktrees")
        view(b"\t", until="Repositories")
        self.assertFalse(any(r["quiet"] for r in rows))
        self.assertIn("0 selected", view(b" \r", until="app/pkg/dist"))
        view(b"j jj ", until="2 selected")
        view(b"\x7f", until="3/4 eligible")
        prompt = view(b"v", until="to confirm")
        self.assertIn("2 directories", prompt)
        self.assertNotIn("app2/", prompt)
        self.assertNotIn("app/pkg/dist", prompt)
        self.cli("protect", self.root / "linked")
        phrase = re.search(r"Type (TRASH \d+)", prompt).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        self.assertEqual(len(list(self.trash.iterdir())), 1)
        self.assertTrue((self.root / "linked/.pytest_cache").is_dir())
        self.assertTrue((repo / ".pytest_cache").is_dir())
        self.assertFalse((repo / "pkg/.pytest_cache").exists())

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

    def test_home_undo_requires_typed_confirmation(self):
        file = self.project()
        self.assertEqual(self.confirm(), 0)
        row, = json.loads(self.cli("undo", "--json"))
        view = Terminal(self, self.env, BINARY)
        view()
        view(b"Gkk\r", until="Select a batch")
        view(b"\r", until="Restore preview")
        view(b"\r", until="Restore available items?")
        view(b"j\r", until="Type RESTORE")
        self.assertFalse(file.exists())
        view(("RESTORE " + row["batch_id"] + "\r").encode(), until="Restored")
        self.assertTrue(file.exists())
        view(b"q", until="Explore")
        view(b"q")

    def test_media_inside_an_ignored_cache_blocks_the_whole_target(self):
        self.target = "web/.next/cache"
        self.make("web/package.json")
        self.make("web/.gitignore").write_text(".next/\n")
        self.make(self.target + "/output", 1)
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "web"], check=True, env=self.env)
        self.inventory()
        self.assertTrue(self.preview()["eligible"])
        added = self.root / self.target / "original.CR3"
        self.assertEqual(self.confirm(during=lambda: added.write_bytes(b"")), 1)
        self.inventory()
        self.assertFalse(self.preview()["eligible"])
        added.rename(added.with_name("report.pdf"))
        self.inventory()
        self.assertFalse(self.preview()["eligible"])
        self.assertFalse(list(self.trash.iterdir()))

    def test_follow_up_after_gap_recreation_and_restore(self):
        file = self.project()
        self.assertEqual(self.confirm(), 0)
        unreadable = self.root / "unreadable"
        unreadable.mkdir()
        unreadable.chmod(0)
        try:
            if os.getuid() != 0:
                row, = self.inventory(status=2)["cleanup"]
                self.assertEqual(row["observation"], "unobserved")
                self.assertIsNone(row["current_logical_bytes"])
        finally:
            unreadable.chmod(0o700)
        row, = self.inventory()["cleanup"]
        self.assertEqual(row["observation"], "absent")
        self.assertIsNone(row["current_logical_bytes"])
        self.assertGreater(row["moved_logical_bytes"], 0)
        file = self.project()
        effect, = json.loads(self.cli("history", "--cleanup", "--json"))
        self.assertEqual(effect["observation"], "recreated")
        self.assertIsNone(effect["recoverable_bytes"])
        self.assertIn("Recreated", self.cli("alerts", "--json"))
        self.assertEqual(self.confirm(), 0)
        view = Terminal(self, self.env, BINARY, "undo", "--apply")
        phrase = re.search(r"Type (RESTORE \d+)", view(until="to confirm")).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        self.assertTrue(file.exists())
        row, = self.inventory()["cleanup"]
        self.assertEqual(row["observation"], "restored")
        self.assertEqual(row["confirmed_moves"], 2)
        self.assertNotIn("Recreated", self.cli("alerts", "--json"))

    def test_restore_pending_after_interrupted_move_and_repeat(self):
        self.project()
        self.assertEqual(self.confirm(), 0)
        journal = self.state / "moves.json"
        row, = json.loads(journal.read_text())
        row["state"] = "pending"
        journal.write_text(json.dumps([row]))
        plan, = json.loads(self.cli("undo", "--json"))
        self.assertTrue(plan["available"])
        row["state"] = "restoring"
        journal.write_text(json.dumps([row]))
        self.assertTrue(json.loads(self.cli("undo", "--json"))[0]["available"])
        self.cli("undo", "--apply", status=1)
        view = Terminal(self, self.env, BINARY, "undo", "--apply")
        screen = view(until="to confirm")
        phrase = re.search(r"Type (RESTORE \d+)", screen).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        self.assertTrue(Path(row["original"]).is_dir())
        # Simulate interruption after the restore rename but before the journal update.
        journal.write_text(json.dumps([row]))
        self.assertIn("occupied", self.cli("undo"))
        self.cli("undo", "--apply", status=1)
        self.assertTrue(Path(row["original"]).is_dir())

    def test_replacing_trash_during_confirmation_blocks_move(self):
        file = self.project()

        def replace_trash():
            self.trash.rename(self.home / "previous-trash")
            self.trash.mkdir()

        self.assertEqual(self.confirm(during=replace_trash), 1)
        self.assertTrue(file.exists())
        self.assertFalse(list(self.trash.iterdir()))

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
