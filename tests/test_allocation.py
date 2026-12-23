"""Storage estimates allocation from st_blocks without losing logical history."""
import json
import os
import unittest

from terminal_session import Terminal
from test_cli import BINARY, MIB
import test_storage


def allocated(path):
    return path.stat().st_blocks * 512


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
        report = json.loads(self.cli("scan", "--json"))
        self.assertEqual(report["metric"], "allocated")
        self.assertEqual(report["allocated_bytes"], allocated(video) + allocated(disk))
        self.assertEqual(report["logical_bytes"], disk.stat().st_size + video.stat().st_size)
        large, sparse = report["findings"]
        self.assertEqual(large["path"], "holiday.mov")
        self.assertEqual(sparse["allocated_bytes"], 0)
        self.assertEqual(sparse["logical_bytes"], 926 * 1024**3)
        self.assertIn("APFS", report["allocation_note"])
        self.assertIn("0 B allocated", self.cli("storage"))
        for cmd in ("storage", "discover", "scan"):
            logical = json.loads(self.cli(cmd, "--logical", "--json"))
            self.assertEqual(logical["metric"], "logical")
            self.assertEqual(logical["findings"][0]["path"], sparse["path"])
        view = Terminal(self, self.env, BINARY, "storage", cols=122)
        first = view()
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

    def test_deltas_and_links_across_nested_findings(self):
        path = self.make("Downloads/movie.mp4", 256)
        extra = self.make("Downloads/letter")
        extra.write_bytes(os.urandom(1024))
        os.link(extra, self.root / "second")
        before = self.inventory()
        self.assertEqual(before["allocated_bytes"], allocated(extra))
        with path.open("r+b") as f:
            f.write(os.urandom(65536))
        after = self.inventory()
        self.assertEqual(after["net_logical_bytes"], 0)
        self.assertEqual(after["net_allocated_bytes"], allocated(path))
        self.assertEqual(after["allocated_bytes"], sum(f["allocated_bytes"] for f in after["findings"]))
        self.assertEqual(after["allocated_bytes"], allocated(extra) + allocated(path))
        top = after["findings"][0]
        self.assertEqual(top["allocated_delta_bytes"], allocated(path))
        self.assertEqual(top["delta_bytes"], 0)
        self.assertEqual(after["delta_bytes_metric"], "logical")
        self.assertIn("Net allocated change", self.cli("storage"))
        self.assertIn("Net logical change", self.cli("history"))
        self.assertEqual(json.loads(self.cli("alerts", "--json"))["metric"], "logical")

    def test_logical_only_history_survives_refresh(self):
        self.make("movies/archive.mov", 110)
        self.inventory()
        self.make("movies/archive.mov", 120)
        self.inventory()
        path, = self.state.glob("storage-*.json")
        raw = json.loads(path.read_text())
        def legacy(row):
            for k in ("allocated_bytes", "net_allocated_bytes", "allocated_delta_bytes", "metric",
                      "delta_bytes_metric", "allocation_note", "verified_checkouts"):
                row.pop(k, None)
        legacy(raw["latest"])
        for item in raw["latest"]["findings"]:
            legacy(item)
        for scan in raw["past"]:
            legacy(scan["summary"])
            for point in scan["points"]:
                legacy(point)
        path.write_text(json.dumps(raw))
        old = path.read_bytes()
        report = json.loads(self.cli("storage", "--json"))
        self.assertIsNone(report["allocated_bytes"])
        self.assertIsNone(report["findings"][0]["allocated_bytes"])
        self.assertIn("drift scan", report["allocation_note"])
        self.assertIn("unknown", self.cli("storage"))
        self.assertIn("120 MiB logical", self.cli("storage", "--logical"))
        view = Terminal(self, self.env, BINARY, "storage")
        self.assertIn("drift scan", view())
        self.assertIn("120 MiB logical", view(b"a"))
        view(b"q")
        self.assertEqual(path.read_bytes(), old)
        self.make("movies/archive.mov", 140)
        latest = self.inventory()
        self.assertEqual(len(latest["history"]), 3)
        self.assertIsNone(latest["net_allocated_bytes"])
        self.assertIsNone(latest["findings"][0]["allocated_delta_bytes"])
        self.assertEqual(latest["net_logical_bytes"], 20*MIB)
        self.assertEqual(latest["allocated_bytes"], 0)
        self.assertEqual(self.inventory()["net_allocated_bytes"], 0)

    @unittest.skipIf(os.getuid() == 0, "root bypasses permissions")
    def test_partial_coverage_keeps_units_and_unknown_deltas(self):
        self.make("Disk/Docker.raw", 500 * 1024)
        blocked = self.make("blocked/data", 1).parent
        saved = self.inventory()
        blocked.chmod(0)
        self.addCleanup(blocked.chmod, 0o700)
        report = self.inventory(status=2)
        self.assertTrue(report["skipped"])
        self.assertIsNone(report["net_allocated_bytes"])
        self.assertIsNone(report["findings"][0]["allocated_delta_bytes"])
        self.assertEqual(json.loads(self.cli("storage", "--json"))["timestamp"], saved["timestamp"])
        for width in (36, 108):
            view = Terminal(self, self.env, BINARY, "scan", cols=width)
            self.assertIn("allocated · partial", view(until="allocated · partial"))
            self.assertIn("logical · partial", view(b"a"))
            view(b"q")
