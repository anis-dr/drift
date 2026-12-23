"""Small real fixtures only. Large layouts are checked without creating their files."""

import contextlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

import benchmark_scale as bench


class Scale(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "sample"
        self.tree = dict(kind="skew", entries=3000, files=2930, directories=70, logical_bytes=12288,
                         allocated_bytes=12288, groups={"Downloads": 4096, "dominant": 8192})

    def test_layout_is_exact_and_low_space(self):
        for entries in (3000, 1_000_000, 10_000_000):
            layout = list(bench.batches("skew", entries))
            groups = {p.parts[0] for p, _, _ in layout}
            self.assertGreater(len(groups) - 1, 64)
            self.assertTrue(all(n >= 1 and blocks > 0 for _, n, blocks in layout))
            self.assertEqual(1 + sum(n + 1 for _, n, _ in layout), entries)
            self.assertEqual(1 + sum(n + 1 for p, n, _ in layout if p.parts[0] == "dominant"),
                             entries * 95 // 100)
            self.assertLess(sum(blocks for _, _, blocks in layout) * 4096, 64 * 2**20)
        self.assertEqual(list(bench.batches("direct", 100000)), [(Path("."), 100000, 1)])

    def test_schedule_and_stats(self):
        args = SimpleNamespace(compare_stat=False, mode=None, baseline=True, mole=True, trials=2, warmups=1)
        plan = list(bench.schedule(args, "skew"))
        self.assertEqual(len(plan), 30)
        self.assertEqual([v for m, t, v in plan if t == 1 and m == "usage-json"], ["drift", "mole", "baseline"])
        self.assertFalse(any(m.startswith("scan") and v == "mole" for m, _, v in plan))
        self.assertFalse(any(v == "mole" for _, _, v in bench.schedule(args, "sharing")))
        args.compare_stat = True
        paired = list(bench.schedule(args, "direct"))
        self.assertEqual(sum(v == "stat" for _, _, v in paired), 12)
        self.assertEqual([v for m, t, v in paired if m == "scan-pty" and t == 1],
                         ["drift", "stat", "baseline"])
        runs = [dict(mode=m, variant=v, trial=t, phase="initial", fresh_s=t or 999) for m, t, v in plan]
        for metrics in bench.summary(runs).values():
            self.assertEqual(metrics["fresh_s"], dict(n=2, median=1.5, min=1, max=2))

    def test_progress_and_last_scan_are_not_fresh(self):
        for mode, page in (
            ("scan-pty", f"≋ drift  {self.root}   12 KiB allocated\nStorage\n"
                         "› Downloads Protected Downloads  4 KiB\nRecoverable space unknown\nq quit"),
            ("usage-pty", f"≋ drift  Usage  {self.root}\n12 KiB allocated · 12 KiB logical · 2 entries\n"
                          "› dominant/ 66.7%  8 KiB  8 KiB\n  Downloads/ 33.3%  4 KiB  4 KiB\nq quit"),
        ):
            run = dict(mode=mode, variant="drift", _prior=self.tree)
            for i, suffix in enumerate(("Last scan · Scanning", "Scanning", ""), start=1):
                self.assertEqual(bench.observe(page + " " + suffix, self.root, self.tree, i, run), i == 3)
            self.assertEqual((run["cached_s"], run["usable_s"], run["fresh_s"]), (1, 2, 3))
            for bad in (page.replace("4 KiB", "5 KiB"), page + " partial", page.replace("12 KiB", "9 KiB"),
                        page.replace(str(self.root), "/"), page.replace("q quit", "pending")):
                self.assertFalse(bench.observe(bad, self.root, self.tree, 1, dict(mode=mode, variant="drift")))

    def test_json_rejects_missing_or_incorrect_measurements(self):
        scan = dict(root=str(self.root), metric="allocated", skipped=[], allocated_bytes=12288, logical_bytes=12288,
                    findings=[dict(path="Downloads", complete=True, allocated_bytes=4096, logical_bytes=4096)])
        usage = dict(scan, complete=True, entries=[
            dict(name=k, directory=True, complete=True, allocated_bytes=v, logical_bytes=v)
            for k, v in self.tree["groups"].items()])
        for cmd, data, wrong in (("scan", scan, dict(findings=[])), ("usage", usage, dict(entries=usage["entries"]*2))):
            bench.validate_json(data, self.root, self.tree, cmd, False)
            for change in (wrong, dict(cached=True), dict(skipped=["x"]), dict(allocated_bytes=0),
                           dict(logical_bytes=0), dict(root="/"), dict(complete=False)):
                with self.assertRaises(ValueError):
                    bench.validate_json(data | change, self.root, self.tree, cmd, False)

        bench.validate_json(dict(usage, cached=False), self.root, self.tree, "usage", False)
        del usage["complete"]
        with self.assertRaises(ValueError):
            bench.validate_json(usage, self.root, self.tree, "usage", False)

    def test_repeat_series_use_fixture_totals_without_journals_or_extra_scans(self):
        bench.prepare(self.base, "original", 216)
        tree = bench.inventory(self.root, "original", 216)
        report = dict(tree=tree, runs=[])
        args = SimpleNamespace(compare_stat=False, output=self.base, timeout=1, mode=None, warmups=0, trials=1, baseline=True, mole=True)

        def measure(argv, home, root, expected, timeout, run, raw):
            self.assertEqual(expected["allocated_bytes"], bench.inventory(root, "original", 216)["allocated_bytes"])
            run["fresh_s"] = 1

        for candidate_only in (True, False):
            args.repeat_candidate, args.repeat = candidate_only, not candidate_only
            for mode, _, variant in bench.schedule(args, "original"):
                report["runs"].clear()
                with patch.object(bench, "measure", side_effect=measure), contextlib.redirect_stdout(io.StringIO()):
                    bench.series(args, report, Path(variant), self.root, mode, 1, variant)
                phases = [("initial", 0)]
                if variant == "drift" or (variant == "baseline" and not candidate_only):
                    phases.extend([("unchanged", 0), ("changed", 2)])
                self.assertEqual([(r["phase"], r["changed_files"]) for r in report["runs"]], phases)
                self.assertEqual(bench.inventory(self.root, "original", 216), tree)

    def test_reuse_rejects_replaced_sample_before_launch(self):
        bench.prepare(self.base, "original", 216)
        self.root.rename(self.base / "old")
        self.root.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError, "identity"):
            bench.benchmark(SimpleNamespace(output=self.base.parent / "unused"), self.base)

    def test_terminal_error_is_retained_even_if_child_exits_before_read(self):
        raw = bytearray()
        run = dict(mode="scan-pty", variant="drift")
        with self.assertRaisesRegex(ValueError, "exit 3"):
            bench.measure(["/bin/sh", "-c", "echo failed; exit 3"], self.base, self.root,
                          self.tree, 5, run, raw)
        self.assertEqual(raw.strip(), b"failed")
        self.assertEqual(run["status"], 3)

    def test_mutation_rejects_symlinks_and_hard_links(self):
        self.root.mkdir()
        target = self.base / "untouched"
        target.touch()
        link = self.root / "item-000001.dat"
        link.symlink_to(target)
        with self.assertRaises(OSError):
            bench.edit(self.root, Path(link.name), 0)
        link.unlink()
        os.link(target, link)
        with self.assertRaises(ValueError):
            bench.edit(self.root, Path(link.name), 0)
        self.assertEqual(target.read_bytes(), b"")

    @unittest.skipUnless(sys.platform == "darwin", "macOS fixture generator")
    def test_real_skew_and_restoration_on_failure(self):
        bench.prepare(self.base, "skew", 3000)
        tree = bench.inventory(self.root, "skew", 3000)
        with self.assertRaisesRegex(RuntimeError, "abort"):
            with bench.changed(self.root, tree) as changed:
                self.assertEqual(changed["changed_files"], 30)
                self.assertEqual(changed["allocated_bytes"], tree["allocated_bytes"] + 30 * 4096)
                for path, _ in bench.change_paths(tree):
                    self.assertEqual((self.root / path).stat().st_size, 4096)
                raise RuntimeError("abort")
        self.assertEqual(bench.inventory(self.root, "skew", 3000), tree)
        (self.root / "Downloads" / "extra").touch()
        with self.assertRaises(bench.subprocess.CalledProcessError):
            bench.inventory(self.root, "skew", 3000)

    @unittest.skipUnless(sys.platform == "darwin", "macOS APFS")
    def test_shared_allocations(self):
        bench.prepare(self.base, "sharing", 8)
        tree = bench.inventory(self.root, "sharing", 8)
        self.assertEqual(bench.charge(tree, "scan") - bench.charge(tree, "usage"), 65536)
        self.assertEqual(tree["logical_bytes"] - tree["storage_bytes"], 256 * 2**20)

    @unittest.skipUnless(sys.platform == "darwin", "macOS CLI")
    def test_failure_and_timeout_leave_raw_evidence_and_no_summary(self):
        binary = self.base / "fixture-cli"
        for cmd, timeout in (("exit 2", 0), ("exec /bin/sleep 20", 1)):
            binary.write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo test; exit; fi\n'
                              'echo "$HOME $DRIFT_ROOT $DRIFT_STATE_DIR"\n' + cmd + '\n')
            binary.chmod(0o700)
            output = self.base / f"out-{timeout}"
            argv = ["benchmark_scale", "--fixture", "original", "--entries", "216", "--mode", "scan-json",
                    "--drift", str(binary), "--timeout", "0.5", "--output", str(output)]
            with patch.object(sys, "argv", argv), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(bench.main(), 1)
            report = json.loads((output / "report.json").read_text())
            self.assertFalse(report["valid"])
            self.assertEqual((report["failures"], report["timeouts"]), (1, timeout))
            self.assertNotIn("summary", report)
            run, = report["runs"]
            home, sample, state = (output / run["transcript"]).read_text().split()
            self.assertEqual(state, home + "/drift")
            self.assertNotEqual(home, str(Path.home()))
            self.assertTrue(sample.startswith("/private/tmp/"))
            self.assertFalse(Path(sample).exists())
            self.assertIn("peak_rss_bytes", run)


if __name__ == "__main__":
    unittest.main()
