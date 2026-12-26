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

    def test_session_switch_and_split_osc_close(self):
        screen = bench.Screen()
        list(screen.frames(b"previous\x1b]8;;\x1b", "drift"))
        frame, = screen.frames(b"\\\x1b[?1049l\x1b[?1049h2.7%\b\b6", "drift")
        self.assertEqual(frame.strip(), "2.6%")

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

    def test_matrix_interleaves_variants_and_separates_drilldown(self):
        variants = {"baseline", "drift", "drift-1", "drift-2", "drift-4", "drift-8", "mole"}
        schedule = list(bench.plan(5, matrix=True, drilldown=True))
        self.assertEqual(len(schedule), 120)
        self.assertEqual(schedule[:84], list(bench.plan(5, matrix=True)))
        for mode in ("pty", "json", "drilldown"):
            rounds = [[v for m, t, v in schedule if m == mode and t == trial] for trial in range(6)]
            self.assertEqual(len({r[0] for r in rounds}), 6)
            for order in rounds:
                self.assertCountEqual(order, variants - {"mole"} if mode == "drilldown" else variants)
        runs = [dict(mode=m, trial=t, variant=v, side="mole" if v == "mole" else "drift",
                     cpu_cores=t or 999, load_1m=3, peak_rss_bytes=4096) for m, t, v in schedule]
        stats = bench.summary(runs)
        self.assertEqual(len(stats), 20)
        for metrics in stats.values():
            self.assertEqual(metrics["cpu_cores"], dict(n=5, median=3, min=1, max=5))
            self.assertEqual(metrics["load_1m"]["median"], 3)
            self.assertEqual(metrics["peak_rss_bytes"]["median"], 4096)

    def test_worker_overrides_are_explicit_and_isolated(self):
        with patch.dict(os.environ, DRIFT_USAGE_WORKERS="99"):
            for variant in (None, "drift", "mole", "baseline"):
                self.assertNotIn("DRIFT_USAGE_WORKERS", bench.environment(self.base, self.root, variant))
            for workers in (1, 2, 4, 8):
                env = bench.environment(self.base, self.root, f"drift-{workers}")
                self.assertEqual(env["DRIFT_USAGE_WORKERS"], str(workers))

    def test_real_home_and_inherited_settings_do_not_reach_child(self):
        with patch.dict(os.environ, MOLE_CACHE="personal", DRIFT_ROOT="/", XDG_CACHE_HOME="/"):
            os.environ.pop("LLVM_PROFILE_FILE", None)
            home = self.base / "fresh"
            env = bench.environment(home, self.root)
            self.assertNotIn("MOLE_CACHE", env)
            self.assertEqual(env["DRIFT_ROOT"], str(self.root))
            for key in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "TMPDIR", "DRIFT_STATE_DIR"):
                self.assertTrue(Path(env[key]).is_relative_to(home))
        # Only the place for a profile is handed on, and only when there is one.
        with patch.dict(os.environ, LLVM_PROFILE_FILE="/profiles/%p"):
            self.assertEqual(bench.environment(home, self.root), dict(env, LLVM_PROFILE_FILE="/profiles/%p"))
        with patch.dict(os.environ):
            os.environ.pop("LLVM_PROFILE_FILE", None)
            self.assertNotIn("LLVM_PROFILE_FILE", bench.environment(home, self.root))

    def test_incomplete_cached_wrong_root_and_wrong_sizes(self):
        entries = [dict(name=k, directory=True, complete=True, allocated_bytes=v, logical_bytes=v)
                   for k, v in self.tree["groups"].items()]
        drift = dict(root=str(self.root), metric="allocated", complete=True,
                     skipped=[], logical_bytes=12288, allocated_bytes=12288, entries=entries)
        bench.validate_json("drift", drift, self.root, self.tree)
        bench.validate_json("drift", dict(drift, cached=False), self.root, self.tree)
        for change in (dict(root="/"), dict(cached=True), dict(skipped=["x"]), dict(complete=False),
                       dict(logical_bytes=1), dict(entries=[entries[0]] * 2),
                       dict(entries=[entries[0], dict(entries[1], allocated_bytes=0)])):
            with self.assertRaises(ValueError):
                bench.validate_json("drift", drift | change, self.root, self.tree)

    def child(self, mode, program, timeout=3, side="mole"):
        self.result = dict(mode=mode, side=side)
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

    def test_drift_scroll_regions_preserve_header_and_move_footer(self):
        screen = bench.Screen()
        for chunk in (b"header\r\none\r\ntwo\r\nfooter\x1b[2;5r\x1b[", b"S\x1b[r"):
            frame, = screen.frames(chunk, "drift")
        self.assertEqual(frame.splitlines()[:5], ["header", "two", "footer", "", ""])
        frame, = screen.frames(b"\x1b[2;5r\x1b[2T\x1b[r", "drift")
        self.assertEqual(frame.splitlines()[:5], ["header", "", "", "two", "footer"])

    def test_progressive_drift_needs_correct_row_then_completed_footer(self):
        header = f"Usage  {self.root}\n12 KiB allocated · 12 KiB logical"
        footer = "Scanning · 123 entries inspected  q quit"
        photos = "› photos/  33.3%  4 KiB  4 KiB"
        builds = "  builds/  66.7%  8 KiB  8 KiB"
        result = dict(mode="pty", side="drift")
        for row in ("› photos/ pending", "› photos/ 33.3% 1 KiB", "› ? photos/ 33.3% 4 KiB",
                    "› old-photos/ 33.3% 4 KiB",
                    "› photos/ 33.3% 4 KiB 4 KiB+", "› photos/ --% 4 KiB", photos[1:]):
            self.assertIsNone(bench.next_key(f"{header}\n{row}\n{footer}", self.root, self.tree, 1, result))
            self.assertNotIn("usable_s", result)
        self.assertEqual(result["progress_s"], 1)
        self.assertIsNone(bench.next_key(f"{header}\n{photos}\n{footer}", self.root, self.tree, 2, result))
        self.assertEqual(result["usable_s"], 2)
        full = f"{header}\n{photos}\n{builds}\n"
        with self.assertRaisesRegex(ValueError, "cached"):
            bench.next_key(full + "Last scan · q quit", self.root, self.tree, 3, result)
        self.assertIsNone(bench.next_key(full + footer, self.root, self.tree, 3, result))
        self.assertNotIn("listing_s", result)
        self.assertEqual(bench.next_key(full + "r refresh  q quit", self.root, self.tree, 4, result), b"q")
        self.assertEqual(result["listing_s"], 4)
        self.assertEqual(result["usable_s"], 2)

    def test_drilldown_selects_archives_and_verifies_child_before_quitting(self):
        self.tree = dict(groups={"photos": 4096, "archives": 8192}, files=384, allocated_bytes=12288)
        root = (f"Usage  {self.root}\r\n12 KiB allocated · 12 KiB logical\r\n"
                "  archives/ 66.7% 8 KiB\r\n› photos/ 33.3% 4 KiB\r\nq quit")
        child = (f"Usage  {self.root}/archives\r\n8 KiB allocated · 8 KiB logical · 2 entries\r\n"
                 "› set-0000/ 50.0% 4 KiB\r\n  set-0001/ 50.0% 4 KiB\r\nq quit")
        program = f"""
import os, tty
tty.setraw(0)
def display(text):
    print('\\x1b[2J\\x1b[H' + text, end='', flush=True)
display({root!r})
assert os.read(0, 1) == b'k'
display({root.replace('› photos', '  photos').replace('  archives', '› archives')!r})
assert os.read(0, 1) == b'\\r'
"""
        with patch("benchmark_usage.resident_bytes", side_effect=[100, 200]):
            self.child("drilldown", program + f"display({child!r})\nassert os.read(0, 1) == b'q'", side="drift")
        self.assertLessEqual(self.result["listing_s"], self.result["enter_s"])
        self.assertGreater(self.result["drilldown_s"], 0)
        self.assertEqual(self.result["listing_rss_bytes"], 100)
        self.assertEqual(self.result["drilldown_rss_bytes"], 200)
        self.assertEqual(self.result["cpu_cores"], self.result["cpu_s"] / self.result["exit_s"])
        for wrong in (child.replace("2 entries", "1 entries"), child.replace("set-0001", "set-0002"),
                      child.replace("/archives", "/photos"), child.replace("4 KiB", "8 KiB")):
            self.assertFalse(bench.drilldown_listing(wrong, self.root, self.tree))
        with patch("benchmark_usage.resident_bytes", return_value=100), self.assertRaisesRegex(
                ValueError, "verified drilldown"):
            self.child("drilldown", program + f"display({root!r})", side="drift")

    def test_release_drilldown_checks_visible_rows_and_offscreen_totals(self):
        tree = dict(files=192000, groups={"archives": 1000 * 432 * 1024})
        rows = "".join(f"  set-{i:04}/ 0.1% 432 KiB 432 KiB\n" for i in range(23))
        frame = (f"Usage  {self.root}/archives\n421.9 MiB allocated · 421.9 MiB logical · 1000 entries\n"
                 f"›{rows[1:]}q quit")
        self.assertTrue(bench.drilldown_listing(frame, self.root, tree))
        for wrong in (frame.replace("set-0022", "set-0023"), frame.replace("1000 entries", "23 entries"),
                      frame.replace("421.9 MiB", "9.7 MiB")):
            self.assertFalse(bench.drilldown_listing(wrong, self.root, tree))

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

    def test_mole_first_completed_row_can_be_below_scanning_selection(self):
        frame = (f"Analyze Disk  {self.root} | Total: 12.3 kB\nScanning: 1 dir\n"
                 "▶ 66.7% ⠖ 📁 builds 8.2 kB\n  33.3% | 📁 photos 4.1 kB\nQ/Ctrl+C Quit")
        result = {}
        bench.observe("mole", frame.replace("| 📁", "⠖ 📁"), self.root, self.tree, 0, result)
        self.assertEqual(result, dict(progress_s=0))
        bench.observe("mole", frame, self.root, self.tree, 1, result)
        self.assertEqual(result, dict(progress_s=0, usable_s=1))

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
    def test_matrix_routes_each_variant_and_retains_separate_evidence(self):
        output = self.base / "evidence"
        argv = ["benchmark_usage.py", "--output", str(output), "--mole-version", "test",
                "--smoke", "--drilldown"]
        for flag, filename in (("baseline", "before"), ("drift", "after"), ("mole", "analyze-go")):
            binary = self.base / filename
            binary.write_text(f"#!/bin/sh\necho {filename}\n")
            binary.chmod(0o700)
            argv.extend([f"--{flag}", str(binary)])
        with (patch.object(sys, "argv", argv), patch("benchmark_usage.space"),
              patch("benchmark_usage.run_child") as run, contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(bench.main(), 0)
        report = json.loads((output / "report.json").read_text())
        self.assertEqual((report["baseline"], report["drift"]), ("before", "after"))
        self.assertEqual(len(set(report["sha256"].values())), 3)
        self.assertFalse(report["valid"])
        self.assertNotIn("summary", report)
        self.assertEqual(len(list(output.glob("*.raw"))), 40)
        self.assertEqual(len({call.args[1] for call in run.call_args_list}), 40)
        self.assertEqual(len({call.args[2] for call in run.call_args_list}), 1)
        for result in report["runs"]:
            variant = result["variant"]
            binary = {"baseline": "before", "mole": "analyze-go"}.get(variant, "after")
            self.assertEqual(result["argv"][0], binary)
            self.assertEqual("usage" in result["argv"], variant != "mole")
            self.assertEqual("--json" in result["argv"], result["mode"] == "json")
            self.assertEqual(result["workers"], bench.WORKERS.get(variant))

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

    def test_silent_pty_exit_is_reaped_without_timeout(self):
        with self.assertRaisesRegex(ValueError, "exit 3"):
            self.child("pty", "raise SystemExit(3)")
        self.assertEqual(self.result["status"], 3)
        self.assertIn("peak_rss_bytes", self.result)

    def test_hung_child_is_reaped(self):
        with self.assertRaises(TimeoutError):
            self.child("pty", "import time; time.sleep(60)", timeout=0.1)
        self.assertLess(self.result["status"], 0)


if __name__ == "__main__":
    unittest.main()
