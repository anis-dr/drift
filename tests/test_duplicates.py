"""Duplicate review on disposable APFS trees. Never inspect a real home."""

import fcntl
import json
import os
import pty
import select
import struct
import subprocess
import termios
import time
import unittest

from terminal_session import Terminal
from test_cli import BINARY, MIB
import test_usage


class Duplicates(unittest.TestCase):
    setUp = test_usage.Usage.setUp
    cli = test_usage.Usage.cli

    def report(self, *args, status=0):
        return json.loads(self.cli("duplicates", "--json", *args, status=status))

    def test_staged_data_fork_comparison_and_stable_review(self):
        data = bytes(2 * MIB)
        for name in ("b", "a", "nested/c"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        # Same samples, different unsampled byte. A sample match is insufficient.
        (self.root / "near").write_bytes(data[:8192] + b"x" + data[8193:])
        (self.root / "different").write_bytes(b"y" + data[1:])
        (self.root / "unique").write_bytes(b"unique")
        for name in ("small", "also small"):
            (self.root / name).write_bytes(b"identical")
        (self.root / "empty").touch()
        (self.root / "also empty").touch()
        result = self.report()
        self.assertEqual(result, self.report("--root", "."))
        self.assertTrue(result["review_only"] and result["complete"])
        self.assertIsNone(result["recoverable_bytes"])
        self.assertEqual([result[k] for k in ("files", "sampled", "hashed", "compared")], [8, 7, 6, 3])
        big, small = result["groups"]
        self.assertEqual([big["logical_bytes"], small["logical_bytes"]], [len(data), 9])
        self.assertEqual(big["keeper"], str(self.root / "a"))
        self.assertEqual([c["review"] for c in big["copies"]], [False, True, True])
        self.assertEqual([c["path"] for c in big["copies"]],
                         [str(self.root / n) for n in ("a", "b", "nested/c")])
        self.cli("duplicates", "--apply", status=1)
        self.assertEqual(result, self.report())
        self.assertFalse(self.state.exists())

    def test_aliases_and_shared_streams_are_never_independent(self):
        a = self.root / "a"
        a.write_bytes(os.urandom(MIB))
        os.link(a, self.root / "alias")
        self.assertEqual(self.report()["groups"], [])
        b = self.root / "b"
        b.write_bytes(a.read_bytes())
        subprocess.run(["/bin/cp", "-c", b, self.root / "c"], check=True)
        result = self.report()
        self.assertEqual(result["hard_link_aliases"], 1)
        group, = result["groups"]
        self.assertIsNone(group["keeper"])
        self.assertEqual([c["links"] for c in group["copies"]], [2, 1, 1])
        self.assertTrue(all(c["clone_shared"] for c in group["copies"][1:]))
        self.assertFalse(any(c["review"] for c in group["copies"]))
        for name in ("d", "e"):
            (self.root / name).write_bytes(a.read_bytes())
        group, = self.report()["groups"]
        self.assertEqual(group["keeper"], str(self.root / "d"))
        self.assertEqual([c["review"] for c in group["copies"]], [False] * 4 + [True])

    def test_state_cloud_unreadable_symlinks_and_special_files(self):
        self.state = self.root / "state"
        self.env["DRIFT_STATE_DIR"] = str(self.state)
        for folder in ("state/sub", "Library/CloudStorage", "Library/Mobile Documents", "OneDrive - Test"):
            directory = self.root / folder
            directory.mkdir(parents=True)
            (directory / "other").write_text("payload")
        (self.root / "ok").write_text("payload")
        (self.root / "link").symlink_to(self.root / "ok")
        (self.root / "alias").symlink_to(self.root)
        os.mkfifo(self.root / "pipe")
        (self.root / ".pending.icloud").write_text("payload")
        (self.root / "pending.crdownload").write_text("payload")
        blocked = self.root / "blocked"
        blocked.write_text("payload")
        blocked.chmod(0)
        try:
            result = self.report(status=2)
        finally:
            blocked.chmod(0o600)
        self.assertFalse(result["complete"])
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["files"], 1)
        self.assertEqual(len(result["skipped"]), 6)
        self.assertIn("blocked", str(result["skipped"]))
        for folder in ("state/sub", "Library/CloudStorage"):
            self.assertEqual(self.report("--root", self.root / folder, status=2)["files"], 0)
        for path in ("alias/", "alias/Library", "ok"):
            self.cli("duplicates", "--root", str(self.root / path) + "/", status=1)

    def test_plain_json_and_terminal_names_and_navigation(self):
        for name in ("a", "b\x1b[31m\n"):
            (self.root / name).write_bytes(b"same")
        (self.root / "CloudStorage").mkdir()
        self.assertIn("b\x1b[31m\n", self.report(status=2)["groups"][0]["copies"][1]["path"])
        plain = self.cli("duplicates", status=2)
        self.assertIn("b?[31m?", plain)
        self.assertNotIn("\x1b", plain)
        self.assertIn("recoverable space unknown", plain)
        view = Terminal(self, self.env, BINARY, "duplicates")
        self.assertIn("1 skipped", view())
        detail = view(b"\r", until="Enter back")
        self.assertIn("Keep", detail)
        self.assertIn("Review", detail)
        self.assertIn("b?[31m?", view(b"j"))
        view(b"\x7f", until="Enter copies")
        self.assertIn("cloud or dataless", view(b"\t", until="Enter groups"))
        view.resize(40, 12)
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_long_paths_are_inspectable_in_a_small_terminal(self):
        nested = self.root / ("a" * 90) / ("b" * 90)
        nested.mkdir(parents=True)
        for name in ("one", "two"):
            (nested / name).write_text("same")
        view = Terminal(self, self.env, BINARY, "duplicates", cols=44, rows=14)
        view(until="Enter copies")
        view(b"\r", until="Enter back")
        self.assertIn("h/l path", view(b"l", until="h/l path · 2/"))
        view(b"h", until="h/l path · 1/")
        view(b"q")

    def test_large_sparse_pool_filters_before_full_reads(self):
        # A full pass would read 256 GiB. Distinct samples should prune it all.
        for i in range(128):
            with (self.root / str(i)).open("wb") as file:
                file.write(bytes([i]))
                file.truncate(2 ** 31)
        result = self.report()
        self.assertEqual([result[k] for k in ("sampled", "hashed", "compared")], [128, 0, 0])
        self.assertEqual(result["groups"], [])

    def test_cancel_during_large_comparison_restores_terminal(self):
        for name in ("a", "b"):
            with (self.root / name).open("wb") as file:
                file.truncate(2 ** 34)
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        mode = termios.tcgetattr(slave)
        with subprocess.Popen([BINARY, "duplicates"], env=self.env, stdin=slave, stdout=slave, stderr=slave) as proc:
            try:
                data = b""
                deadline = time.monotonic() + 6
                while b"q cancel" not in data:
                    self.assertTrue(select.select([master], [], [], max(0, deadline - time.monotonic()))[0], data)
                    data += os.read(master, 8192)
                os.write(master, b"q")
                self.assertEqual(proc.wait(timeout=5), 130)
                os.write(master, b"input\n")
                self.assertTrue(select.select([slave], [], [], 2)[0])
                self.assertEqual(os.read(slave, 64), b"input\n")
                self.assertEqual(termios.tcgetattr(slave), mode)
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.assertFalse(self.state.exists())
