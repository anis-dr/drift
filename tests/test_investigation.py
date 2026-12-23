"""Exercise the documented read-only investigation against real CLI output."""

import json
import unittest

import test_storage


class Investigation(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory

    def test_dependency_growth_without_volume_evidence(self):
        relative = "web/feature one/node_modules"
        payload = relative + "/pkg/data"
        growth = 40 * 1024**3
        self.make(payload, 1)
        self.cli("snapshot", "--classify")
        self.inventory()
        self.make(payload, 1 + 40 * 1024)
        self.cli("snapshot", "--classify")
        self.inventory()

        def snapshot():
            return {p.relative_to(self.home): (p.stat().st_size, p.stat().st_mtime_ns)
                    for p in self.home.rglob("*")}

        def report(*words):
            return json.loads(self.cli(*words, "--root", self.root, "--json"))

        before = snapshot()
        capacity = report("status")
        self.assertIsNone(capacity["seven_day_change_bytes"])
        self.assertIsNone(capacity["days_until_full"])
        self.assertFalse(json.loads(self.cli("daemon", "status", "--json"))["enabled"])
        scans = report("history")
        self.assertEqual(len(scans), 2)
        self.assertFalse(any(row["skipped"] for row in scans))
        changes = report("storage", "--since", "1")
        self.assertEqual(changes["previous"], scans[0]["timestamp"])
        self.assertEqual(changes["timestamp"], scans[1]["timestamp"])
        self.assertEqual(changes["net_logical_bytes"], growth)
        finding, = changes["findings"]
        self.assertEqual(finding["path"], relative)
        self.assertEqual(finding["delta_bytes"], growth)
        self.assertEqual(finding["rule"]["owner"], "Node.js dependencies")
        diff = report("diff")
        self.assertEqual(diff["logical_delta_bytes"], growth)
        self.assertEqual(diff["changes"][0]["categories"][0]["category"], "Node.js dependencies")
        self.assertEqual(diff["changes"][0]["categories"][0]["delta_bytes"], growth)
        sizes = json.loads(self.cli("usage", self.root, "--json"))
        self.assertLess(sizes["allocated_bytes"], growth)
        self.assertIsNone(sizes["recoverable_bytes"])
        self.assertEqual(json.loads(self.cli("protect", "--list", "--json")), [])
        self.assertFalse(report("clean", relative)["eligible"])
        self.assertFalse(any(p["plan"]["eligible"] for p in report("purge")))
        self.assertEqual(json.loads(self.cli("clean", "history", "--json")), [])
        self.cli("undo", "--json", status=1)
        self.assertEqual(before, snapshot())
