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
from terminal_session import Terminal
from test_cli import BINARY, MIB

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

    def test_a_cancelled_scan_and_a_narrow_terminal(self):
        self.home()
        for i in range(20000):
            self.file(f"many/{i % 100}/{i}", 0)
        view = self.session()
        view(b"q")
        self.assertIn(len(self.saved()), (0, 1))
        finished = len(self.saved())
        self.report()
        self.file("Work/render/cache.bin", 7 * MIB)
        view = self.session(cols=44, rows=16)
        page = view(until=("[Growth]", "+7 MiB", "q quit"))
        self.assertTrue(all(len(line) <= 44 for line in page.splitlines()))
        page = view(b"h", until=("[History]", "SINCE THEN"))
        self.assertTrue(all(len(line) <= 44 for line in page.splitlines()))
        view(b"q")
        self.assertEqual(len(self.saved()), finished + 2)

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
