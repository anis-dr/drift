"""What Analyze says about growth between two scans of disposable folders.

Each case is a whole situation: scan, change something, scan again. The sizes
to expect come from the files themselves, never from an earlier answer."""

import errno
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest

from edges import Edges, rule
from libraries import library
from machine import Session
from terminal_session import Terminal
from test_cli import BINARY, MIB

# What the volume says about its files, and files that get a number which another
# one had. macOS cannot be made to do either, so this library answers for it.
# Drift itself has no switch for tests.
VOLUME = r"""
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/stat.h>
#include <unistd.h>

// Says has two digits, each with PERSISTENTOBJECTIDS as 1, PATH_FROM_ID as 2
// and 64BIT_OBJECT_IDS as 4: which are valid, and which the volume has.
static uint32_t facts(uint32_t real, int digit) {
    const uint32_t all[] = {VOL_CAP_FMT_PERSISTENTOBJECTIDS, VOL_CAP_FMT_PATH_FROM_ID, VOL_CAP_FMT_64BIT_OBJECT_IDS};
    for (int i = 0; i < 3; ++i) real = (digit - '0') & 1 << i ? real | all[i] : real & ~all[i];
    return real;
}
static int volume(const char *path, void *query, void *data, size_t size, unsigned int options) {
    int rc = getattrlist(path, query, data, size, options);
    const char *says = getenv("VOLUME_SAYS");
    if (rc || !says || ((struct attrlist *)query)->volattr != (ATTR_VOL_INFO | ATTR_VOL_CAPABILITIES | ATTR_VOL_UUID)) return rc;
    vol_capabilities_attr_t can;
    memcpy(&can, (char *)data + 4, sizeof can);
    can.valid[VOL_CAPABILITIES_FORMAT] = facts(can.valid[VOL_CAPABILITIES_FORMAT], says[0]);
    can.capabilities[VOL_CAPABILITIES_FORMAT] = facts(can.capabilities[VOL_CAPABILITIES_FORMAT], says[1]);
    memcpy((char *)data + 4, &can, sizeof can);
    return rc;
}
// Every folder "sample" has one number, and every film another one.
static int numbered(const char *path, struct stat *st, int rc) {
    const char *name = strrchr(path, '/') ? strrchr(path, '/') + 1 : path;
    if (rc || !getenv("REUSE_NUMBERS")) return rc;
    if (!strcmp(name, "sample")) st->st_ino = 900000000001;
    if (strstr(name, ".mov")) st->st_ino = 900000000002;
    return rc;
}
static int link_stat(const char *path, struct stat *st) { return numbered(path, st, lstat(path, st)); }
static int entry_stat(int fd, const char *name, struct stat *st, int flags) { return numbered(name, st, fstatat(fd, name, st, flags)); }
__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hooks[] = {
    {(void *)volume, (void *)getattrlist}, {(void *)link_stat, (void *)lstat}, {(void *)entry_stat, (void *)fstatat}
};
"""
OBJECTS = "Work/tools/blood/scratch/arch/.blood/objs"


class History(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "sample"
        self.root.mkdir()
        self.state = self.base / "state"
        self.env = dict(os.environ, HOME=str(self.base), DRIFT_ROOT=str(self.root),
                        DRIFT_STATE_DIR=str(self.state), TERM="xterm", NO_COLOR="1")

    def file(self, name, size=4096):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        return path

    def run_analyze(self, *args, status=0, env=None):
        result = subprocess.run([BINARY, "analyze", *map(str, args)], cwd=self.root, env=env or self.env,
                                text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, status, result)
        return result

    def report(self, *args, status=0, env=None):
        return json.loads(self.run_analyze("--json", *args, status=status, env=env).stdout)

    def changes(self, report):
        return {row["path"]: row for row in report["growth"]["changes"]}

    def allocated(self, folder="."):
        return sum(p.stat().st_blocks * 512 for p in (self.root / folder).rglob("*") if p.is_file())

    def saved(self):
        folder = self.state / "history"
        return sorted(p.name for p in folder.iterdir() if p.name.startswith("scan-")) if folder.exists() else []

    def home(self):
        self.file("Movies/Summer edit/Proxies/first.mov", 6 * MIB)
        self.file("Movies/Summer edit/Proxies/second.mov", 5 * MIB)
        self.file("Downloads/old.zip", 3 * MIB)
        for i in range(200):
            self.file(f"{OBJECTS}/{i % 64:02x}/{i}.o", 8192)

    def adds_up(self, report):
        """Rows and the rest are the difference, whatever the depth."""
        growth = report["growth"]
        total = growth["now"]["allocated_bytes"] - growth["before"]["allocated_bytes"]
        self.assertEqual(growth["net_bytes"], total)
        self.assertEqual(growth["increases_bytes"] - growth["decreases_bytes"], total)
        self.assertEqual(sum(row["change_bytes"] for row in growth["changes"]) + growth["other"]["change_bytes"], total)
        return growth

    def test_a_build_that_grew_is_named_where_it_is(self):
        """Thousands of small new files far down, a deleted download, and a
        renamed project that did not grow at all."""
        self.home()
        first = self.report("--growth", status=2)
        self.assertEqual((first["growth"]["reference"], first["growth"]["changes"], first["growth"]["elapsed_seconds"]), (None, [], None))
        self.assertIn("No earlier scan", first["growth"]["reason"])
        self.assertRegex(first["history"]["saved"], r"^\d{8}-\d{6}$")
        before = self.allocated()
        for i in range(2000):
            self.file(f"{OBJECTS}/{i % 64:02x}/new{i}.o", 8192)
        (self.root / "Downloads/old.zip").unlink()
        (self.root / "Movies/Summer edit").rename(self.root / "Movies/Winter edit")
        report = self.report("--growth")
        growth = self.adds_up(report)
        self.assertEqual((growth["before"]["allocated_bytes"], growth["now"]["allocated_bytes"]), (before, self.allocated()))
        self.assertEqual((growth["increases_bytes"], growth["decreases_bytes"]), (2000 * 8192, 3 * MIB))
        self.assertEqual(growth["reference"]["id"], first["history"]["saved"])
        rows = self.changes(report)
        self.assertEqual({name: (row["change"], row["change_bytes"]) for name, row in rows.items()},
                         {OBJECTS: ("grew", 2000 * 8192), "Downloads/old.zip": ("gone", -3 * MIB)})
        # A higher level gives the same bytes to the folder at that level.
        top = self.changes(self.report("--compare", first["history"]["saved"], "--depth", 1))
        self.assertEqual({name: row["change_bytes"] for name, row in top.items()}, {"Work": 2000 * 8192, "Downloads": -3 * MIB})
        only = self.adds_up(self.report("--compare", first["history"]["saved"], "--top", 1))
        self.assertEqual((len(only["changes"]), only["other"]["change_bytes"]), (1, -3 * MIB))
        text = self.run_analyze("--compare", first["history"]["saved"]).stdout
        self.assertRegex(text, rf"\+15\.6 MiB +1\.6 MiB +17\.2 MiB +{re.escape(OBJECTS)}/\n")
        self.assertRegex(text, r"-3 MiB +3 MiB +— +Downloads/old\.zip  \[gone\]\n")
        self.assertNotIn("Winter", text)

    def test_growth_says_which_project_grew(self):
        self.file("Work/engine/Cargo.toml").write_text("[package]\n")
        self.file("Work/engine/target/debug/old", 2 * MIB)
        name = self.report()["history"]["saved"]
        self.file("Work/engine/target/debug/engine", 4 * MIB)
        (self.root / "Work/engine/target/debug/old").unlink()
        rows = self.changes(self.report("--compare", name, "--no-history"))
        # What is gone was in the same project.
        self.assertEqual({path: (row["change"], row["context"]["path"], row["context"]["name"], row["context"]["part"]) for path, row in rows.items()},
                         {f"Work/engine/target/debug/{file}": (change, "Work/engine", "Rust project", "build output") for file, change in (("engine", "new"), ("old", "gone"))})
        text = self.run_analyze("--compare", name, "--no-history").stdout
        self.assertIn("Work/engine/target/debug/engine  [new]  [Build output in Rust project]\n", text)

    def test_every_way_to_scan_compares_the_same(self):
        self.home()
        os.link(self.root / "Movies/Summer edit/Proxies/first.mov", self.root / "Downloads/alias.mov")
        name = self.report()["history"]["saved"]
        self.file("Work/more.bin", 2 * MIB)
        (self.root / "Movies/Summer edit/Proxies/second.mov").write_bytes(b"x" * MIB)
        seen = set()
        for workers in (1, 2, 4, 8):
            for mode in ("bulk", "stat"):
                growth = self.adds_up(self.report("--compare", name, "--no-history", env=dict(self.env, DRIFT_USAGE_WORKERS=str(workers), DRIFT_METADATA=mode)))
                growth.pop("elapsed_seconds")
                seen.add(json.dumps(growth))
        self.assertEqual(len(seen), 1)
        self.assertEqual({r["path"]: r["change_bytes"] for r in json.loads(seen.pop())["changes"]},
                         {"Work/more.bin": 2 * MIB, "Movies/Summer edit/Proxies/second.mov": -4 * MIB})

    def test_what_one_scan_could_not_read_is_never_called_gone_or_new(self):
        self.home()
        closed = self.root / "Movies"
        self.addCleanup(closed.chmod, 0o700)
        whole = self.report()["history"]["saved"]
        closed.chmod(0)
        self.file("Work/more.bin", 2 * MIB)
        report = self.report("--growth", status=2)
        growth = self.adds_up(report)
        self.assertEqual({name: row["change_bytes"] for name, row in self.changes(report).items()}, {"Work/more.bin": 2 * MIB})
        self.assertEqual(growth["decreases_bytes"], 0)
        self.assertEqual(growth["not_compared"], [{"path": "Movies", "read_before": True, "read_now": False}])
        self.assertIn("Not compared · Movies · not readable now", self.run_analyze("--compare", whole, "--no-history", status=2).stdout)
        self.assertIn("Not compared · Movies · not readable in either scan", self.run_analyze("--growth", "--no-history", status=2).stdout)
        partial = report["history"]["saved"]
        closed.chmod(0o700)
        report = self.report("--compare", partial)
        self.assertEqual((self.changes(report), report["growth"]["increases_bytes"]), ({}, 0))
        self.assertEqual(report["growth"]["not_compared"][0], {"path": "Movies", "read_before": False, "read_now": True})
        self.assertEqual(list(self.changes(self.report("--compare", whole))), ["Work/more.bin"])

    def test_only_a_finished_analyze_scan_is_saved_and_nothing_else_is_touched(self):
        self.home()
        before = {p: (p.stat().st_mtime_ns, p.stat().st_ctime_ns, p.stat().st_ino) for p in self.root.rglob("*")}
        report = self.report("--no-history")
        self.assertEqual((report["history"]["saved"], report["history"]["earlier"]), (None, []))
        self.assertIsNone(report["growth"])
        self.run_analyze("--history")
        self.assertFalse(self.state.exists())
        # A filter only changes what is shown. The whole scan is saved.
        self.report("--created", "1h", "--depth", 1, "--top", 1, "--root", self.root)
        rows = self.report("--history")["scans"]
        self.assertEqual([(row["allocated_bytes"], row["files"], row["unread"]) for row in rows], [(self.allocated(), 203, 0)])
        self.assertEqual(self.changes(self.report("--growth")), {})
        subprocess.run([BINARY, "usage", str(self.root), "--json"], env=self.env, check=True, capture_output=True, timeout=60)
        self.assertEqual(len(self.saved()), 2)
        self.assertEqual({p: (p.stat().st_mtime_ns, p.stat().st_ctime_ns, p.stat().st_ino) for p in self.root.rglob("*")}, before)
        self.assertEqual((self.state / "history").stat().st_mode & 0o777, 0o700)
        self.assertEqual([p.name for p in self.state.iterdir()], ["history"])

    def test_history_in_the_scanned_folder_is_not_growth(self):
        self.home()
        env = dict(self.env, DRIFT_STATE_DIR=str(self.root / "Library/state"))
        self.report(env=env)
        for _ in range(3):
            report = self.report("--growth", env=env)
            self.assertEqual((self.changes(report), report["growth"]["net_bytes"]), ({}, 0))

    def test_each_folder_has_its_own_history(self):
        self.home()
        self.report()
        inner = self.report("--growth", "--root", self.root / "Movies", status=2)
        self.assertIn("No earlier scan", inner["growth"]["reason"])
        # The folder is the same one after it was renamed.
        moved = self.base / "renamed"
        self.root.rename(moved)
        self.root = moved
        self.assertEqual(self.report("--growth", "--root", moved)["growth"]["net_bytes"], 0)
        # Another folder at the old path is not.
        (self.base / "sample").mkdir()
        self.assertEqual(self.report("--history", "--root", self.base / "sample")["scans"], [])

    def test_a_question_without_an_answer_is_refused_before_the_scan(self):
        self.home()
        name = self.report()["history"]["saved"]
        for args in (("--compare", "20200101-000000"), ("--compare", "yesterday"), ("--compare", "../../x"), ("--growth", "--compare", name),
                     ("--growth", "--created", "24h"), ("--history", "--growth"), ("--history", "--no-history"),
                     ("--clear-history", "--history"), ("--clear-history", "--top", "3")):
            with self.subTest(args):
                self.assertEqual(self.run_analyze(*args, status=1).stdout, "")
        self.assertIn(name, self.run_analyze("--compare", "20200101-000000", status=1).stderr)
        self.assertEqual(len(self.saved()), 1)
        # A damaged scan is listed as such and never compared.
        file = self.state / "history" / self.saved()[0]
        file.write_bytes(file.read_bytes().replace(b'"files":', b'"filez":', 1))
        report = self.report("--history")
        self.assertEqual((report["scans"], report["unusable"]), ([], 1))
        self.run_analyze("--compare", name, status=1)
        self.assertIn("can be used", self.report("--growth", status=2)["growth"]["reason"])

    def test_clearing_removes_saved_scans_and_nothing_else(self):
        self.home()
        self.report()
        self.report("--root", self.root / "Movies")
        folder = self.state / "history"
        (folder / "notes.txt").write_text("mine")
        (self.state / "rules.json").write_text("[]")
        self.assertEqual(self.report("--clear-history", "--root", self.root / "Movies"), {"removed": 1, "remaining": 0})
        self.assertEqual(len(self.saved()), 1)
        env = {key: value for key, value in self.env.items() if key != "DRIFT_ROOT"}
        self.assertIn("Removed 1 saved scan\n", self.run_analyze("--clear-history", env=env).stdout)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["history.lock", "notes.txt"])
        self.assertTrue((self.state / "rules.json").exists() and (self.root / "Downloads/old.zip").exists())

    def test_a_save_that_fails_leaves_the_scan_and_the_history_as_they_were(self):
        self.home()
        self.report()
        kept = self.saved()
        for how in (rule("write", "*", 0, "refuse", errno.ENOSPC), rule("replace", "*", 1, "refuse", errno.EIO), rule("lock", "history.lock", 1, "refuse", errno.ENOLCK)):
            with self.subTest(how):
                edges = Edges(self, self.env, how)
                report = self.report("--growth", env=edges.env)
                self.assertTrue(edges.applied(), edges.text())
                self.assertIsNone(report["history"]["saved"])
                self.assertIn("Not saved: ", str(report["history"]["reason"]))
                # The comparison does not depend on it.
                self.assertEqual((report["growth"]["net_bytes"], report["allocated_bytes"]), (0, self.allocated()))
                self.assertEqual(self.saved(), kept)
        # A sudden end at each step of a save never leaves half a scan.
        steps = Edges(self, self.env)
        self.report(env=steps.env)
        kept = self.saved()
        for number in range(1, len(steps.steps()) + 1):
            edges = Edges(self, self.env, rule("*", "*", number, "kill"))
            result = subprocess.run([BINARY, "analyze", "--json"], env=edges.env, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, -9, edges.text())
            rows = self.report("--history")
            self.assertEqual((rows["unusable"], len(rows["scans"])), (0, len(self.saved())))
            self.assertTrue(set(kept) <= set(self.saved()))
        self.assertEqual(self.report("--growth")["growth"]["net_bytes"], 0)
        self.assertLessEqual(len([p for p in (self.state / "history").iterdir() if "drift-new" in p.name]), 1)

    def test_scans_that_finish_together_are_all_saved(self):
        self.home()
        runs = [subprocess.Popen([BINARY, "analyze", "--json"], env=self.env, stdout=subprocess.PIPE, text=True) for _ in range(6)]
        names = [json.loads(run.communicate(timeout=60)[0])["history"]["saved"] for run in runs]
        self.assertEqual(len(set(names)), 6)
        report = self.report("--history")
        self.assertEqual((sorted(row["id"] for row in report["scans"]), report["unusable"]), (sorted(names), 0))

    def volume(self, says, **more):
        """The environment of a volume that answers like this."""
        return dict(self.env, DYLD_INSERT_LIBRARIES=str(library(VOLUME, "-Wall", "-Wextra", "-Werror")), DRIFT_METADATA="stat", VOLUME_SAYS=says, **more)

    def test_only_a_volume_that_never_reuses_a_number_has_history(self):
        self.home()
        self.report()
        # Persistent numbers that are not reused, whatever their width is, and
        # only when the volume says that both answers mean something.
        for valid in range(8):
            for has in range(8):
                with self.subTest(valid=valid, has=has):
                    report = self.report("--history", env=self.volume(f"{valid}{has}"))
                    if valid & has & 3 == 3:
                        self.assertEqual((report["reason"], len(report["scans"])), (None, 1))
                    else:
                        self.assertIn("can give the identity of a file to another one", str(report["reason"]))
                        self.assertEqual(report["scans"], [])

    def test_a_number_that_was_used_before_is_never_taken_for_the_same_file(self):
        def replaced():
            """Another folder at the same path, with another film in it."""
            old = self.base / f"old-{time.monotonic_ns()}"
            self.root.rename(old)
            self.root.mkdir()
            return old
        # A volume that never reuses a number: the same number is the same file.
        # This also shows that the library works.
        lasting = self.volume("77", REUSE_NUMBERS="1")
        self.file("first.mov", 3 * MIB)
        name = self.report(env=lasting)["history"]["saved"]
        replaced()
        self.file("second.mov", 3 * MIB)
        growth = self.report("--growth", "--no-history", env=lasting)["growth"]
        self.assertEqual((growth["reference"]["id"], growth["changes"], growth["net_bytes"]), (name, [], 0))
        # Numbers with 64 bits that can come back say nothing about that. The
        # new folder has no history, and the scans of the old one stay.
        kept = self.saved()
        for says in ("75", "57", "55"):
            with self.subTest(says):
                reused = self.volume(says, REUSE_NUMBERS="1")
                report = self.report("--growth", status=2, env=reused)
                self.assertEqual((report["history"]["saved"], report["history"]["earlier"]), (None, []))
                self.assertEqual((report["growth"]["reference"], report["growth"]["changes"]), (None, []))
                self.assertIn("can give the identity", report["growth"]["reason"])
                self.assertEqual(report["allocated_bytes"], self.allocated())
                self.assertEqual(self.report("--history", env=reused)["scans"], [])
                for args in (("--compare", name), ("--clear-history", "--root", self.root)):
                    self.assertIn("can give the identity", self.run_analyze(*args, status=1, env=reused).stderr)
                self.assertEqual(self.saved(), kept)
        # The saved scans can still be removed, all of them together.
        env = {key: value for key, value in self.volume("75").items() if key != "DRIFT_ROOT"}
        self.assertIn("Removed 1 saved scan\n", self.run_analyze("--clear-history", env=env).stdout)

    def test_a_rename_on_this_volume_is_not_growth(self):
        self.file("first.mov", 3 * MIB)
        self.file("Old/clip.mov", 2 * MIB)
        self.report()
        (self.root / "first.mov").rename(self.root / "cut.mov")
        (self.root / "Old").rename(self.root / "New")
        self.file("cut.mov", 4 * MIB)
        growth = self.adds_up(self.report("--growth"))
        self.assertEqual([(row["path"], row["moved_from"], row["change_bytes"]) for row in growth["changes"]], [("cut.mov", "first.mov", MIB)])

    def session(self, *args, cols=100, rows=30):
        return Terminal(self, self.env, BINARY, "analyze", *args, cols=cols, rows=rows)

    def test_the_first_scan_shows_sizes_and_the_next_one_growth(self):
        self.home()
        view = self.session()
        view(until=("[Size]", "First scan saved", "Read only"))
        page = view(b"h", until=("[History]", "No earlier scan"))
        self.assertIn("Nothing runs between scans", page)
        view(b"c", until=("[Created]", "last 24h"))
        view(b"q")
        self.assertEqual(len(self.saved()), 1)
        self.file("Work/render/cache.bin", 7 * MIB)
        (self.root / "Downloads/old.zip").unlink()
        time.sleep(1.1)
        view = self.session()
        page = view(until=("[Growth]", "+4 MiB", "Grew 7 MiB · Shrank 3 MiB"))
        self.assertRegex(page, r"› Work/render/cache\.bin · new +— +7 MiB .*\+7 MiB\n")
        self.assertRegex(page, r"Downloads/old\.zip · gone +3 MiB +— .*-3 MiB\n")
        view(b"d", until="Depth 1\n")
        page = view(b"\r", until=("Analyze  ~/sample/Work ", "› render/"))
        self.assertIn("Shrank 0 B", page)
        view(b"\x1b", until=("› Work/", "Downloads/"))
        # What is gone has nothing to open, only its last size.
        page = view(b"j\r", until="› ")
        view(b"\x1b", until="Downloads")
        page = view(b"h", until=("[History]", "SINCE THEN", "+4 MiB"))
        self.assertIn("Growth compares with this scan", page)
        view(b"\x1b", until="[Growth]")
        view(b"\t", until=("[Size]", "Depth 1\n", "Work/"))
        view(b"q")
        # Looking around saved nothing more.
        self.assertEqual(len(self.saved()), 2)

    def test_history_chooses_what_growth_compares_with(self):
        self.home()
        names = [self.report()["history"]["saved"]]
        for number in range(2):
            time.sleep(1.1)
            self.file(f"Work/step{number}.bin", 2 * MIB)
            names.append(self.report()["history"]["saved"])
        view = self.session("--no-history")
        view(until=("[Growth]", "Nothing changed"))
        page = view(b"h", until=("[History]", "+4 MiB"))
        self.assertLess(page.index("  0 B"), page.index("+2 MiB"))
        view(b"jj", until=f"Scan {names[0]}")
        page = view(b"\r", until=("[Growth]", "Grew 4 MiB"))
        self.assertIn("step0.bin · new", page)
        self.assertIn("step1.bin · new", page)
        # A scan that is gone by now is said to be.
        view(b"h", until="[History]")
        (self.state / "history" / next(n for n in self.saved() if names[0] in n)).unlink()
        view(b"\r", until="gone or damaged")
        view(b"\x1b", until="[History]")
        view(b"q")
        self.assertEqual(len(self.saved()), 2)
        view = self.session("--compare", names[1])
        view(until=("[Growth]", "Grew 2 MiB"))
        view(b"q")

    def held_scan(self):
        """A scan in a terminal that stands before the names in one folder, so
        it cannot be finished yet."""
        edges = Edges(self, self.env, rule("list", "/held", 1, "pause", 1))
        view = Session(self, edges.env, BINARY, "analyze").expect("Scanning")
        edges.arrived()
        return edges, view

    def test_a_cancelled_scan_and_a_narrow_terminal(self):
        self.home()
        self.file("held/film.mov", 2 * MIB)
        for before in ([], None):
            if before is None:
                # The same scan is saved when nobody cancels it.
                edges, view = self.held_scan()
                self.assertEqual(self.saved(), [])
                edges.go()
                view.expect("First scan saved", b"q")
                self.assertEqual(view.finish(), 0, view.text)
                before = self.saved()
                self.assertEqual(len(before), 1)
            for key in (b"q", b"Q", b"\x03"):
                with self.subTest(key=key, saved=len(before)):
                    edges, view = self.held_scan()
                    view.send(key).taken()
                    # The scan could finish from here on.
                    edges.go()
                    self.assertEqual(view.finish(), 130, view.text)
                    self.assertEqual(self.saved(), before)
        self.file("Work/render/cache.bin", 7 * MIB)
        view = self.session(cols=44, rows=16)
        page = view(until=("[Growth]", "+7 MiB", "q quit"))
        self.assertTrue(all(len(line) <= 44 for line in page.splitlines()))
        page = view(b"h", until=("[History]", "SINCE THEN"))
        self.assertTrue(all(len(line) <= 44 for line in page.splitlines()))
        view(b"q")
        self.assertEqual(len(self.saved()), 2)

    def test_the_smallest_terminal_keeps_the_keys_and_the_reason(self):
        """Nothing is saved here, so both pages explain themselves instead of
        showing a table, and that takes the most rows."""
        self.file("one", 2 * MIB)
        view = self.session("--growth", "--no-history", cols=36, rows=12)
        page = view(until=("[Growth]", "Not saved, as asked", "Enter shows current sizes", "q quit"))
        self.assertTrue(page.startswith("≋ drift"), page)
        page = view(b"h", until=("[History]", "Not saved, as asked", "Enter shows current sizes", "q quit"))
        self.assertTrue(page.startswith("≋ drift"), page)
        view(b"\r", until=("[Size]", "one", "q quit"))
        view(b"q")
        self.assertEqual(self.saved(), [])


if __name__ == "__main__":
    unittest.main()
