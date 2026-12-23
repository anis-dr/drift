"""Files that open after the last look at the running programs, on disposable data."""
import json
import os
import subprocess
import unittest

from machine import Session
from test_cli import BINARY
import test_permanent
import test_storage
import test_sweep

# A program opens the file at the last possible moment: after every check that
# Drift makes and right before it claims the name. An older macOS is one whose
# unlinkat does not know the refusal. Nothing here depends on timing.
PROBE = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static int claim(int from, const char *name, int to, const char *target, unsigned flags) {
    if (!strncmp(name,"late",4) && getenv("OPEN_LATE") && openat(from,name,O_RDONLY|O_CLOEXEC) < 0) abort();
    return renameatx_np(from,name,to,target,flags);
}
static int gone(int parent, const char *name, int flags) {
    if (getenv("OLD_KERNEL") && (flags & AT_NODELETEBUSY)) { errno = EINVAL; return -1; }
    return unlinkat(parent,name,flags);
}
__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hooks[] = {
    { (void *)claim, (void *)renameatx_np }, { (void *)gone, (void *)unlinkat }
};
"""


def install(test):
    lib = test.home / "late.dylib"
    build = os.environ.copy()
    if not build.get("SDKROOT") and os.path.exists("/Library/Developer/CommandLineTools/usr/bin/clang"):
        build.setdefault("DEVELOPER_DIR", "/Library/Developer/CommandLineTools")
    subprocess.run(["/usr/bin/clang", "-dynamiclib", "-x", "c", "-", "-o", lib],
                   input=PROBE, env=build, text=True, check=True, timeout=30)
    test.env["DYLD_INSERT_LIBRARIES"] = str(lib)


class BusyClean(unittest.TestCase):
    journal = test_sweep.Sweep.journal

    def setUp(self):
        test_sweep.Sweep.setUp(self)
        install(self)

    def sweep(self, **world):
        first = [self.mac.file(f"{test_sweep.CACHE}/one/{name}", 9000) for name in ("a", "late", "z")]
        other = self.mac.file(f"{test_sweep.CACHE}/two/data", 9000)
        view = Session(self, dict(self.env, **world), BINARY, "clean")
        view.expect(test_sweep.ASK, b"yes\r")
        return view, view.finish(), first, other

    def test_a_file_that_opens_after_every_check_stays(self):
        for world, code in (({"OPEN_LATE": "1"}, 2), ({}, 0)):
            view, status, first, other = self.sweep(**world)
            self.assertEqual(status, code, view.text)
            self.assertFalse(first[0].exists() or other.parent.exists())
            row = self.journal()[-1]
            if world:
                # Its own name and contents, and nothing after it was tried.
                self.assertEqual(sorted(p.name for p in first[0].parent.iterdir()), ["late", "z"])
                self.assertEqual(first[1].stat().st_size, 9000)
                self.assertIn("in use", view.text)
                self.assertEqual((row["state"], row["partial"], row["unconfirmed"]), ("partial", 1, 0))
            else:
                self.assertFalse(first[0].parent.exists())
                self.assertEqual(row["state"], "deleted")

    def test_nothing_goes_when_macos_cannot_refuse_open_files(self):
        view, status, first, other = self.sweep(OLD_KERNEL="1")
        self.assertEqual(status, 2, view.text)
        self.assertTrue(all(path.exists() for path in (*first, other)))
        self.assertEqual(len(list(first[0].parent.iterdir())), 3)
        self.assertIn("could not check open files", view.text)
        self.assertEqual(self.journal()[-1]["completed_entries"], 0)


class BusyItem(unittest.TestCase):
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory
    confirm = test_permanent.Permanent.confirm

    def setUp(self):
        test_storage.Storage.setUp(self)
        # Only Drift loads the library. Apple's own tools refuse it where
        # system protection is off, as on the CI machines.
        self.plain = dict(self.env)
        install(self)

    def test_every_reviewed_kind_keeps_a_file_that_opens_after_every_check(self):
        env = self.env
        for world, code in (({"OPEN_LATE": "1"}, 1), ({"OLD_KERNEL": "1"}, 1), ({}, 0)):
            self.env = dict(env, **world)
            alone, keeper = self.make("Downloads/late.mov"), self.make("Downloads/copy.mov")
            pair = self.make("Downloads/pair/late.mov")
            alone.write_text("only copy")
            for path in (keeper, pair):
                path.write_text("same")
            cache = self.make("app/.pytest_cache/CACHEDIR.TAG")
            cache.write_text("tag")
            inside = self.make("app/.pytest_cache/late")
            inside.write_text("fixture")
            self.make("app/.gitignore").write_text(".pytest_cache/\n")
            subprocess.run(["/usr/bin/git", "init", "-q", self.root / "app"], check=True, env=self.plain)
            self.inventory()
            for target, file, kind, extra, text in (
                    ("Downloads/late.mov", alone, "personal", (), "only copy"),
                    ("Downloads/pair/late.mov", pair, "duplicate", ("--keep", "Downloads/copy.mov"), "same"),
                    ("app/.pytest_cache", inside, "project", (), "fixture")):
                # The marker of the project cache goes first.
                early = kind == "project" and "OPEN_LATE" in world
                self.assertEqual(self.confirm(target, kind, *extra), 2 if early else code, (kind, world))
                row = json.loads(self.cli("receipts", "--json"))[-1]
                self.assertEqual(file.exists(), bool(world))
                if world:
                    self.assertEqual(file.read_text(), text)
                    self.assertEqual(row["state"], "partial" if early else "failed")
                    self.assertTrue(row["reason"].endswith("in use" if "OPEN_LATE" in world else "could not check open files"), row)
                else:
                    self.assertEqual(row["state"], "deleted")
                self.assertFalse(list(self.root.rglob("Drift-review-*")))
            self.assertEqual(keeper.read_text(), "same")
