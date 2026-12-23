"""Exercise real APFS stream identity and set-relative allocation."""

import json
import os
import subprocess
import unittest

from terminal_session import Terminal
from test_cli import BINARY, MIB
import test_usage


class Clones(unittest.TestCase):
    setUp = test_usage.Usage.setUp
    cli = test_usage.Usage.cli

    def measure(self, *args):
        return json.loads(self.cli("usage", *args, "--json"))

    def clone(self, source, relative):
        destination = self.root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["/bin/cp", "-c", source, destination], check=True)
        self.assertNotEqual(source.stat().st_ino, destination.stat().st_ino)
        return destination

    def test_cross_directory_totals_order_selection_and_cache(self):
        first = self.root / "a"
        first.mkdir()
        source = first / "payload"
        source.write_bytes(os.urandom(MIB))
        other = self.clone(source, "b/nested/other")
        self.clone(other, "b/nested/third")
        os.link(source, first / "hardlink")
        # A normal write of the same bytes must keep its own allocation.
        control = self.root / "control"
        control.write_bytes(source.read_bytes())
        plain = self.measure()
        self.assertEqual(plain["logical_bytes"], 4 * MIB)
        self.assertEqual(plain["allocated_bytes"], 2 * MIB)
        self.assertIsNone(plain["recoverable_bytes"])
        self.assertEqual([(r["name"], r["allocated_bytes"], r["share_percent"]) for r in plain["entries"]],
                         [("a", MIB, 50), ("control", MIB, 50), ("b", 0, 0)])
        self.assertEqual(plain["entries"][-1]["standalone_allocated_bytes"], MIB)
        self.assertEqual(self.measure(other.parent)["allocated_bytes"], MIB)
        self.assertIn("2 MiB allocated · 4 MiB logical", self.cli("usage"))
        logical = self.measure("--logical")
        self.assertEqual(logical["entries"][0]["name"], "b")
        self.assertEqual(logical["entries"][0]["share_percent"], 50)
        for mode in ("--refresh", "--cached"):
            report = self.measure(mode)
            self.assertEqual(plain["entries"], report["entries"])
            self.assertEqual(plain["allocated_bytes"], report["allocated_bytes"])
        view = Terminal(self, self.env, BINARY, "usage", "--cached", cols=130)
        self.assertIn("2 MiB allocated", view())
        view(b"/b\r ", until="1 selected · 1 MiB allocated")
        view(b"\r\r", until="other")
        self.assertIn("1 MiB allocated", view(b" ", until="1 selected · 1 MiB allocated"))
        view(b"\x7f\x7f/a\r ", until="2 selected · 1 MiB allocated")
        view(b"a", until="2 selected · 2 MiB logical")
        view(b"q")

    def test_divergence_after_clone_with_an_unchanged_sibling(self):
        a = self.root / "a"
        a.write_bytes(os.urandom(MIB))
        b = self.clone(a, "b")
        self.clone(a, "c")
        self.assertEqual(self.measure()["allocated_bytes"], MIB)
        with b.open("r+b") as file:
            file.write(b"edit")
        report = self.measure()
        self.assertEqual(report["logical_bytes"], 3 * MIB)
        self.assertEqual(report["allocated_bytes"], MIB + b.stat().st_blocks * 512)
        self.assertTrue(report["sharing_uncertain"])
        self.assertIn("Sharing uncertain", self.cli("usage"))
        rows = {e["name"]: e for e in report["entries"]}
        self.assertTrue(rows["b"]["sharing_uncertain"])
        self.assertFalse(rows["b"]["clone_shared"])
        self.assertTrue(rows["a"]["clone_shared"])
        self.assertEqual(rows["c"]["allocated_bytes"], 0)

    def test_sparse_and_downloads_recompute_for_just_the_old_files(self):
        source = self.root / "a-new"
        with source.open("wb") as file:
            file.seek(16 * MIB)
            file.write(os.urandom(65536))
        old = self.clone(source, "b-old")
        older = self.clone(source, "c-old")
        for file in (old, older):
            os.utime(file, (1, 1))
        blocks = source.stat().st_blocks * 512
        self.assertLess(blocks, source.stat().st_size)
        self.assertEqual(self.measure()["allocated_bytes"], blocks)
        result = json.loads(self.cli("downloads", "--json"))
        self.assertEqual(result["logical_bytes"], 2 * source.stat().st_size)
        self.assertEqual(result["allocated_bytes"], blocks)
        self.assertEqual([(e["name"], e["allocated_bytes"]) for e in result["entries"]],
                         [("b-old", blocks), ("c-old", 0)])
        view = Terminal(self, self.env, BINARY, "usage")
        view()
        view(b"/c-old\r ", until="1 selected · 64 KiB allocated")
        view(b"\x7f/b-old\r ", until="2 selected · 64 KiB allocated")
        view(b"q")

    def test_hard_link_and_its_clone_are_counted_once_per_selection(self):
        a = self.root / "a"
        a.write_bytes(os.urandom(MIB))
        os.link(a, self.root / "second")
        self.clone(a, "third")
        result = self.measure("--refresh")
        self.assertEqual(result["allocated_bytes"], MIB)
        self.assertEqual(result["logical_bytes"], 2 * MIB)
        view = Terminal(self, self.env, BINARY, "usage", "--cached", cols=120)
        view()
        view(b"/second\r ", until="1 selected · 1 MiB allocated")
        view(b"a", until="1 selected · 1 MiB logical")
        view(b"a", until="1 selected · 1 MiB allocated")
        view(b"\x7f/third\r ", until="2 selected · 1 MiB allocated")
        view(b"q")
        file, = self.state.glob("usage-*.json")
        tree = json.loads(file.read_text())
        tree["folders"][-1]["members"][0]["stream"]["allocated"] += 1
        file.write_text(json.dumps(tree))
        self.cli("usage", "--cached", status=1)

    def test_sparse_alias_standalone_and_filtered_scope(self):
        nested = self.root / "a"
        nested.mkdir()
        original = nested / "payload"
        with original.open("wb") as file:
            file.truncate(MIB)
        os.link(original, self.root / "second")
        os.utime(original, (1, 1))
        self.measure("--refresh")
        self.assertEqual(self.measure("--cached")["logical_bytes"], MIB)
        self.assertEqual(json.loads(self.cli("downloads", "--json"))["logical_bytes"], MIB)
        view = Terminal(self, self.env, BINARY, "usage", "--cached", "--logical", cols=120)
        view()
        view(b"/second\r ", until="1 selected · 1 MiB logical")
        view(b"q")

    def test_old_cache_requires_refresh(self):
        (self.root / "test").write_text("example")
        self.measure("--refresh")
        file, = self.state.glob("usage-*.json")
        old = json.loads(file.read_text())
        old.pop("accounting_version")
        for folder in old["folders"]:
            folder.pop("members")
            folder.pop("sharing_uncertain")
            for row in folder["entries"]:
                row.pop("standalone_allocated_bytes")
                row.pop("sharing_uncertain")
        file.write_text(json.dumps(old))
        self.assertIn("--refresh", self.cli("usage", "--cached", status=1))
        self.measure("--refresh")
        self.assertTrue(self.measure("--cached")["cached"])
