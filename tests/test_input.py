"""Write real PTY input in one syscall or one key per update."""

import fcntl
import json
import os
import pty
import re
import select
import struct
import subprocess
import termios
import time
import unittest

from test_cli import BINARY
import test_storage


class Input(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory

    def start(self, *args):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 150, 0, 0))
        self.master = master
        self.proc = subprocess.Popen([BINARY, *args], stdin=slave, stdout=slave, stderr=slave, env=self.env)
        self.addCleanup(self.stop, self.proc)
        self.read("q quit")

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.kill()
            proc.wait()

    def read(self, expected):
        data = b""
        end = time.monotonic() + 8
        while expected.encode() not in data:
            self.assertTrue(select.select([self.master], [], [], max(0, end - time.monotonic()))[0], data[-700:])
            data += os.read(self.master, 65536)
        return re.sub(rb"\x1b\[[0-9;?]*[a-zA-Z~]", b"", data).decode(errors="replace")

    def send(self, keys, spaced=False):
        if spaced:
            for key in keys:
                os.write(self.master, bytes([key]))
                time.sleep(0.045)
        else:
            self.assertEqual(os.write(self.master, keys), len(keys))

    def test_usage_filter_bursts_navigation_and_interrupt(self):
        self.make("big", 8)
        self.make("query/wanted", 1)
        self.make("query/bigger", 4)
        for spaced in (False, True):
            self.start("usage", "--logical")
            self.send(b"/querx\x7fy\r ", spaced)
            self.read("1 selected · 5 MiB logical")
            self.send(b"g")
            self.read("Growth history · query")
            self.send(b"\r\r/wanted\r g")
            self.read("Growth history · query/wanted")
            self.send(b"\r")
            self.read("1 selected · 1 MiB logical")
            self.send(b"q")
            self.assertEqual(self.proc.wait(timeout=3), 0)
        self.start("usage", "--logical")
        self.send(b"r/query\r g")
        self.read("Growth history · query")
        self.send(b"\r")
        self.read("q quit")
        self.send(b"\x7f/none\r g")
        self.read("No measurable entries")
        self.send(b"\x7f/query\raa g")
        self.read("Growth history · query")
        self.send(b"\r/qq")
        self.read("Enter done")
        self.send(b"\x03")
        self.proc.wait(timeout=3)

    def test_unicode_query_and_arrows_in_usage_and_purge(self):
        for name in ("aaa", "café"):
            self.make(name + "/.pytest_cache/CACHEDIR.TAG").write_text("tag")
            self.make(name + "/.gitignore").write_text(".pytest_cache/\n")
            subprocess.run(["/usr/bin/git", "init", "-q", self.root / name], check=True, env=self.env)
        self.inventory()
        for query in ("CAFÉ", "cafe\u0301"):
            search = ("/" + query + "a\u0300\x7f\x1b[B\x1b[A\r").encode()
            self.start("usage", "--logical")
            self.send(search + b" g")
            self.read("Growth history · café")
            self.send(b"\rq")
            self.assertEqual(self.proc.wait(timeout=3), 0)
            self.start("purge")
            self.send(search + b" \r")
            review = self.read("to confirm")
            self.assertIn(str(self.root / "café/.pytest_cache"), review)
            self.assertNotIn(str(self.root / "aaa/.pytest_cache"), review)
            self.send(b"\r")
            self.assertEqual(self.proc.wait(timeout=3), 1)
        self.assertFalse(list(self.trash.iterdir()))

    def test_purge_filter_bursts_eligibility_and_interrupt(self):
        for name in ("first", "query"):
            self.make(name + "/.pytest_cache/CACHEDIR.TAG").write_text("tag")
            self.make(name + "/.gitignore").write_text(".pytest_cache/\n")
            subprocess.run(["/usr/bin/git", "init", "-q", self.root / name], check=True, env=self.env)
        self.make("aaa/package.json").write_text("{}")
        self.make("aaa/dist/output", 1)
        self.inventory()
        for spaced in (False, True):
            self.start("purge")
            self.send(b"e/querx\x7fy\r \r", spaced)
            review = self.read("to confirm")
            self.assertIn(str(self.root / "query/.pytest_cache"), review)
            self.assertNotIn(str(self.root / "first/.pytest_cache"), review)
            self.send(b"\r")
            self.assertEqual(self.proc.wait(timeout=3), 1)
        self.start("purge")
        self.send(b"/none\r ")
        self.read("No matching artifacts")
        self.send(b"/q")
        self.read("Enter done")
        self.send(b"\x03")
        self.proc.wait(timeout=3)
        self.assertEqual(json.loads(self.cli("clean", "history", "--json")), [])
        self.assertFalse(list(self.trash.iterdir()))
        for name in ("first", "query"):
            self.assertTrue((self.root / name / ".pytest_cache/CACHEDIR.TAG").is_file())
