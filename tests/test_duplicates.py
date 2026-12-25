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
from test_cli import BINARY
import test_usage


class Duplicates(unittest.TestCase):
    setUp = test_usage.Usage.setUp
    cli = test_usage.Usage.cli

    def report(self, *args, status=0):
        return json.loads(self.cli("duplicates", "--json", *args, status=status))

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
