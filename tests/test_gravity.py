"""What Analyze ranks, on disposable folders, from the command line and in a
real terminal. The reference for every rule is in differential_oracle.py. These
cases are whole situations a person or an agent would ask about."""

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
