"""Read-only discovery and explicit selection on disposable local fixtures."""
import json
import os
import time
import unittest

from terminal_session import Terminal
from test_cli import BINARY
import test_storage


class Clean(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    project = test_storage.Storage.project
    inventory = test_storage.Storage.inventory

    def test_discovery_matches_targeted_preview(self):
        self.make("downloads/doc.txt").write_text("only copy")
        self.make("Desktop/tools/Setup.zip").write_bytes(b"invalid")
        self.make("Downloads/other.bin").write_text("unknown")
        (self.root / "Downloads/link.txt").symlink_to(self.root / "downloads/doc.txt")
        plain = self.cli("review")
        report = json.loads(self.cli("review", "--json"))
        self.assertTrue(report["read_only"] and report["complete"])
        self.assertEqual(len(report["entries"]), 3)
        self.assertEqual(sum(r["eligible"] for r in report["entries"]), 1, report)
        view = Terminal(self, self.env, BINARY, "review")
        view(until="v review")
        self.assertIn("› ○ Ready", view(b"\r", until="Space mark"))
        self.assertIn("doc.txt", view(b" ", until="1 selected"))
        view(b"v", until="Final review")
        view(b"jj\r", until="0 selected")
        view(b"q")
        for row in report["entries"]:
            self.assertTrue(row["checked"])
            self.assertNotIn("members", row)
            self.assertNotIn("confirmation", row)
            path = self.root / row["relative"]
            self.assertEqual(row["path"], str(path))
            self.assertIn(str(path), plain)
            self.assertEqual(row["logical_bytes"], path.stat().st_size)
            self.assertEqual(row["allocated_bytes"], path.stat().st_blocks * 512)
            plan = json.loads(self.cli("clean", row["relative"], "--kind", row["kind"], "--json"))
            self.assertEqual(plan["eligible"], row["eligible"])
            self.assertEqual(plan["reason"], row["reason"])
            self.assertIn(row["reason"], plain)
            if plan["eligible"]:
                self.cli("clean", row["relative"], "--kind", row["kind"], "--apply", "--json",
                         "--confirm", plan["confirmation"], "--dry-run", status=1)
                self.assertEqual(path.read_text(), "only copy")
        for args in [("--kind", "personal"), ("--keep", "doc.txt"), ("--apply",), ("--confirm", "DELETE")]:
            self.cli("clean", "--json", *args, status=1)
        self.assertFalse(self.state.exists())

    def test_empty_partial_and_project_scope(self):
        self.assertEqual(json.loads(self.cli("review", "--json"))["entries"], [])
        view = Terminal(self, self.env, BINARY, "review")
        self.assertIn("No cleanup candidates", view(until="v review"))
        view(b"q")
        self.project()
        self.make("Downloads/doc.txt").write_text("only copy")
        hidden = self.root / "inaccessible"
        hidden.mkdir()
        hidden.chmod(0)
        try:
            report = json.loads(self.cli("review", "--json", status=2))
            self.assertFalse(report["complete"])
            self.assertTrue(report["skipped"])
            self.assertIn("Partial", self.cli("review", status=2))
            project, = [row for row in report["entries"] if row["kind"] == "project"]
            self.assertFalse(project["eligible"])
            self.assertIn("Partial", project["reason"])
            menu = json.loads(self.cli("--json"))
            self.assertEqual(menu["sections"], ["Clean", "Uninstall", "Optimize", "Analyze", "Status"])
            view = Terminal(self, self.env, BINARY)
            view(until="➤ 1. Clean")
            view(b"M", until="› Storage")
            view(b"jj\r", until="v review")
            page = view(b"\r", until="Space mark")
            self.assertIn("Blocked", page)
            self.assertNotIn("doc.txt", page)
            self.assertIn("inaccessible", view(b"s", until="Skipped paths"))
            view(b"q", until="v review")
            view(b"q", until="Analyze")
            view(b"q")
        finally:
            hidden.chmod(0o700)

    def test_sparse_selection_keeps_allocated_size(self):
        file = self.make("Downloads/sparse.mp4")
        with file.open("wb") as stream:
            stream.write(b"x")
            stream.truncate(1 << 30)
        size = f"{file.stat().st_blocks // 2} KiB"
        view = Terminal(self, self.env, BINARY, "review", cols=80, rows=24)
        self.assertIn(size, view(until="v review"))
        self.assertIn(size, view(b"\r", until="Space mark"))
        page = view(b" ", until="1 selected")
        self.assertIn(size + " allocated", page)
        self.assertIn("1 GiB logical", page)
        page = view(b"v", until=("Final review", "Permanent deletion"))
        self.assertIn(size + " allocated", page)
        self.assertIn("1 GiB logical", page)
        prompt = view(b"j\r", until="to confirm")
        self.assertIn(size + " allocated", prompt)
        self.assertIn("1 GiB logical", prompt)
        view(b"\r", until="Cancelled")
        view(b"q", until="0 selected")
        view(b"q")
        self.assertEqual(file.stat().st_size, 1 << 30)
        self.assertFalse(self.state.exists())

    def test_narrow_lazy_marks_and_blocked_focus(self):
        self.root = self.home
        self.env["DRIFT_ROOT"] = str(self.root)
        for i in range(10):
            file = self.make(f"Library/Caches/org.videolan.vlc/{i}.cache")
            file.write_text("fixture")
            # Anything touched in the last five minutes counts as in use.
            os.utime(file, (time.time() - 86400,) * 2)
        self.make("Library/Caches/Other/refused.cache").write_text("unsafe")
        report = json.loads(self.cli("review", "--json"))
        self.assertEqual(sum(r["checked"] for r in report["entries"]), 6)
        self.assertFalse(any(r["eligible"] for r in report["entries"] if not r["checked"]))
        view = Terminal(self, self.env, BINARY, "review", cols=44, rows=16)
        view(until="v review")
        page = view(b"\r", until="Space mark")
        for i in range(4):
            self.assertIn(f"{i}.cache", page)
        self.assertNotIn("l root", page)
        self.assertNotIn("Tab group", page)
        view(b"G", until="refused.cache")
        page = view(b" ", until="Blocked")
        self.assertIn("0 selected", page)
        self.assertIn("supported", page)
        view(b"k", until="9.cache")
        page = view(b" ", until="1 selected")
        self.assertIn("9.cache", page)
        self.assertIn("Marked", page)
        self.assertIn("allocated", page)
        view(b"kp", until="Space marks")
        view(b"\r", until="v review")
        view(b" ", until="2 selected")
        view(b"v", until="Final review")
        view(b"\x1b", until="2 selected")
        view(b"v", until="Final review")
        view(b"jj\r", until="0 selected")
        view(b"q")
        self.assertEqual(len(list(self.root.rglob("*.cache"))), 11)
        self.assertFalse(self.state.exists())

    def test_worker_replay_keeps_one_charge(self):
        file = self.make("Downloads/a/test.txt")
        file.write_bytes(b"linked")
        for i in range(10):
            self.make(f"Downloads/z{i}/separate.bin").write_bytes(b"fixture")
            os.link(file, self.root / f"Downloads/z{i}/copy.txt")
        expected = None
        for workers in (1, 2, 4, 8):
            for backend in ("bulk", "stat"):
                self.env.update(DRIFT_WORKERS=str(workers), DRIFT_METADATA=backend)
                data = json.loads(self.cli("review", "--json"))
                if expected is None:
                    expected = data
                self.assertEqual(data, expected)
                self.assertEqual(len(data["entries"]), 11)
                self.assertFalse(any(r["eligible"] for r in data["entries"]))

    def test_duplicate_action_cannot_reuse_personal_mark(self):
        for name in ("a.txt", "b.txt"):
            self.make("Downloads/" + name).write_text("same file")
        view = Terminal(self, self.env, BINARY, "review", cols=80, rows=24)
        view(until="v review")
        view(b"\r", until="Space mark")
        view(b" ", until="1 selected")
        view(b"m", until="More cleanup tools")
        view(b"G\r", until="Choose a group")
        view(b"\r", until="Which copy")
        page = view(b"G\r", until="v review")
        self.assertIn("In use", page)
        self.assertNotIn("Marked", page)
        self.assertIn("1 selected", view(b" ", until="Already selected"))
        view(b"q", until="Marked")
        view(b"v", until="Final review")
        view(b"jj\r", until="0 selected")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_unchecked_same_length_replacement_requires_new_scan(self):
        for i in range(7):
            file = self.make(f"Downloads/{i}.txt")
            file.write_text("first")
        view = Terminal(self, self.env, BINARY, "review")
        view(until="Scan complete")
        view(b"\r", until="Space mark")
        view(b"G", until="Press p")
        file.rename(self.root / "previous")
        file.write_text("other")
        page = view(b" ", until="Changed since scan")
        self.assertIn("0 selected", page)
        self.assertIn("unknown", next(line for line in page.splitlines() if "6.txt" in line))
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_project_review_measures_live_nested_blocks(self):
        import subprocess

        for i in range(7):
            self.make(f"demo{i}/.gitignore").write_text(".pytest_cache/\n")
            tag = self.make(f"demo{i}/.pytest_cache/CACHEDIR.TAG")
            tag.write_text("tag")
            file = self.make(f"demo{i}/.pytest_cache/sub/item")
            file.write_bytes(os.urandom(1 << 20))
            subprocess.run(["/usr/bin/git", "init", "-q", self.root / f"demo{i}"], env=self.env, check=True)
        target = "demo6/.pytest_cache"
        view = Terminal(self, self.env, BINARY, cols=105, rows=30)
        view(until="Q Quit")
        view(b"m", until="› Storage")
        view(b"j\r", until="Scan complete")
        view(b"\r", until="Space mark")
        self.assertIn("Check", view(b"G", until="Press p"))
        original = tag.parent.stat()
        replacement = self.root / "replacement"
        with replacement.open("wb") as stream:
            stream.write(b"x")
            stream.truncate(1 << 20)
        os.replace(replacement, file)
        self.assertEqual(original.st_ctime_ns, tag.parent.stat().st_ctime_ns)
        blocks = (tag.stat().st_blocks + file.stat().st_blocks) * 512
        self.assertLess(blocks, file.stat().st_size)
        estimate = f"{blocks // 1024} KiB allocated"
        self.assertIn(estimate, view(b" ", until="1 selected"))
        self.assertIn(estimate, view(b"\r", until="Final review"))
        prompt = view(b"j\r", until="to confirm")
        self.assertIn(estimate, prompt)
        self.assertIn("1 MiB logical", prompt)
        self.assertNotIn("1 MiB allocated", prompt)
        view(b"\r", until="Cancelled")
        view(b"q", until="0 selected")
        view(b"q", until="Q Quit")
        view(b"q")
        preview = json.loads(self.cli("clean", target, "--json"))
        self.assertTrue(preview["eligible"], preview["reason"])
        self.assertEqual(preview["allocated_bytes"], blocks)
        self.assertIn(estimate, self.cli("clean", target))
        artifacts = json.loads(self.cli("purge", "--json"))
        row, = [r for r in artifacts if r["path"] == target]
        self.assertEqual(row["plan"]["allocated_bytes"], blocks)
        self.assertTrue(file.exists())
        self.assertFalse(self.state.exists())
