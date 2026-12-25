"""Budgets for the work and the memory of a scan by the release binary.

Wall time says little on a busy Mac, so it is only reported. The CPU time of
Drift is divided by that of a plain walk over the same files, which runs in
turn with it on the same machine. It is compared for one worker and for two.
Without a fixed number Drift takes four workers, or two on a very busy Mac.
Four end sooner and cost more CPU time, so that figure is only reported too. Peak
memory is compared as it is. The lowest of several runs counts, since other
programs can only add to it. Every run also has to report the right sizes, or
it does not count at all.

  python3 tests/test_performance.py            measure, print and compare"""
import atexit
import functools
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import benchmark_scale as bench
from test_cli import BINARY

MIB = 2**20
SMALL, LARGE = 30000, 90000
TRIALS = 5
# VERIFICATION.md has the figures behind these and explains the margins.
BUDGETS = {"1": dict(work=1.5, memory=16 * MIB), "2": dict(work=1.5, memory=16 * MIB), "usual": dict(memory=24 * MIB)}
GROWTH = dict(work=5.0, memory=6 * MIB)


class Trees:
    """Two generated trees of one shape, and a plain walk to compare with."""

    def __init__(self, folder, sizes):
        self.folder = Path(folder)
        self.walk = bench.generator(folder)
        self.runs = 0
        self.trees = {}
        for entries in sizes:
            root = self.folder / f"sample-{entries}"
            root.mkdir(mode=0o700)
            self.trees[entries] = root, dict(bench.bulk(root, "skew", entries, True), kind="skew")

    def plain(self, entries):
        root, _ = self.trees[entries]
        with subprocess.Popen([self.walk, "verify"], cwd=root, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as proc:
            proc.stdin.write(bench.requests(bench.batches("skew", entries)).encode())
            proc.stdin.close()
            _, status, used = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
        if proc.returncode:
            raise ValueError("the plain walk failed")
        return used.ru_utime + used.ru_stime

    def drift(self, entries, mode, workers, extra=()):
        root, tree = self.trees[entries]
        self.runs += 1
        home = self.folder / f"home-{self.runs}"
        home.mkdir()
        more = [f"{key}={value}" for key, value in dict(extra).items()]
        if workers != "usual":
            more.append(f"DRIFT_USAGE_WORKERS={workers}")
        run = dict(mode=mode, variant="drift")
        # This raises for any wrong or missing size.
        bench.measure(["/usr/bin/env", *more, BINARY, mode.removesuffix("-json"), "--json"], home, root, tree, 60, run, bytearray())
        return run


def figures(trees, mode, workers, trials=TRIALS, extra=()):
    """The lowest of all trials for each size. The walks take turns."""
    found = {}
    for entries in trees.trees:
        plain, runs = [], []
        for _ in range(trials):
            plain.append(trees.plain(entries))
            runs.append(trees.drift(entries, mode, workers, extra))
        cpu = min(run["cpu_s"] for run in runs)
        found[entries] = dict(cpu=cpu, work=cpu / min(plain), memory=min(run["peak_rss_bytes"] for run in runs), seconds=min(run["exit_s"] for run in runs))
    return found


def complaints(found, workers):
    """Every budget that these figures break, by name."""
    broken = {name for row in found.values() for name, most in BUDGETS[workers].items() if row[name] > most}
    if len(found) > 1:
        small, large = found[min(found)], found[max(found)]
        if "work" in BUDGETS[workers] and large["cpu"] > small["cpu"] * GROWTH["work"]:
            broken.add("growth of work")
        if large["memory"] > small["memory"] + GROWTH["memory"]:
            broken.add("growth of memory")
    return broken


def table(name, workers, found):
    return "\n".join(f"{name:28} {workers:>5} workers {entries:>7} entries {row['cpu'] * 1000:7.0f} ms CPU {row['work']:6.2f} x plain walk "
                     f"{row['memory'] / MIB:6.1f} MiB {row['seconds'] * 1000:6.0f} ms" for entries, row in found.items())


@functools.cache
def fixture():
    """The trees and the library, once for this process. No case writes to them."""
    temporary = tempfile.TemporaryDirectory(prefix="drift-speed-", dir=bench.TMP)
    atexit.register(temporary.cleanup)
    library = f"{temporary.name}/slower.dylib"
    subprocess.run(["/usr/bin/xcrun", "--sdk", "macosx", "clang", "-O2", "-Wall", "-Wextra", "-Werror", "-dynamiclib",
                    Path(__file__).with_name("slower.c"), "-o", library], check=True, timeout=60)
    return Trees(temporary.name, (SMALL, LARGE)), library


def prepare():
    fixture()


class Performance(unittest.TestCase):
    def setUp(self):
        self.trees, self.library = fixture()

    def figures(self, name, mode, workers, **more):
        found = figures(self.trees, mode, workers, **more)
        print("\n" + table(name, workers, found), end=" ", file=sys.stderr, flush=True)
        return found

    def slower(self, mistake):
        return dict(DYLD_INSERT_LIBRARIES=self.library, SLOWER=mistake)

    def test_a_scan_stays_within_its_work_and_memory(self):
        for mode in ("usage-json", "scan-json"):
            for workers in BUDGETS:
                with self.subTest(mode=mode, workers=workers):
                    found = self.figures(mode, mode, workers)
                    self.assertEqual(complaints(found, workers), set(), "\n" + table(mode, workers, found))

    def test_the_budgets_notice_each_kind_of_mistake(self):
        for mistake, broken in (("work", {"work"}), ("growth", {"work", "growth of work"}), ("memory", {"memory", "growth of memory"}), ("", set())):
            for workers, budget in BUDGETS.items():
                # The usual workers have no budget for work, so none can break.
                if "work" in broken and "work" not in budget:
                    continue
                with self.subTest(mistake or "none, with the same library", workers=workers):
                    found = self.figures(mistake or "no mistake", "usage-json", workers, trials=3, extra=self.slower(mistake))
                    self.assertEqual(complaints(found, workers), broken, "\n" + table(mistake, workers, found))

    def test_a_scan_that_leaves_something_out_does_not_count(self):
        for mode in ("usage-json", "scan-json"):
            for workers in BUDGETS:
                with self.subTest(mode, workers=workers), self.assertRaisesRegex(ValueError, "incorrect|wrong"):
                    self.trees.drift(SMALL, mode, workers, self.slower("missing"))


if __name__ == "__main__":
    unittest.main()
