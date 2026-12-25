"""Real worker and terminal observations on a disposable directory tree."""

import json
import os
import re
import subprocess
import unittest

from libraries import library
from test_cli import BINARY
import test_usage

# This test-only dylib observes concurrent metadata calls, injects simulated
# mount and placeholder attributes, and stretches selected calls for PTY tests.
# No fixture switches or filesystem writes are built into Drift.
PROBE = r"""
#include <sys/resource.h>
#include <sys/stat.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static _Atomic int active, peak, released;

// Hold a real input read across the next 24 ms refresh. On Backspace,
// let the outstanding folder finish while the child is still on screen.
static ssize_t focus_read(int fd, void *buf, size_t size) {
    ssize_t n = read(fd, buf, size);
    const char *signal = getenv("FOCUS_PROBE");
    if (n > 0 && signal && isatty(fd)) {
        unsigned char key = *(unsigned char *)buf;
        if (key == 'a' || key == 127) {
            if (key == 127) released = 1;
            usleep(key == 127 ? 250000 : 60000);
            if (close(open(signal, O_CREAT | O_EXCL | O_WRONLY, 0600))) abort();
        }
    }
    return n;
}

static int probe(int fd, const char *name, struct stat *s, int flags) {
    int rc = fstatat(fd, name, s, flags);
    if (rc || strncmp(name, "fixture-", 8)) return rc;
    if (getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD) != 1 ||
        !(flags & AT_SYMLINK_NOFOLLOW)) abort();
    if (!strcmp(name, "fixture-move") && getenv("MOVE_FIXTURE") &&
        renameat(fd, "a", fd, "fixture-move/a")) abort();
    if (!strncmp(name, "fixture-side-", 13)) usleep(3000);
    if (!strcmp(name, "fixture-mount")) ++s->st_dev;
    if (!strcmp(name, "fixture-cloud")) s->st_flags |= SF_DATALESS;
    if (!strncmp(name, "fixture-wait", 12)) {
        int n = ++active, old = peak;
        while (old < n && !atomic_compare_exchange_weak(&peak, &old, n)) {}
        const char *gate = getenv("LATE_FOLDER_GATE");
        // Yield between entries so a foreground folder can borrow a lane.
        // Stop adding latency as soon as the test sees the intended frame.
        if (gate && !access(gate, F_OK)) released = 1;
        if (!released) usleep(20000);
        --active;
    }
    return rc;
}
// The load that macOS reports, so that a test can choose it.
static int load(double *values, int count) {
    const char *known = getenv("KNOWN_LOAD");
    if (!known) return getloadavg(values, count);
    values[0] = atof(known);
    return 1;
}
__attribute__((destructor)) static void report(void) {
    if (getenv("REPORT_WORKERS")) fprintf(stderr, "peak=%d active=%d\n", peak, active);
}
__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hooks[] = {
    { (void *)probe, (void *)fstatat }, { (void *)focus_read, (void *)read },
    { (void *)load, (void *)getloadavg }
};
"""


class UsageWorkers(unittest.TestCase):
    def setUp(self):
        test_usage.Usage.setUp(self)
        self.env["DRIFT_METADATA"] = "stat"
        self.env["DYLD_INSERT_LIBRARIES"] = str(library(PROBE, "-include", "fcntl.h"))

    def test_skew_and_limits(self):
        for i in range(32):
            d = self.root / "single/deep/branch" / str(i)
            d.mkdir(parents=True)
            (d / "fixture-wait").write_bytes(b"x")
        for workers in (1, 2, 4, 8):
            env = dict(self.env, REPORT_WORKERS="1", DRIFT_USAGE_WORKERS=str(workers))
            result = subprocess.run([BINARY, "usage", "--json"], env=env, cwd=self.root,
                                    text=True, capture_output=True, check=True, timeout=10)
            self.assertEqual(json.loads(result.stdout)["logical_bytes"], 32)
            peak = int(result.stderr.split("peak=")[1].split()[0])
            self.assertIn("active=0", result.stderr)
            self.assertLessEqual(peak, workers)
            self.assertGreaterEqual(peak, min(workers, 2, os.cpu_count()))

    def test_automatic_cap_and_fixed_number_in_every_scan(self):
        # A project whose dependencies are found by Purge and targeted Clean.
        app = self.root / "app"
        app.mkdir()
        (app / "package.json").write_text("{}")
        for i in range(32):
            folder = app / "node_modules" / f"package-{i:02}"
            folder.mkdir(parents=True)
            (folder / "fixture-wait").write_bytes(b"x")
        cores = os.cpu_count()
        commands = (("analyze", "--json", "--no-history"), ("usage", "--json"), ("scan", "--json"),
                    ("review", "--json"), ("purge", "--json"),
                    ("clean", "app/node_modules", "--kind", "project", "--dry-run", "--json"))
        for command in commands:
            answers = set()
            for load, fixed, least, most in ((0, None, 2, 4), (cores * 3, None, 2, 2), (0, 8, 5, 8), (cores * 3, 8, 5, 8)):
                with self.subTest(command=command[0], load=load, fixed=fixed):
                    env = dict(self.env, REPORT_WORKERS="1", KNOWN_LOAD=str(load))
                    if fixed:
                        env["DRIFT_WORKERS"] = str(fixed)
                    run = subprocess.run([BINARY, *command], cwd=self.root, env=env, text=True,
                                         capture_output=True, timeout=15)
                    self.assertEqual(run.returncode, 0, run)
                    peak = int(run.stderr.split("peak=")[1].split()[0])
                    self.assertLessEqual(peak, most)
                    self.assertGreaterEqual(peak, min(least, cores))
                    answers.add(re.sub(r'"(measured|timestamp)":"[^"]*"', "", run.stdout))
            self.assertEqual(len(answers), 1, command)

    def test_storage_and_usage_split_inside_a_wide_root(self):
        for i in range(70):
            (self.root / f"side-{i}").mkdir()
        for i in range(32):
            folder = self.root / "zz-dominant" / f"child-{i}"
            folder.mkdir(parents=True)
            (folder / "fixture-wait").write_bytes(b"x")
        for command in ("scan", "usage"):
            for workers in (1, 4):
                env = dict(self.env, REPORT_WORKERS="1", DRIFT_WORKERS=str(workers))
                run = subprocess.run([BINARY, command, "--json"], cwd=self.root, env=env,
                                     text=True, capture_output=True, timeout=15, check=True)
                self.assertEqual(json.loads(run.stdout)["logical_bytes"], 32)
                peak = int(run.stderr.split("peak=")[1].split()[0])
                self.assertLessEqual(peak, workers)
                self.assertGreaterEqual(peak, min(workers, 2, os.cpu_count()))

    def test_release_capacity_after_dominant_branch_starts(self):
        # All lanes are busy when the first child starts. The other lanes
        # finish much sooner and must be able to join its remaining work.
        wide = self.root / "nested"
        wide.mkdir()
        for i in range(70):
            (wide / f"fixture-side-{i}").mkdir()
        for i in range(32):
            child = wide / "dominant" / f"child-{i:02}"
            child.mkdir(parents=True)
            (child / "fixture-wait").write_bytes(b"x" * (i + 1))
        for command in ("scan", "usage"):
            for workers in (2, 4):
                with self.subTest(command=command, workers=workers):
                    env = dict(self.env, REPORT_WORKERS="1", DRIFT_WORKERS=str(workers))
                    run = subprocess.run([BINARY, command, "--json"], cwd=self.root, env=env,
                                         text=True, capture_output=True, timeout=15, check=True)
                    data = json.loads(run.stdout)
                    self.assertEqual(data["logical_bytes"], sum(range(1, 33)))
                    self.assertTrue(data["complete"])
                    peak = int(run.stderr.split("peak=")[1].split()[0])
                    self.assertGreaterEqual(peak, min(2, os.cpu_count()), run.stderr)
                    self.assertLessEqual(peak, workers)

    def test_storage_live_inspection_cannot_preview_or_persist_a_cancelled_scan(self):
        self.slow_tree(200)
        (self.root / "quick").rename(self.root / "Downloads")
        view = self.browser("scan")
        first = view(until="Downloads")
        self.assertIn("Scanning", first)
        self.assertNotIn("p preview", first)
        detail = view(b"p\r", until="Downloads")
        self.assertNotIn("Cleanup preview", detail)
        self.assertIn("read only", detail)
        view(b"q")
        # No file of any name, not only none of the one format it once had.
        self.assertFalse(self.state.exists())

    def test_partial_oracle_across_lanes(self):
        first = test_usage.Usage.populate(self)[0]
        for i in range(12):
            folder = self.root / f"group-{i:02}"
            folder.mkdir()
            os.link(first, folder / "alias")
            subprocess.run(["/bin/cp", "-c", first, folder / "sibling"], check=True)
            (folder / "fixture-cloud").write_bytes(b"ignored")
            (folder / "fixture-mount").mkdir()
            (folder / "fixture-mount" / "excluded").write_bytes(b"ignored")
        oracle = None
        for workers in (1, 2, 4, 8):
            self.env["DRIFT_USAGE_WORKERS"] = str(workers)
            report = json.loads(test_usage.Usage.cli(self, "usage", "--json", status=2))
            self.assertFalse(report["complete"])
            self.assertEqual(len(report["skipped"]), 24)
            self.assertIn("online only", report["skipped"][0])
            self.assertIn("mount boundary", report["skipped"][1])
            self.assertEqual(report["logical_bytes"], 32 * 1024**2 + 13 * first.stat().st_size + 5)
            self.assertEqual(report["allocated_bytes"], (first.stat().st_blocks + (self.root / "a").stat().st_blocks) * 512)
            report.pop("measured")
            if oracle is None:
                oracle = report
            self.assertEqual(report, oracle)
        self.assertFalse(self.state.exists())

    def browser(self, *args):
        from terminal_session import Terminal
        env = self.env.copy()
        probe = env.pop("DYLD_INSERT_LIBRARIES")
        return Terminal(self, env, f"DYLD_INSERT_LIBRARIES={probe}", "DRIFT_USAGE_WORKERS=2",
                        BINARY, *args, cols=136, rows=32)

    def slow_tree(self, count):
        quick = self.root / "quick"
        quick.mkdir()
        (quick / "ready").write_bytes(b"x" * 4096)
        slow = self.root / "slow"
        slow.mkdir()
        for i in range(count):
            (slow / f"fixture-wait-{i}").write_bytes(b"x" * 4096)

    def gated_tree(self):
        # Ten seconds for the steps before the gate opens. After it no file waits.
        self.slow_tree(500)
        gate = self.home / "release-folder"
        self.env["LATE_FOLDER_GATE"] = str(gate)
        return gate

    def test_live_filter_and_late_focus(self):
        gate = self.gated_tree()
        view = self.browser("usage")
        self.assertIn("Scanning", view(until="› quick/"))
        view(b"/", until="Enter done")
        view(b"q", until="/q")
        cleared = view(b"\x1b", until="› quick/")
        self.assertIn("Scanning", cleared)
        self.assertNotIn("Enter done", cleared)
        self.assertNotIn("slow/", cleared)
        gate.touch()
        done = view(until="Recoverable space unknown")
        self.assertLess(done.index("slow/"), done.index("› quick/"))
        view(b"q")

    def test_filtered_metric_refresh_marks_same_name(self):
        self.slow_tree(320)
        marker = self.home / "metric-read"
        self.env["FOCUS_PROBE"] = str(marker)
        # Allocated A,X,B,C becomes logical A,B,C,X. Filtered position 1
        # refers to B in both views, but the old raw index 2 now names C.
        for name, blocks, mib in (("hit-A", 32, 128), ("X", 16, 0),
                                  ("hit-B", 8, 64), ("hit-C", 4, 32)):
            with (self.root / name).open("wb") as f:
                f.write(os.urandom(4096 * blocks))
                if mib:
                    f.truncate(1024**2 * mib)
        view = self.browser("usage")
        first = view(until="5 entries")
        self.assertIn("Scanning", first)
        self.assertLess(first.index("X "), first.index("hit-B"))
        view(b"/hit\rj", until="› hit-B")
        marked = view(b"a ", until="1 selected")
        self.assertTrue(marker.exists())
        self.assertIn("Scanning", marked)
        self.assertNotIn("slow/", marked)
        self.assertIn("›●hit-B", marked)
        self.assertIn("1 selected · 64 MiB logical", marked)
        view(b"q")

    def test_return_during_delivery_marks_same_child(self):
        self.slow_tree(320)
        marker = self.home / "return-read"
        self.env["FOCUS_PROBE"] = str(marker)
        view = self.browser("usage")
        self.assertIn("Scanning", view(until="› quick/"))
        self.assertIn("Scanning", view(b"\r", until="› ready"))
        marked = view(b"\x7f ", until="1 selected")
        self.assertTrue(marker.exists())
        self.assertIn("slow/", marked)
        self.assertIn("›●quick/", marked)
        self.assertIn("1 selected · 4 KiB", marked)
        self.assertIn("› ready", view(b"\r", until="› ready"))
        view(b"q")

    def test_live_early_drill_filter_resize_and_cancel(self):
        self.slow_tree(500)
        view = self.browser("usage")
        first = view(until="› quick/")
        self.assertIn("Scanning · incomplete", first)
        self.assertIn("4 KiB", first)
        self.assertNotIn("slow/", first)
        self.assertIn("Scanning", view(b"\r", until="› ready"))
        self.assertIn("Scanning", view(b"/read", until="/read"))
        self.assertIn("1 selected", view(b"\r ", until="1 selected"))
        self.assertIn("Scanning", view.resize(85, 19, "ready"))
        self.assertIn("Scanning", view(b"\x7f\x7f", until="› quick/"))
        self.assertIn("1 selected", view(b"t", until="Treemap"))
        self.assertIn("Scanning", view(b"t", until="› quick/"))
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_home_early_drill_metric_and_parent_after_late_delivery(self):
        gate = self.gated_tree()
        with (self.root / "sparse").open("wb") as f:
            f.truncate(16 * 1024**2)
        view = self.browser()
        view(until="Analyze")
        self.assertIn("Scanning", view(b"4", until="b browse"))
        # The tree opens while the scan still runs.
        self.assertIn("Scanning", view(b"b", until="quick/"))
        view(b"/quick\r\r", until="› ready")
        self.assertIn("Scanning", view(b"a", until="ALLOCATED     LOGICAL"))
        gate.touch()
        view(until="Recoverable space unknown")
        parent = view(b"\x7f", until="› quick/")
        self.assertLess(parent.index("sparse"), parent.index("slow/"))
        self.assertLess(parent.index("slow/"), parent.index("› quick/"))
        view(b"q", until="Analyze")
        view(b"q")

    def test_late_shared_owner_preserves_focused_name_and_marks(self):
        gate = self.gated_tree()
        os.link(self.root / "quick/ready", self.root / "slow/alias")
        (self.root / "slow").rename(self.root / "earlier")
        view = self.browser("usage")
        self.assertIn("Scanning", view(until="› quick/"))
        self.assertIn("Scanning", view(b" ", until="1 selected"))
        gate.touch()
        done = view(until="Recoverable space unknown")
        self.assertIn("›●quick/", done)
        self.assertIn("1 selected · 4 KiB", done)
        self.assertIn("[shared]", done)
        self.assertIn("1 selected · 4 KiB", view(b"\r", until="ready"))
        view(b"q")

    def test_evicted_mixed_parent_reranks_and_reselects_child(self):
        base = self.root / "one"
        deep = base / "two/three/four/five/six"
        deep.mkdir(parents=True)
        (deep / "small").write_bytes(b"x")
        (base / "large").write_bytes(os.urandom(65536))
        view = self.browser("usage")
        view(until="› one/")
        view(b"\r", until="› large")
        view(b"j" + b"\r" * 5, until="› small")
        parent = view(b"\x7f" * 5, until="› two/")
        self.assertLess(parent.index("large"), parent.index("› two/"))
        view(b"q")

    def test_refuse_changed_pages(self):
        folder = self.root / "folder"
        folder.mkdir()
        leaf = folder / "before"
        leaf.write_bytes(b"original")
        for replace in (False, True):
            view = self.browser("usage")
            view(until="folder/")
            if replace:
                folder.rename(self.home / "old")
                folder.symlink_to(self.home / "old")
            else:
                leaf.write_bytes(b"modified")
            view(b"\r", until="Folder changed or unavailable")
            view(b"q")

    def test_directory_moved_between_branches_is_refused(self):
        # Make the move after the first branch is accounted but before the
        # second branch is enumerated.
        first = self.root / "a"
        first.mkdir()
        (first / "file").write_bytes(b"x")
        (self.root / "fixture-move").mkdir()
        self.env.update(DRIFT_USAGE_WORKERS="1", MOVE_FIXTURE="1")
        out = test_usage.Usage.cli(self, "usage", "--json", status=1)
        self.assertIn("moved or repeated", out)

    def test_navigation_before_first_row_cannot_mask_cancel(self):
        import fcntl
        import pty
        import select
        import struct
        import termios

        (self.root / "old").touch()
        (self.root / "old").unlink()
        self.slow_tree(150)
        (self.root / "quick").rename(self.home / "outside")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))
        mode = termios.tcgetattr(slave)
        env = dict(self.env, DRIFT_USAGE_WORKERS="2", REPORT_WORKERS="1")
        with subprocess.Popen([BINARY, "usage"], env=env, cwd=self.root, stdin=slave,
                              stdout=slave, stderr=subprocess.PIPE, text=True) as proc:
            try:
                data = b""
                while b"q cancel" not in data:
                    self.assertTrue(select.select([master], [], [], 3)[0])
                    data += os.read(master, 8192)
                os.write(master, b"jq")
                self.assertEqual(proc.wait(timeout=1), 130)
                self.assertIn("active=0", proc.stderr.read())
                # Darwin clears PENDIN on the first canonical read.
                os.write(master, b"input\n")
                self.assertTrue(select.select([slave], [], [], 2)[0])
                self.assertEqual(os.read(slave, 64), b"input\n")
                self.assertEqual(mode, termios.tcgetattr(slave))
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_open_component_relative_path_beyond_path_max(self):
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            for i in range(6):
                name = f"level-{i}-" + "x" * 184
                os.mkdir(name, dir_fd=fd)
                child = os.open(name, os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
            os.close(os.open("leaf", os.O_CREAT | os.O_WRONLY, dir_fd=fd))
        finally:
            os.close(fd)
        view = self.browser("usage")
        view(until="level-0")
        view(b"\r" * 6, until="› leaf")
        view(b"q")

    def test_wide_listing_and_depth_limit(self):
        for i in range(1200):
            (self.root / f"wide-{i}").touch()
        path = self.root / ("d/" * 97)
        path.mkdir(parents=True)
        (path / "too-deep").write_bytes(b"excluded")
        result = json.loads(test_usage.Usage.cli(self, "usage", "--json", status=2))
        self.assertEqual(len(result["entries"]), 1201)
        self.assertIn("depth limit", result["skipped"][0])
        self.assertEqual(result["logical_bytes"], 0)
        view = self.browser("usage")
        view(until="Partial")
        screen = view(b"/wide-1199\r", until="› wide-1199")
        self.assertNotIn("wide-1198", screen)
        view(b"q")

    def test_one_lane_foreground_read_and_burst_cancel(self):
        import fcntl
        import pty
        import select
        import struct
        import termios
        import time
        from benchmark_usage import Screen

        self.slow_tree(125)
        (self.root / "quick/fixture-wait").touch()
        env = dict(self.env, REPORT_WORKERS="1", DRIFT_USAGE_WORKERS="1")
        for burst in (True, False):
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 140, 0, 0))
            screen = Screen()

            def wait_for(row):
                end = time.monotonic() + 4
                while time.monotonic() < end:
                    self.assertTrue(select.select([master], [], [], 3)[0])
                    for frame in screen.frames(os.read(master, 8192), "drift"):
                        if row in frame and "Scanning" in frame:
                            return
                self.fail(f"missing {row} before completion")

            with subprocess.Popen([BINARY, "usage"], cwd=self.root, env=env, stdin=slave, stdout=slave,
                                  stderr=subprocess.PIPE, text=True) as proc:
                try:
                    wait_for("› quick/")
                    if burst:
                        os.write(master, b"\rq")
                    else:
                        os.write(master, b"/quick\r\r")
                        wait_for("› ready")
                        os.write(master, b"q")
                    self.assertEqual(proc.wait(timeout=1), 130)
                    self.assertIn("peak=1 active=0", proc.stderr.read())
                finally:
                    if proc.poll() is None:
                        proc.kill()

    def test_stale_evicted_parent_returns_to_ranked_root(self):
        base = self.root / "one"
        deep = base / "two/three/four/five/six"
        deep.mkdir(parents=True)
        (deep / "payload").write_bytes(os.urandom(65536))
        with (self.root / "sparse").open("wb") as file:
            file.truncate(16 * 1024**2)
        view = self.browser("usage")
        view(until="› one/")
        view(b"\r" * 6, until="› payload")
        view(b"a", until="ALLOCATED     LOGICAL")
        (base / "changed").touch()
        view(b"\x7f" * 5, until="Folder changed or unavailable")
        root = view(b"\r", until="› sparse")
        self.assertLess(root.index("› sparse"), root.index("one/"))
        view(b"q")

    def test_cancelled_or_failed_switch_keeps_selection(self):
        self.env.pop("DRIFT_ROOT")
        other = self.home / "second"
        other.mkdir()
        for i in range(80):
            (other / f"fixture-wait-{i}").write_bytes(b"x")
        downloads = self.root / "Downloads"
        downloads.mkdir()
        (downloads / "keep.txt").write_text("fixture")
        for location in (self.root, other):
            subprocess.run([BINARY, "settings", "--add", location], env=self.env, check=True,
                           capture_output=True, timeout=5)
        view = self.browser("review")
        view(until="Choose a location")
        view(b"\r", until="Scan complete")
        view(b"\r", until="keep.txt")
        view(b" ", until="1 selected")
        view(b"l", until="Choose a location")
        view(b"j\r", until="Scanning")
        self.assertIn("keep.txt", view(b"q", until="1 selected"))
        other.rename(self.home / "moved")
        view(b"l", until="Choose a location")
        view(b"j\r", until="Previous selection retained")
        self.assertIn("Marked", view(b"\r", until="1 selected"))
        view(b" ", until="0 selected")
        view(b"q")
        self.assertFalse(self.state.exists())
