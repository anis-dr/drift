"""Real worker and terminal observations on a disposable directory tree."""

import json
import os
import subprocess
import unittest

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

static _Atomic int active, peak;
static int probe(int fd, const char *name, struct stat *s, int flags) {
    int rc = fstatat(fd, name, s, flags);
    if (rc || strncmp(name, "fixture-", 8)) return rc;
    if (getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD) != 1 ||
        !(flags & AT_SYMLINK_NOFOLLOW)) abort();
    if (!strcmp(name, "fixture-mount")) ++s->st_dev;
    if (!strcmp(name, "fixture-cloud")) s->st_flags |= SF_DATALESS;
    if (!strncmp(name, "fixture-wait", 12)) {
        int n = ++active, old = peak;
        while (old < n && !atomic_compare_exchange_weak(&peak, &old, n)) {}
        usleep(20000);
        --active;
    }
    return rc;
}
__attribute__((destructor)) static void report(void) {
    if (getenv("REPORT_WORKERS")) fprintf(stderr, "peak=%d active=%d\n", peak, active);
}
__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hook = { (void *)probe, (void *)fstatat };
"""


class UsageWorkers(unittest.TestCase):
    def setUp(self):
        test_usage.Usage.setUp(self)
        lib = self.home / "worker.dylib"
        build = os.environ.copy()
        if not build.get("SDKROOT") and os.path.exists("/Library/Developer/CommandLineTools/usr/bin/clang"):
            build.setdefault("DEVELOPER_DIR", "/Library/Developer/CommandLineTools")
        subprocess.run(["/usr/bin/clang", "-dynamiclib", "-include", "fcntl.h", "-x", "c", "-", "-o", lib],
                       input=PROBE, env=build, text=True, check=True, timeout=30)
        self.env["DYLD_INSERT_LIBRARIES"] = str(lib)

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
