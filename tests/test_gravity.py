"""What Analyze ranks, on disposable folders, from the command line and in a
real terminal. The reference for every rule is in differential_oracle.py. These
cases are whole situations a person or an agent would ask about."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from terminal_session import Terminal
from test_cli import BINARY, MIB

DAY = 86400
WORK = "Work/tools/blood/scratch/arch/.blood/objs"


class Gravity(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "sample"
        self.root.mkdir()
        self.state = self.base / "state"
        self.env = dict(os.environ, HOME=str(self.base), DRIFT_ROOT=str(self.root),
                        DRIFT_STATE_DIR=str(self.state), TERM="xterm", NO_COLOR="1")

    def file(self, name, size=4096, days=0):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        if days:
            # APFS moves the creation time back with an earlier change time.
            then = time.time() - days * DAY
            os.utime(path, (then, then))
        return path

    def run_analyze(self, *args, status=0, **env):
        result = subprocess.run([BINARY, "analyze", *map(str, args)], cwd=self.root, env=dict(self.env, **env),
                                text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, status, result)
        return result

    def report(self, *args, status=0, **env):
        return json.loads(self.run_analyze("--json", *args, status=status, **env).stdout)

    def rows(self, report):
        return {row["path"]: row for row in report["locations"]}

    def allocated(self, *folders):
        files = {p.stat().st_ino: p.stat().st_blocks * 512 for f in folders for p in (self.root / f).rglob("*") if p.is_file()}
        return sum(files.values())

    def home(self):
        """A build that left thousands of small objects far down, beside a
        film project, photos, an archive and a few notes."""
        for a in range(32):
            for b in range(64):
                self.file(f"{WORK}/{a:02x}/{b}.o", 8192)
        self.file("Movies/Summer edit/Proxies/first.mov", 6 * MIB, 40)
        self.file("Movies/Summer edit/Proxies/second.mov", 5 * MIB, 40)
        for i in range(40):
            self.file(f"Pictures/Library/{i}.jpg", 100000, 90)
        self.file("Downloads/old.zip", 3 * MIB, 3)
        for i in range(20):
            self.file(f"Documents/{i}/note.txt", 900)

    def test_many_small_files_and_single_large_ones_are_named_where_they_are(self):
        self.home()
        report = self.report("--no-history")
        rows = self.rows(report)
        self.assertEqual(list(rows), [WORK, "Movies/Summer edit/Proxies/first.mov", "Movies/Summer edit/Proxies/second.mov",
                                      "Pictures/Library", "Downloads/old.zip"])
        self.assertEqual((rows[WORK]["files"], rows[WORK]["kind"], rows[WORK]["remainder"]), (2048, "folder", False))
        self.assertEqual(rows[WORK]["allocated_bytes"], self.allocated(WORK))
        self.assertEqual((rows["Downloads/old.zip"]["kind"], rows["Downloads/old.zip"]["files"]), ("file", 1))
        # Nothing is named twice, and with the rest the rows are everything.
        for key, other in (("allocated_bytes", "allocated"), ("logical_bytes", "logical"), ("files", "files")):
            self.assertEqual(sum(row[key] for row in rows.values()) + report["other"][other], report[key])
        self.assertEqual(report["allocated_bytes"], self.allocated("."))
        self.assertEqual((report["files"], report["other"]["files"]), (2048 + 2 + 40 + 1 + 20, 20))
        self.assertTrue(report["depth"]["automatic"] and report["complete"])
        # At a lower depth the same bytes belong to the folder at that depth.
        first = self.rows(self.report("--depth", 1))
        self.assertEqual({name: row["allocated_bytes"] for name, row in first.items()},
                         {name: self.allocated(name) for name in ("Work", "Movies", "Pictures", "Downloads")})
        self.assertEqual(self.report("--depth", "all")["locations"], report["locations"])
        text = self.run_analyze("--top", 2).stdout
        # The only thing Analyze writes is the history of its own scans.
        self.assertEqual([p.name for p in self.state.iterdir()], ["history"])
        self.assertIn(f"{WORK}/\n", text)
        self.assertIn("first.mov", text)
        self.assertNotIn("second.mov", text)
        self.assertRegex(text, r" 62  Everything else\n")

    def test_every_scan_gives_the_same_answer(self):
        """Links across folders are charged once, to the same path, however
        the work was divided."""
        self.home()
        film = self.root / "Movies/Summer edit/Proxies/first.mov"
        os.link(film, self.root / "Downloads/alias.mov")
        os.link(self.root / WORK / "00/1.o", self.root / WORK / "1f/zz.o")
        seen = set()
        for workers in (1, 2, 4, 8):
            for mode in ("bulk", "stat"):
                for _ in range(2):
                    report = self.report("--top", 1000, "--no-history", DRIFT_USAGE_WORKERS=str(workers), DRIFT_METADATA=mode)
                    self.assertRegex(report.pop("measured"), r"Z$")
                    seen.add(json.dumps(report))
        self.assertEqual(len(seen), 1)
        report = json.loads(seen.pop())
        rows = self.rows(report)
        self.assertEqual(report["allocated_bytes"], self.allocated("."))
        # Downloads comes first in the order of the scan.
        self.assertIn("Downloads/alias.mov", rows)
        self.assertNotIn("Movies/Summer edit/Proxies/first.mov", rows)
        alone = self.rows(self.report("--root", self.root / "Movies"))
        self.assertEqual(alone["Summer edit/Proxies/first.mov"]["allocated_bytes"], film.stat().st_blocks * 512)

    def test_periods_count_current_files_by_their_real_times(self):
        self.file("new/film.mov", 2 * MIB)
        self.file("week/film.mov", 3 * MIB, 3)
        self.file("month/film.mov", 4 * MIB, 20)
        # Written again today, but created long ago.
        with self.file("again/film.mov", 5 * MIB, 20).open("ab") as file:
            file.write(b"x")
        def names(*args):
            return sorted(self.rows(self.report("--depth", 1, *args)))
        self.assertEqual(names(), ["again", "month", "new", "week"])
        self.assertEqual(names("--created", "24h"), ["new"])
        self.assertEqual(names("--created", "7d"), ["new", "week"])
        self.assertEqual(names("--modified", "24h"), ["again", "new"])
        self.assertEqual(names("--modified", "4w"), ["again", "month", "new", "week"])
        report = self.report("--created", "24h")
        self.assertEqual((report["files"], report["allocated_bytes"]), (1, self.allocated("new")))
        self.assertEqual((report["filter"]["field"], report["filter"]["period"], report["filter"]["undated_files"]), ("created", "24h", 0))
        self.assertIn("their size now, not growth", self.run_analyze("--modified", "7d").stdout)
        empty = self.report("--created", "1m", "--root", self.root / "month")
        self.assertEqual((empty["files"], empty["locations"], empty["complete"]), (0, [], True))

    def test_what_cannot_be_read_is_named_and_never_complete(self):
        self.file("open/film.mov", 2 * MIB)
        self.file("work/shown.bin", 2 * MIB)
        self.file("work/closed/secret.bin", 2 * MIB)
        closed = self.root / "work/closed"
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        report = self.report("--depth", 1, status=2)
        self.assertFalse(report["complete"])
        self.assertEqual(report["skipped"], ["work/closed (Permission denied)"])
        rows = self.rows(report)
        self.assertEqual((rows["work"]["complete"], rows["open"]["complete"]), (False, True))
        self.assertEqual(report["files"], 2)
        text = self.run_analyze("--depth", 1, status=2).stdout
        self.assertIn("? work/", text)
        self.assertIn("Skipped · work/closed", text)

    def test_a_question_it_cannot_answer_is_refused(self):
        self.file("a")
        for args in (("--top", "0"), ("--top", "1001"), ("--depth", "0"), ("--depth", "97"), ("--depth", "deep"), ("--depth", "01"),
                     ("--created", "24"), ("--created", "0d"), ("--created", "-1d"), ("--created", "1y"), ("--modified", "h"),
                     ("--modified", "9999999999999d"), ("--created", "24h", "--modified", "7d")):
            with self.subTest(args):
                result = self.run_analyze(*args, status=1)
                self.assertEqual(result.stdout, "")
                self.assertIn("error", result.stderr)

    def test_one_scan_answers_every_view(self):
        """Views, depths, periods and folders come from memory. The files are
        gone after the scan, so a second look at the disk would show it."""
        self.home()
        view = Terminal(self, self.env, BINARY, "analyze", "--no-history", cols=100, rows=30)
        page = view(until=("[Size]", "Everything else", "Read only", "auto"))
        self.assertIn(f"› {WORK}/", page)
        self.assertIn("2,048 files", page)
        self.root.rename(self.base / "gone")
        page = view(b"d", until="Depth 1\n")
        self.assertIn("› Work/", page)
        page = view(b"d", until="Depth 2\n")
        self.assertIn("Work/tools/", page)
        page = view(b"\t", until=("[Created]", "last 24h"))
        self.assertNotIn("Movies", page)
        self.assertIn("Downloads/", view(b"p", until=("last 7d", "Downloads")))
        page = view(b"\t", until=("[Modified]", "last 7d"))
        view(b"p", until="last 30d")
        # Into the largest folder and back, each with its own depth.
        page = view(b"\r", until=("Work/tools", "Depth 1\n"))
        self.assertIn("› blood/", page)
        page = view(b"\x1b", until=("Depth 2\n", "› Work/tools/"))
        self.assertIn("last 30d", page)
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_browse_and_the_views_lead_to_each_other(self):
        self.home()
        view = Terminal(self, self.env, BINARY, "analyze", "--created", "24h", cols=100, rows=30)
        view(until=("[Created]", "last 24h", "Read only"))
        self.assertIn("Movies/", view(b"b", until=("Movies/", "Tab views")))
        view(b"\x1b", until=("[Created]", "last 24h"))
        view(b"b", until="Tab views")
        view(b"\t", until=("[Growth]", "No earlier scan"))
        view(b"\t", until=("[Size]", "2,048 files"))
        page = view(b"j\r", until="Read only · recoverable space unknown")
        self.assertIn("first.mov", page)
        self.assertRegex(page, r"Created 20\d\d-")
        view(b"\x1b", until=("[Size]", "› Movies/"))
        view(b"l", until=("Select a location", "Current root"))
        view(b"\x1b", until="[Size]")
        view(b"q")

    def project(self):
        """A Rust checkout with its build output, a web project with its
        packages, a film, and a folder that only looks like a project."""
        self.file("Work/engine/Cargo.toml").write_text('[package]\nname = "engine"\n')
        self.file("Work/engine/target/debug/engine", 6 * MIB)
        subprocess.run(["/usr/bin/git", "init", "-q", "--template=", self.root / "Work/engine"], check=True, timeout=20)
        self.file("Work/site/package.json").write_text("{}")
        self.file("Work/site/node_modules/react/index.js", 3 * MIB)
        self.file("Work/site/media/intro.mov", 4 * MIB)
        self.file("Rust project/Cargo.toml.txt", 2 * MIB)

    def test_projects_are_named_the_same_everywhere(self):
        """One name per row, from every way to scan, in JSON, text and the
        terminal. It changes no size and no order."""
        self.project()
        seen = set()
        for workers in (1, 2, 4, 8):
            for mode in ("bulk", "stat"):
                report = self.report("--no-history", DRIFT_USAGE_WORKERS=str(workers), DRIFT_METADATA=mode)
                report.pop("measured")
                seen.add(json.dumps(report))
        self.assertEqual(len(seen), 1)
        report = json.loads(seen.pop())
        self.assertIsNone(report["context"])
        rows = {path: (row["format"], row["context"] and (row["context"]["path"], row["context"]["name"], row["context"]["part"])) for path, row in self.rows(report).items()}
        self.assertEqual(rows, {
            "Work/engine/target/debug/engine": (None, ("Work/engine", "Rust project \u00b7 Git checkout", "build output")),
            "Work/site/media/intro.mov": ("Video", ("Work/site", "JavaScript package", None)),
            "Work/site/node_modules/react/index.js": (None, ("Work/site", "JavaScript package", "dependencies")),
            "Rust project/Cargo.toml.txt": (None, None)})
        text = self.run_analyze("--no-history").stdout
        self.assertIn("Work/engine/target/debug/engine  [Build output in Rust project]\n", text)
        self.assertIn("Work/site/media/intro.mov  [Video]\n", text)
        self.assertIn("Rust project/Cargo.toml.txt\n", text)
        inside = self.run_analyze("--no-history", "--root", self.root / "Work/engine").stdout
        self.assertIn("\nRust project \u00b7 Git checkout  (seen: Cargo.toml \u00b7 Git metadata)\n", inside)
        # Without the evidence the same files keep their places and sizes.
        for path in ("Work/engine/Cargo.toml", "Work/site/package.json"):
            (self.root / path).rename(self.root / f"{path}.txt")
        (self.root / "Work/engine/.git/HEAD").rename(self.root / "Work/engine/.git/HEAD.txt")
        plain = self.report("--no-history")
        self.assertEqual({row["context"] and row["context"]["name"] for row in plain["locations"]}, {None})
        sizes = [[(row["path"], row["allocated_bytes"], row["logical_bytes"]) for row in r["locations"]] for r in (report, plain)]
        self.assertEqual(*sizes)

    def test_a_folder_that_cannot_be_listed_has_no_name(self):
        self.project()
        closed = self.root / "Work/site"
        closed.chmod(0o300)
        self.addCleanup(closed.chmod, 0o700)
        report = self.report("--depth", 2, "--no-history", status=2)
        self.assertIn("Work/site (Permission denied)", report["skipped"])
        self.assertEqual([row["context"]["path"] for row in report["locations"] if row["context"]], ["Work/engine"])

    def test_the_terminal_says_what_the_chosen_row_is(self):
        self.project()
        view = Terminal(self, self.env, BINARY, "analyze", cols=120, rows=30)
        page = view(until=("[Size]", "Read only", "Everything else"))
        self.assertIn("file \u00b7 Build output in engine \u00b7 Rust project", page)
        page = view(b"\r", until="Read only \u00b7 recoverable space unknown")
        self.assertIn("Build output in engine \u00b7 Rust project", page)
        self.assertIn("Seen: Cargo.toml \u00b7 Git metadata", page)
        page = view(b"\x1b", until=("[Size]", "Everything else"))
        # Rows are paths and numbers at every width. Only the chosen one has a
        # name, in the line at the bottom.
        for cols in (120, 200, 100, 80, 60, 44):
            # Nothing of the page at the last width is left behind this one.
            view.resize(35, 20, until="Enlarge")
            page = view.resize(cols, 20, until=("[Size]", "quit"))
            self.assertRegex(page, r"\n  LOCATION +ALLOCATED\n")
            self.assertIn("Depth ", page.splitlines()[2])
            rows = page[page.index("LOCATION"):page.index("Everything else")].splitlines()[1:-1]
            self.assertEqual(len(rows), 4, page)
            for row in rows:
                self.assertRegex(row, r"^[\u203a ] \S*(engine|index\.js|intro\.mov|Rust project/Cargo\.toml\.txt|\u2026/Cargo\.toml\.txt)( +[\u2588-\u258f]+)? +\d+ MiB$")
            self.assertLessEqual(max(map(len, page.splitlines())), cols)
        view(b"q")

    def test_a_narrow_terminal_shows_the_same_ranking(self):
        self.home()
        view = Terminal(self, self.env, BINARY, "analyze", cols=44, rows=16)
        page = view(until=("[Size]", "q quit", "Depth", "files"))
        self.assertIn("objs/", page)
        self.assertTrue(all(len(line) <= 44 for line in page.splitlines()))
        view.resize(36, 12)
        self.assertIn("Enlarge", view.resize(35, 12, until="Enlarge"))
        view.resize(100, 30, until="Everything else")
        view(b"q")


if __name__ == "__main__":
    unittest.main()
