"""Storage estimates allocation from st_blocks alongside logical lengths."""
import json
import os
import unittest

from terminal_session import Terminal
from test_cli import BINARY, MIB
import test_storage


class StorageAllocation(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory

    def test_sparse_disk_rank_preview_and_toggle(self):
        disk = self.make("Library/Containers/com.docker.docker/Data/vms/0/data/Docker.raw", 926 * 1024)
        video = self.make("holiday.mov", 200)
        with video.open("r+b") as f:
            f.write(os.urandom(MIB))
        for cmd in ("storage", "discover", "scan"):
            logical = json.loads(self.cli(cmd, "--logical", "--json"))
            self.assertEqual(logical["metric"], "logical")
            self.assertEqual(logical["findings"][0]["logical_bytes"], disk.stat().st_size)
        view = Terminal(self, self.env, BINARY, "storage", cols=122)
        first = view(until="Recoverable space unknown")
        self.assertIn("1 MiB allocated", first)
        self.assertIn("a logical", first)
        self.assertIn("› Video", first)
        self.assertNotIn("926 GiB", first)
        self.assertIn("▮"*8, first)
        second = view(b"a")
        self.assertIn("926 GiB", second)
        self.assertIn("› Video", second)
        self.assertIn("holiday.mov", view(b"p"))
        view(b"\r")
        self.assertIn("› Docker", view(b"k"))
        self.assertIn("› Docker", view(b"a"))
        self.assertIn("0 B allocated", view(b"\r"))
        view(b"q")

    @unittest.skipIf(os.getuid() == 0, "root bypasses permissions")
    def test_partial_coverage_keeps_units(self):
        self.make("Disk/Docker.raw", 500 * 1024)
        blocked = self.make("blocked/data", 1).parent
        saved = self.inventory()
        blocked.chmod(0)
        self.addCleanup(blocked.chmod, 0o700)
        report = self.inventory(status=2)
        self.assertTrue(report["skipped"])
        for width in (36, 108):
            view = Terminal(self, self.env, BINARY, "scan", cols=width)
            self.assertIn("allocated · partial", view(until="allocated · partial"))
            self.assertIn("logical · partial", view(b"a"))
            view(b"q")
