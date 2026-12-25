"""Compare real bulk and scalar usage walks, including interrupted enumeration."""

import json
import os
import subprocess
import unittest

from test_cli import BINARY
import test_usage


# Test-only interposition. Observe which entries fall back and force a failure
# after the first batch, when resuming on the old cursor would lose names.
PROBE = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

#pragma pack(push, 4)
struct header {
    uint32_t length;
    attribute_set_t fields;
    uint32_t error;
    attrreference_t name;
    dev_t device;
    fsobj_type_t type;
    struct timespec created, modified, changed;
    uint32_t mode, flags;
};
#pragma pack(pop)

static _Atomic int calls, file_stats;
static int bulk(int fd, void *q, void *buf, size_t size, uint64_t options) {
    if (getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD) != 1) abort();
    const char *mode = getenv("TEST_BULK");
    if (++calls == 2 && !strcmp(mode, "interrupt")) { errno = EIO; return -1; }
    int count = getattrlistbulk(fd, q, buf, size, options);
    char *at = buf;
    for (int i = 0; i < count; ++i) {
        struct header *h = (struct header *)at;
        char *name = (char *)&h->name + h->name.attr_dataoffset;
        if (!strcmp(mode, "invalid")) { h->name.attr_dataoffset = -1; break; }
        if (!strcmp(name, "cloud")) h->flags |= SF_DATALESS;
        if (!strcmp(name, "other-device")) ++h->device;
        if (!strcmp(name, "probe-stat")) h->fields.commonattr &= ~ATTR_CMN_FLAGS;
        if (!strcmp(name, "probe-undated")) h->fields.commonattr &= ~ATTR_CMN_CRTIME;
        if (!strcmp(name, "probe-clone")) h->fields.forkattr &= ~ATTR_CMNEXT_CLONEID;
        if (!strcmp(name, "probe-error")) h->error = EACCES;
        at += h->length;
    }
    return count;
}

static int lookup(int fd, const char *name, struct stat *st, int flags) {
    if (!strncmp(name, "item-", 5)) ++file_stats;
    if (!strncmp(name, "probe-", 6)) {
        if (!(flags & AT_SYMLINK_NOFOLLOW)) abort();
        fprintf(stderr, "stat %s\n", name);
        if (!strcmp(name, "probe-error")) { errno = EACCES; return -1; }
    }
    int rc = fstatat(fd, name, st, flags);
    if (!rc && !strcmp(name, "wide") && !strcmp(getenv("TEST_BULK"), "underestimate")) st->st_size = 0;
    if (!rc && !strcmp(name, "cloud")) st->st_flags |= SF_DATALESS;
    if (!rc && !strcmp(name, "other-device")) ++st->st_dev;
    return rc;
}

static int clone_lookup(int fd, const char *name, void *q, void *buf, size_t size, unsigned long options) {
    if (!strncmp(name, "probe-", 6)) fprintf(stderr, "clone %s\n", name);
    return getattrlistat(fd, name, q, buf, size, options);
}

__attribute__((destructor)) static void report(void) { fprintf(stderr, "bulk %d\nstat-count %d\n", calls, file_stats); }
__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hooks[] = {
    {(void *)bulk, (void *)getattrlistbulk}, {(void *)lookup, (void *)fstatat},
    {(void *)clone_lookup, (void *)getattrlistat}
};
"""


class BulkUsage(unittest.TestCase):
    def setUp(self):
        test_usage.Usage.setUp(self)
        lib = self.home / "bulk.dylib"
        build = os.environ.copy()
        if not build.get("SDKROOT") and os.path.exists("/Library/Developer/CommandLineTools/usr/bin/clang"):
            build.setdefault("DEVELOPER_DIR", "/Library/Developer/CommandLineTools")
        subprocess.run(["/usr/bin/clang", "-dynamiclib", "-x", "c", "-", "-o", lib],
                       input=PROBE, env=build, text=True, check=True, timeout=30)
        self.env.update(DYLD_INSERT_LIBRARIES=str(lib), DRIFT_USAGE_WORKERS="1")

    def report(self, mode, status=0, command="usage"):
        env = dict(self.env, TEST_BULK=mode, DRIFT_METADATA="stat" if mode == "scalar" else "bulk")
        result = subprocess.run([BINARY, command, "--json"], cwd=self.root, env=env,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result)
        report = json.loads(result.stdout)
        report.pop("measured" if command == "usage" else "timestamp")
        return report, result.stderr.splitlines()

    def test_apfs_and_per_entry_fallback(self):
        source = test_usage.Usage.populate(self)[0]
        subprocess.run(["/bin/cp", "-c", source, self.root / "probe-full"], check=True)
        with open(str(source) + "/..namedfork/rsrc", "wb") as fork:
            fork.write(b"unshared")
        for name in ("probe-stat", "probe-clone", "probe-error", "cloud", "other-device"):
            (self.root / name).write_bytes(b"x")
        scalar, before = self.report("scalar", 2)
        self.assertIn("bulk 0", before)
        self.assertIn("stat probe-full", before)
        self.assertIn("clone probe-full", before)
        bulk, after = self.report("bulk", 2)
        self.assertEqual(bulk, scalar)
        self.assertEqual(len(bulk["skipped"]), 3)
        self.assertIn("cloud (online only)", bulk["skipped"])
        self.assertIn("other-device (mount boundary)", bulk["skipped"])
        self.assertNotIn("bulk 0", after)
        self.assertCountEqual([line for line in after if "probe-" in line],
                              ["stat probe-stat", "clone probe-stat", "clone probe-clone", "stat probe-error"])

    def test_a_file_system_without_creation_times_keeps_the_bulk_sizes(self):
        for name in ("probe-undated", "dated"):
            (self.root / name).write_bytes(b"x" * 5000)
        env = dict(self.env, TEST_BULK="bulk", DRIFT_METADATA="bulk")
        run = subprocess.run([BINARY, "analyze", "--created", "24h", "--json"], cwd=self.root, env=env,
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run)
        report = json.loads(run.stdout)
        # The time that macOS did not vouch for is never used, and the size
        # still comes from the bulk read.
        self.assertEqual(report["filter"]["undated_files"], 1)
        self.assertEqual(report["logical_bytes"], 5000)
        self.assertNotIn("stat probe-undated", run.stderr.splitlines())

    def test_partial_batch_and_invalid_name_restart_on_an_untouched_cursor(self):
        for i in range(150):
            (self.root / f"probe-{i}").write_bytes(b"x")
        scalar, before = self.report("scalar")
        self.assertEqual(scalar["logical_bytes"], 150)
        for mode, calls in (("interrupt", 2), ("invalid", 1)):
            report, after = self.report(mode)
            self.assertEqual(report, scalar)
            self.assertIn(f"bulk {calls}", after)
            self.assertCountEqual([s for s in after if "probe-" in s], [s for s in before if "probe-" in s])

    def test_observation_limit_preserves_complete_names_and_sizes(self):
        # Exercise the real cap, including a directory whose length hint is
        # too small. The unretained suffix still needs no-follow lookups.
        folder = self.root / "wide"
        folder.mkdir()
        cap = 65536
        for i in range(cap - 1):
            (folder / f"item-{i:05}").touch()
        for n in (cap - 1, cap, cap + 1):
            if n >= cap:
                (folder / f"item-{n-1:05}").write_bytes(b"added")
            for command in ("usage", "scan"):
                with self.subTest(n=n, command=command):
                    scalar, _ = self.report("scalar", command=command)
                    self.assertTrue(scalar["complete"])
                    self.assertEqual(scalar["logical_bytes"], (n - cap + 1) * 5)
                    bulk, observed = self.report("bulk", command=command)
                    self.assertEqual(bulk, scalar)
                    self.assertIn(f"stat-count {n if n > cap else 0}", observed)
                    if n > cap:
                        mixed, observed = self.report("underestimate", command=command)
                        self.assertEqual(mixed, scalar)
                        self.assertIn("stat-count 1", observed)
