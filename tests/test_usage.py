"""Live size accounting, browser navigation and cancellation on disposable files."""

import fcntl
import json
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import tempfile
import termios
import time
import unittest

from terminal_session import Terminal
from test_cli import BINARY, MIB


class Usage(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.root = self.home / "sample"
        self.root.mkdir()
        self.state = self.home / "state"
        self.env = dict(os.environ, HOME=str(self.home), DRIFT_ROOT=str(self.root),
                        DRIFT_STATE_DIR=str(self.state), TERM="xterm", NO_COLOR="1")

    def run_usage(self, *args, status=0):
        return self.cli("usage", *args, status=status)

    def cli(self, *args, status=0):
        result = subprocess.run([BINARY, *args], cwd=self.root, env=self.env,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result)
        return result.stdout if result.stdout else result.stderr

    def populate(self):
        nested = self.root / "data/nested"
        nested.mkdir(parents=True)
        dense = nested / "plain"
        dense.write_bytes(os.urandom(256 * 1024))
        tiny = self.root / "a"
        tiny.write_bytes(b"hello")
        sparse = self.root / "sparse"
        with sparse.open("wb") as file:
            file.truncate(32 * MIB)
        (self.root / "empty").mkdir()
        (nested / "loop").symlink_to(self.root)
        os.link(dense, self.root / "second")
        return dense, tiny, sparse

    def test_all_sizes_and_link_accounting_without_a_baseline(self):
        files = self.populate()
        report = json.loads(self.run_usage("--json"))
        self.assertEqual(report["root"], str(self.root))
        self.assertTrue(report["complete"])
        self.assertIsNone(report["recoverable_bytes"])
        self.assertEqual(report["metric"], "allocated")
        self.assertEqual(report["logical_bytes"], sum(f.stat().st_size for f in files))
        self.assertEqual(report["allocated_bytes"], sum(f.stat().st_blocks * 512 for f in files))
        self.assertEqual(report["entries"][0]["name"], "data")
        rows = {e["name"]: e for e in report["entries"]}
        self.assertEqual(set(rows), {"a", "data", "empty", "second", "sparse"})
        self.assertEqual(rows["data"]["logical_bytes"], 256 * 1024)
        self.assertEqual(rows["a"]["logical_bytes"], 5)
        self.assertEqual(rows["second"]["logical_bytes"], 0)
        self.assertEqual(rows["second"]["allocated_bytes"], 0)
        self.assertTrue(rows["empty"]["directory"])
        self.assertAlmostEqual(sum(i["share_percent"] for i in rows.values()), 100, delta=0.2)
        logical = json.loads(self.run_usage("--logical", "--json"))
        self.assertEqual(logical["entries"][0]["name"], "sparse")
        self.assertGreater(logical["entries"][0]["share_percent"], 99)
        text = self.run_usage("--logical")
        self.assertIn("32 MiB", text)
        self.assertIn("recoverable space unknown", text)
        self.assertIn("data/", text)
        self.assertNotIn("loop", text)
        self.assertFalse(self.state.exists())

    def test_paths_empty_directory_and_no_cleanup_flags(self):
        self.populate()
        empty = self.root / "empty"
        report = json.loads(self.run_usage(empty, "--json"))
        self.assertEqual(report["entries"], [])
        self.assertEqual(report["allocated_bytes"], 0)
        alternate = json.loads(self.run_usage("--root", empty, "--json"))
        for scan in (alternate, report):
            self.assertTrue(scan.pop("measured"))
        self.assertEqual(report, alternate)
        self.run_usage(empty, "--root", self.root, status=1)
        self.run_usage("sparse", status=1)
        self.run_usage("data/nested/loop/", status=1)
        self.run_usage("--apply", status=1)
        self.run_usage("--since", "1", status=1)
        self.assertFalse(self.state.exists())

    def test_default_home_in_terminal_and_pipe_without_history(self):
        del self.env["DRIFT_ROOT"]
        self.populate()
        plain = self.cli()
        self.assertIn("Explore", plain)
        self.assertIn("No scan yet", plain)
        self.assertNotIn("\x1b", plain)
        self.assertEqual(json.loads(self.run_usage("--json"))["root"], str(self.home))
        view = Terminal(self, self.env, BINARY)
        self.assertIn("Explore", view())
        self.assertIn("› sample/", view(b"j\r", until="› sample/"))
        self.assertIn("› data/", view(b"\r"))
        view(b"q", until="Explore")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_relative_paths_and_overrides_from_a_different_directory(self):
        (self.root / "Downloads").mkdir()
        (self.home / "Downloads").mkdir()
        self.env["DRIFT_ROOT"] = str(self.home / "Downloads")
        self.assertEqual(json.loads(self.cli("--json"))["locations"], [str(self.home / "Downloads")])
        self.assertEqual(json.loads(self.cli("--root", ".", "--json"))["locations"], [str(self.root)])
        self.assertEqual(self.run_usage("--root", "Downloads"), self.run_usage(self.root / "Downloads"))
        for override in (True, False):
            if not override:
                del self.env["DRIFT_ROOT"]
            for path in (".", "Downloads"):
                report = json.loads(self.run_usage(path, "--json"))
                self.assertEqual(report["root"], str(self.root / path))
        self.assertFalse(self.state.exists())

    @unittest.skipIf(os.getuid() == 0, "root bypasses permissions")
    def test_partial_size_and_skipped_paths(self):
        self.populate()
        folder = self.root / "data/nested"
        folder.chmod(0)
        try:
            partial = json.loads(self.run_usage("--json", status=2))
            self.assertFalse(partial["complete"])
            self.assertIn("data/nested", partial["skipped"][0])
            data = next(e for e in partial["entries"] if e["name"] == "data")
            self.assertFalse(data["complete"])
            view = Terminal(self, self.env, BINARY, "usage")
            self.assertIn("Partial", view())
            self.assertIn("data/nested", view(b"s"))
            view(b"q")
        finally:
            folder.chmod(0o700)

    def test_drill_down_and_switch_metric_without_rescanning(self):
        self.populate()
        view = Terminal(self, self.env, BINARY, "usage", cols=90)
        self.assertIn("› data/", view())
        logical = view(b"a")
        self.assertLess(logical.index("sparse"), logical.index("› data/"))
        self.assertIn("› nested/", view(b"\r"))
        self.assertIn("› plain", view(b"\r"))
        self.assertIn("ALLOCATED", view(b"a"))
        self.assertIn("› nested/", view(b"\x7f"))
        parent = view(b"\x7f")
        self.assertIn("› data/", parent)
        self.assertIn("LOGICAL   ALLOCATED", parent)
        self.assertIn("data/", view.resize(40, 15, "data/"))
        view(b"q", until="Explore")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_cancel_in_progress_restores_terminal(self):
        for n in range(3000):
            (self.root / str(n)).touch()
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        mode = termios.tcgetattr(slave)
        with subprocess.Popen([BINARY, "usage"], env=self.env, stdin=slave, stdout=slave, stderr=slave) as proc:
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

    def test_explorer_filter_selection_and_history(self):
        self.populate()
        view = Terminal(self, self.env, BINARY, "usage")
        self.assertIn("data/", view())
        self.assertNotIn("sparse", view(b"/data", until="Enter done"))
        view(b"\r")
        self.assertIn("1 selected", view(b" "))
        view(b"\r", until="nested/")
        self.assertIn("1 selected", view(b" "))
        self.assertIn("Growth history", view(b"g"))
        view(b"q")

    def test_cache_clone_evidence_and_downloads(self):
        source = self.root / "old"
        source.write_bytes(os.urandom(65536))
        subprocess.run(["cp", "-c", source, self.root / "clone"], check=True)
        os.utime(source, (1, 1))
        downloads = json.loads(self.cli("downloads", "--json"))
        self.assertEqual([r["name"] for r in downloads["entries"]], ["old"])
        self.assertTrue(downloads["entries"][0]["clone_shared"])
        report = json.loads(self.run_usage("--refresh", "--json"))
        (self.root / "fresh").write_bytes(b"hello")
        if os.getuid() != 0:
            locked = self.root / "locked"
            locked.mkdir()
            locked.chmod(0)
            try:
                self.run_usage("--refresh", "--json", status=2)
            finally:
                locked.chmod(0o700)
        cached = json.loads(self.run_usage("--cached", "--json"))
        self.assertTrue(cached["cached"])
        self.assertEqual(cached["measured"], report["measured"])
        self.assertEqual(cached["entries"], report["entries"])
        self.root.rename(self.home / "earlier")
        self.root.mkdir()
        self.assertIn("replaced", self.run_usage("--cached", status=1))
        self.run_usage("--invalidate")
        self.run_usage("--cached", status=1)
