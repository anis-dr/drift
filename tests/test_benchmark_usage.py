"""Disposable benchmark fixtures, terminal transcripts and failing analyzers."""

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import benchmark_usage as bench


class Benchmark(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "sample"
        self.tree = dict(groups={"photos": 4096, "builds": 8192}, files=3,
                         logical_bytes=12288, allocated_bytes=12288)

    def test_manifest_and_disk_reserve(self):
        with patch("benchmark_usage.shutil.disk_usage") as usage:
            usage.return_value.free = bench.RESERVE
            with self.assertRaisesRegex(ValueError, "reserve"):
                bench.populate(self.root, 1)
            self.assertFalse(self.root.exists())
            usage.return_value.free *= 2
            bench.populate(self.root, 1)
        tree = bench.inventory(self.root, 1)
        self.assertEqual((tree["files"], tree["directories"]), (192, 24))
        self.assertEqual(tree["allocated_bytes"], 1736704)
        next(self.root.rglob("*.dat")).unlink()
        with self.assertRaises(ValueError):
            bench.inventory(self.root, 1)

    def test_alternation_and_summary(self):
        schedule = list(bench.plan(5))
        self.assertEqual(len(schedule), 24)
        self.assertEqual([r[2] for r in schedule], ["drift", "mole"] * 12)
        runs = [dict(mode=m, side=s, trial=t, exit_s=t or 999) for m, t, s in schedule]
        for metrics in bench.summary(runs).values():
            self.assertEqual(metrics["exit_s"], dict(n=5, median=3, min=1, max=5))

    def test_real_home_and_inherited_settings_do_not_reach_child(self):
        with patch.dict(os.environ, MOLE_CACHE="personal", DRIFT_ROOT="/", XDG_CACHE_HOME="/"):
            home = self.base / "fresh"
            env = bench.environment(home, self.root)
            self.assertNotIn("MOLE_CACHE", env)
            self.assertEqual(env["DRIFT_ROOT"], str(self.root))
            for key in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "TMPDIR", "DRIFT_STATE_DIR"):
                self.assertTrue(Path(env[key]).is_relative_to(home))

    def test_incomplete_cached_wrong_root_and_wrong_sizes(self):
        entries = [dict(name=k, directory=True, complete=True, allocated_bytes=v, logical_bytes=v)
                   for k, v in self.tree["groups"].items()]
        drift = dict(root=str(self.root), metric="allocated", complete=True, cached=False,
                     skipped=[], logical_bytes=12288, allocated_bytes=12288, entries=entries)
        bench.validate_json("drift", drift, self.root, self.tree)
        for change in (dict(root="/"), dict(cached=True), dict(skipped=["x"]), dict(complete=False),
                       dict(logical_bytes=1), dict(entries=[entries[0]] * 2),
                       dict(entries=[entries[0], dict(entries[1], allocated_bytes=0)])):
            with self.assertRaises(ValueError):
                bench.validate_json("drift", drift | change, self.root, self.tree)

    def child(self, mode, program, timeout=3):
        self.result = dict(mode=mode, side="mole")
        with tempfile.TemporaryDirectory(dir=self.base) as home:
            bench.run_child([sys.executable, "-I", "-S", "-c", program], Path(home), self.root,
                            self.tree, timeout, self.result, bytearray())

    def test_successful_process_with_partial_or_incorrect_json(self):
        entries = [dict(name=k, path=str(self.root / k), is_dir=True, size=v, scan_status="complete")
                   for k, v in self.tree["groups"].items()]
        report = dict(path=str(self.root), overview=False, total_size=12288, total_files=3,
                      scan_status="complete", entries=entries)
        self.child("json", f"print({json.dumps(report)!r})")
        for change in (dict(scan_status="partial"), dict(total_files=1), dict(total_size=0),
                       dict(entries=[entries[0], dict(entries[1], scan_status="unavailable")])):
            with self.assertRaises(ValueError):
                self.child("json", f"print({json.dumps(report | change)!r})")
            self.assertEqual(self.result["status"], 0)

    def test_absolute_row_and_column_in_incremental_drift_paints(self):
        screen = bench.Screen()
        for chunk in (b"000\x1b[", b"2d123\x1b[1d\x1b[", b"2G42"):
            frame, = screen.frames(chunk, "drift")
        self.assertEqual(frame.splitlines()[:2], ["042", "   123"])

    def test_progress_placeholder_then_one_usable_row_then_complete(self):
        screen = bench.Screen()
        result = {}
        header = f"Analyze Disk  {self.root} | Total: 12.3 kB"
        photos = "▶ 33.3% | 📁 photos 4.1 kB"
        builds = "  66.7% | 📁 builds 8.2 kB"
        frames = [
            f"{header}\r\nScanning: 0 files\r\n▶ -- 📁 photos scanning\r\nQ/Ctrl+C Quit",
            "\x1b[3H" + photos + "\x1b[K",
            "\x1b[2H" + builds + "\x1b[K",
        ]
        for n, frame in enumerate(frames):
            for byte in (frame + "\x1b[5;H").encode():
                for text in screen.frames(bytes([byte]), "mole"):
                    bench.observe("mole", text, self.root, self.tree, n, result)
            self.assertEqual("usable_s" in result, n >= 1)
            self.assertEqual("listing_s" in result, n == 2)
        self.assertEqual(result, dict(progress_s=0, usable_s=1, listing_s=2))

    def test_fake_pty_requires_sizes_and_clean_exit(self):
        output = (f"Analyze Disk  {self.root} | Total: 12.3 kB\n▶ 33% | 📁 photos 4.1 kB\n"
                  "  67% | 📁 builds 8.2 kB\nQ/Ctrl+C Quit\x1b[5;H")
        child = f"import os,tty; tty.setcbreak(0); print({output!r},flush=True); assert os.read(0,1)==b'q'"
        self.child("pty", child)
        self.assertLessEqual(self.result["listing_s"], self.result["exit_s"])
        with self.assertRaisesRegex(ValueError, "verified listing"):
            self.child("pty", f"print({output.replace('8.2 kB', 'scanning')!r})")
        with self.assertRaisesRegex(ValueError, "exit 2"):
            self.child("pty", child + "; os._exit(2)")

    @unittest.skipUnless(sys.platform == "darwin", "macOS CLI")
    def test_failed_warmup_retains_transcript_and_suppresses_summary(self):
        output = self.base / "evidence"
        drift = self.base / "drift"
        drift.write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo test; exit; fi\necho failed; exit 3\n')
        drift.chmod(0o700)
        mole = self.base / "analyze-go"
        mole.write_bytes(drift.read_bytes())
        mole.chmod(0o700)
        argv = ["benchmark_usage.py", "--output", str(output), "--batches", "1",
                "--drift", str(drift), "--mole", str(mole), "--mole-version", "test"]
        with patch.object(sys, "argv", argv), patch("benchmark_usage.space"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bench.main(), 1)
        report = json.loads((output / "report.json").read_text())
        self.assertFalse(report["valid"])
        self.assertNotIn("summary", report)
        self.assertEqual((report["failures"], report["timeouts"]), (1, 0))
        self.assertEqual(len(report["runs"]), 1)
        self.assertIn(b"failed", (output / report["runs"][0]["transcript"]).read_bytes())

    def test_hung_child_is_reaped(self):
        with self.assertRaises(TimeoutError):
            self.child("pty", "import time; time.sleep(60)", timeout=0.1)
        self.assertLess(self.result["status"], 0)


if __name__ == "__main__":
    unittest.main()
