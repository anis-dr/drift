"""Two runs of Drift at once, and a disk that changes under one of them. Each
process waits at an exact step (tests/edges.py) until the test lets it go on,
so every order here is chosen and none depends on speed."""
import fcntl
import json
import os
import signal
import subprocess
import tempfile
import unittest

from edges import PATIENCE, Edges, rule
from machine import Machine, Session
from pool import mine
from test_cli import BINARY

LIMA, REEF = "Library/Caches/lima/download/by-url-sha256/one", "Library/Caches/com.example.Reef"
DOCUMENT = "Documents/only-copy.txt"
# Clean and the review of single items both take this one, each its own way.
LOG = "Library/Logs/VLC/run.log"
LOCKS = {"activity.lock": "state/activity.lock", "operations.lock": ".config/drift/operations.lock"}


class Overlap(unittest.TestCase):
    def setUp(self):
        self.fresh()

    def fresh(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.home = self.mac.home
        self.env = self.mac.environment()
        for name in (f"{LIMA}/a", f"{LIMA}/b", f"{REEF}/data", LOG, DOCUMENT):
            self.mac.file(name, 9000)
        self.before = self.mac.everything()

    def cli(self, *args):
        run = subprocess.run([BINARY, *args], env=self.env, cwd=self.home, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run)
        return run.stdout

    def start(self, *args, rules=()):
        """A process that is stopped with the test, whatever happens."""
        edges = Edges(self, self.env, *rules)
        process = subprocess.Popen([BINARY, *args], env=edges.env, cwd=self.home, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def stop():
            if process.poll() is None:
                process.kill()
            process.communicate()
        self.addCleanup(stop)
        return process, edges

    def confirmed(self, item=LIMA, kind="cache"):
        """The answer to a review that was shown now, as a whole command."""
        phrase = json.loads(self.cli("clean", item, "--kind", kind, "--json"))["confirmation"]
        return ("clean", item, "--kind", kind, "--apply", "--json", "--confirm", phrase)

    def finish(self, process):
        out, err = process.communicate(timeout=PATIENCE)
        return process.returncode, out + err

    def journal(self):
        return json.loads((self.home / "state/activity.json").read_text())

    def alone(self, first, second, name="activity.lock"):
        """The second got this lock only after the first had given it up."""
        later = min(int(at) for step, at, path in second.rows() if step in ("write", "replace", "claim"))
        self.assertGreater(later, first.times("release", name)[0])

    def shared(self, name):
        """Whether anybody else can share this lock at this moment. Ask while
        its holder is paused, so the answer does not depend on who is faster."""
        with (self.home / LOCKS[name]).open() as file:
            try:
                fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            return True

    def once(self, *edges):
        """No name is taken twice, by one run or by two."""
        taken = [path for one in edges for _, path in one.steps("remove")]
        self.assertEqual(len(taken), len(set(taken)), taken)
        self.assertIn(DOCUMENT, self.mac.everything())
        self.assertFalse([name for name in self.mac.everything() if "Drift-review-" in name])

    def test_two_confirmed_runs_remove_one_file_once(self):
        """Both were reviewed, confirmed and at the lock before either began."""
        for one in ("cache", "junk"):
            for two in ("cache", "junk"):
                for step, path in mine((("lock", "activity.lock"), ("lock", "operations.lock"), ("claim", "run.log"), ("remove", "run.log"), ("release", "operations.lock"))):
                    with self.subTest(first=one, second=two, step=step, path=path):
                        self.fresh()
                        second, waiting = self.start(*self.confirmed(LOG, two), rules=[rule("lock", "activity.lock", 1, "pause", 1)])
                        waiting.arrived()
                        first, held = self.start(*self.confirmed(LOG, one), rules=[rule(step, path, 1, "pauseafter" if step == "lock" else "pause", 1)])
                        held.arrived()
                        self.assertFalse(self.shared("activity.lock"))
                        waiting.go()
                        held.go()
                        code, text = self.finish(first)
                        self.assertEqual(code, 0, text)
                        code, text = self.finish(second)
                        self.assertEqual(code, 1, text)
                        self.alone(held, waiting)
                        self.once(held, waiting)
                        self.assertEqual(waiting.steps("claim", "remove"), [])
                        self.assertNotIn(LOG, self.mac.everything())
                        rows = self.journal()
                        self.assertEqual([row["state"] for row in rows], ["deleted", "kept" if two == "cache" else "skipped"])
                        self.assertEqual(len({row["batch"] for row in rows}), 2)

    def test_a_run_that_dies_hands_over_its_locks_and_its_record(self):
        for step in ("claim", "remove"):
            with self.subTest(step=step):
                self.fresh()
                mine, other = self.confirmed(), self.confirmed(REEF)
                first, held = self.start(*mine, rules=[rule(step, "/one/b", 1, "pause", 1)])
                held.arrived()
                second, waiting = self.start(*other, rules=[rule("lock", "activity.lock", 1, "pause", 1)])
                waiting.arrived()
                waiting.go()
                first.send_signal(signal.SIGKILL)
                self.assertEqual(self.finish(first)[0], -signal.SIGKILL)
                code, text = self.finish(second)
                self.assertEqual(code, 0, text)
                self.assertEqual([row["state"] for row in self.journal()], ["unknown", "deleted"])
                left = self.mac.everything()
                self.assertNotIn(REEF, left)
                self.assertIn(self.before[f"{LIMA}/b"], left.values())

    def test_a_run_that_dies_while_it_waits_leaves_nothing(self):
        mine, other = self.confirmed(), self.confirmed(REEF)
        first, held = self.start(*mine, rules=[rule("claim", "/one/a", 1, "pause", 1)])
        held.arrived()
        second, waiting = self.start(*other, rules=[rule("lock", "activity.lock", 1, "pause", 1)])
        waiting.arrived()
        waiting.go()
        second.send_signal(signal.SIGKILL)
        self.assertEqual(self.finish(second)[0], -signal.SIGKILL)
        held.go()
        self.assertEqual(self.finish(first)[0], 0)
        self.assertEqual([row["state"] for row in self.journal()], ["deleted"])
        self.assertIn(f"{REEF}/data", self.mac.everything())

    def test_a_place_protected_between_two_jobs_stays(self):
        """The rule waits for the first job, and the second job obeys it."""
        (self.home / LOG).unlink()
        edges = Edges(self, self.env, rule("claim", "/one/a", 1, "pause", 1), rule("lock", "operations.lock", 2, "pause", 2))
        view = Session(self, edges.env, BINARY, "clean")
        view.choose()
        edges.arrived(1)
        self.assertFalse(self.shared("operations.lock"))
        guard, asking = self.start("protect", str(self.home / REEF), rules=[rule("lock", "operations.lock", 1, "pause", 1)])
        asking.arrived()
        asking.go()
        edges.go(1)
        edges.arrived(2)
        code, text = self.finish(guard)
        self.assertEqual(code, 0, text)
        self.assertGreater(asking.times("replace", "rules.json")[0], edges.times("release", "operations.lock")[0])
        edges.go(2)
        self.assertEqual(view.finish(), 2, view.text)
        self.assertEqual([row["state"] for row in self.journal()], ["deleted", "kept"])
        self.assertIn(f"{REEF}/data", self.mac.everything())
        self.assertIn("protected", self.journal()[1]["reason"])

    def test_two_rules_saved_at_once_are_both_kept(self):
        for name in ("lock", "write", "replace"):
            with self.subTest(step=name):
                self.fresh()
                step = rule(name, "operations.lock" if name == "lock" else "*", 1, "pauseafter" if name == "lock" else "pause", 1)
                first, held = self.start("protect", str(self.home / LIMA), rules=[step])
                held.arrived()
                self.assertFalse(self.shared("operations.lock"), "the first rule has the lock alone")
                second, waiting = self.start("protect", str(self.home / REEF), rules=[rule("lock", "operations.lock", 1, "pause", 1)])
                waiting.arrived()
                waiting.go()
                held.go()
                for process in (first, second):
                    code, text = self.finish(process)
                    self.assertEqual(code, 0, text)
                self.alone(held, waiting, "operations.lock")
                rules = json.loads((self.home / ".config/drift/rules.json").read_text())
                self.assertEqual([row["path"] for row in rules["protected"]], [str(self.home / LIMA), str(self.home / REEF)])

    # What another program does to the file b, or beside it.
    def rewrite(self):
        (self.home / LIMA / "b").write_bytes(b"new work" * 1125)

    def replace(self):
        new = self.home / "new"
        new.write_bytes(b"new work" * 1125)
        new.rename(self.home / LIMA / "b")

    def arrive(self):
        (self.home / LIMA / "late").write_bytes(b"new work")

    def redirect(self):
        folder = self.home / LIMA
        folder.rename(self.home / "moved")
        folder.symlink_to(self.home / "Documents")
        (self.home / "Documents/b").write_bytes(b"new work")

    def share(self):
        os.link(self.home / LIMA / "b", self.home / "Documents/b")

    def hold(self):
        stream = (self.home / LIMA / "b").open("rb")
        self.addCleanup(stream.close)

    def protect(self):
        self.cli("protect", str(self.home / LIMA))

    def test_what_changes_before_the_removal_stays_whole(self):
        """Until the review under the lock, any change keeps the whole item."""
        for name in ("rewrite", "replace", "arrive", "redirect", "share", "hold", "protect"):
            for moment in mine(("answer", "activity.lock", "operations.lock")):
                with self.subTest(change=name, before=moment):
                    self.fresh()
                    command = self.confirmed()
                    process = None
                    if moment != "answer":
                        process, edges = self.start(*command, rules=[rule("lock", moment, 1, "pause", 1)])
                        edges.arrived()
                    getattr(self, name)()
                    changed = self.mac.everything()
                    if process:
                        edges.go()
                    else:
                        process, edges = self.start(*command)
                    code, text = self.finish(process)
                    self.assertEqual(code, 1, text)
                    self.assertEqual(self.mac.everything(), changed)
                    self.assertEqual(edges.steps("claim", "remove"), [])

    def test_what_changes_during_the_removal_is_never_taken(self):
        """a is gone by then. b is checked again when its turn comes, also when
        it changes after that check and right before Drift moves it aside."""
        for name in ("rewrite", "replace", "arrive", "redirect", "share", "hold"):
            for step, path in mine((("claim", "/one/a"), ("remove", "/one/a"), ("claim", "/one/b"))):
                with self.subTest(change=name, at=(step, path)):
                    self.fresh()
                    process, edges = self.start(*self.confirmed(), rules=[rule(step, path, 1, "pause", 1)])
                    edges.arrived()
                    getattr(self, name)()
                    changed = self.mac.everything()
                    edges.go()
                    code, text = self.finish(process)
                    after = self.mac.everything()
                    self.once(edges)
                    row, = self.journal()
                    if (name, step, path) == ("redirect", "claim", "/one/b"):
                        # Drift has the reviewed folder open by now, so b goes
                        # from there. Nothing behind the new link is touched.
                        self.assertNotIn("moved/b", after)
                    elif name == "arrive":
                        # It was never reviewed, so its folder cannot go.
                        self.assertIn(f"{LIMA}/late", after)
                        self.assertNotIn(f"{LIMA}/b", after)
                    else:
                        self.assertIn(changed.get(f"{LIMA}/b", changed.get("moved/b")), after.values())
                    if name in ("redirect", "share"):
                        self.assertEqual(after["Documents/b"], changed["Documents/b"])
                    self.assertEqual((code, row["state"]), (2, "partial"), text)

    def test_a_new_file_under_the_old_name_is_not_the_reviewed_one(self):
        """b already has its temporary name when another b appears."""
        process, edges = self.start(*self.confirmed(), rules=[rule("remove", "/one/b", 1, "pause", 1)])
        edges.arrived()
        (self.home / LIMA / "b").write_bytes(b"new work")
        edges.go()
        code, text = self.finish(process)
        self.assertEqual((code, (self.home / LIMA / "b").read_bytes()), (2, b"new work"), text)
        self.once(edges)


if __name__ == "__main__":
    unittest.main()
