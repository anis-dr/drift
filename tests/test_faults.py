"""Failed calls and sudden ends at every step of a removal, and what is true
afterwards. The disk is never filled: tests/edges.c gives the answers of a full
or broken one to the release binary, on disposable data."""
import errno
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from edges import Edges, hurried, rule
from machine import Machine, Session
from pool import mine
from test_cli import BINARY
import test_permanent
import test_storage

LIMA, REEF = "Library/Caches/lima/download/by-url-sha256/one", "Library/Caches/com.example.Reef"
DOCUMENT = "Documents/only-copy.txt"
KILLED = -9
NOTHING, REST, STALE = "Nothing was removed.", "The rest was not started.", "Receipts may show an earlier state."
# What the record says once each of its writes is on the disk. The plan, then
# the intent and the result of each of the two jobs.
WRITES = ([], ["not attempted"] * 2, ["unknown", "not attempted"], ["deleted", "not attempted"], ["deleted", "unknown"], ["deleted"] * 2)


def unfinished(folder):
    """What an interrupted save left there, and how large each file is."""
    return {path.name: path.stat().st_size for path in folder.iterdir() if "drift-new" in path.name}


def left_by(steps):
    """What a sudden end at the last of these steps leaves of a save."""
    if steps[-1][0] == "record":
        return "unproven"
    saves = [name for name, _ in steps[:-1] if name in ("record", "replace")]
    return "recorded" if saves and saves[-1] == "record" else "nothing"


def check_leftover(case, folder, steps):
    """One file at most. Only without a record is it empty for certain."""
    left, rows = left_by(steps), unfinished(folder)
    case.assertEqual(len(rows), left != "nothing", rows)
    if left == "unproven":
        case.assertEqual(list(rows.values()), [0])
    # The next save removes what it can prove and leaves the rest alone.
    return rows if left == "unproven" else {}


class CleanFaults(unittest.TestCase):
    def setUp(self):
        self.fresh()

    def fresh(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.home = self.mac.home
        for name in (f"{LIMA}/a", f"{LIMA}/b", f"{REEF}/data", DOCUMENT):
            self.mac.file(name, 9000)
        self.before = self.mac.everything()

    def run_clean(self, *rules):
        edges = Edges(self, hurried(self.mac.environment()), *rules)
        view = Session(self, edges.env, BINARY, "clean")
        view.choose()
        return view, view.finish(), edges

    def journal(self):
        file = self.home / "state/activity.json"
        return json.loads(file.read_text()) if file.exists() else []

    def states(self):
        return [row["state"] for row in self.journal()]

    def lost(self):
        """Names that are gone, and new ones that hold one of them."""
        after = self.mac.everything()
        moved = {row[0]: name for name, row in after.items() if name not in self.before}
        gone = {name: moved.get(self.before[name][0]) for name in self.before if name not in after}
        for name, facts in after.items():
            if name in self.before:
                self.assertEqual(facts, self.before[name], name)
        self.assertEqual(set(moved.values()), {name for name in gone.values() if name})
        self.assertIn(DOCUMENT, after)
        return gone

    def test_an_end_at_every_step_loses_no_record_and_never_resumes(self):
        view, code, edges = self.run_clean()
        self.assertEqual(code, 0, view.text)
        steps = edges.steps()
        self.assertEqual([name for name, _ in steps].count("replace"), len(WRITES) - 1, steps)
        self.assertEqual([name for name, _ in steps].count("remove"), 5, steps)
        for number in mine(range(1, len(steps) + 1)):
            with self.subTest(step=number, call=steps[number - 1]):
                self.fresh()
                view, code, edges = self.run_clean(rule("*", "*", number, "kill"))
                self.assertEqual((code, edges.applied()), (KILLED, ["kill"]), view.text)
                # The last step was reached and never made.
                made = edges.steps()[:-1]
                self.assertEqual([name for name, _ in made], [name for name, _ in steps[:number - 1]])
                removed = {str(os.path.relpath(path, self.home)) for name, path in made if name == "remove"}
                claimed = {str(os.path.relpath(path, self.home)) for name, path in made if name == "claim"} - removed
                gone = self.lost()
                self.assertEqual({name for name, now in gone.items() if not now}, removed)
                writes = sum(name == "replace" for name, _ in made)
                rows = self.journal()
                self.assertEqual([row["state"] for row in rows], WRITES[writes])
                # Something moved or removed always has its intent on the disk.
                if removed or claimed:
                    self.assertGreaterEqual(writes, 2 if all(name.startswith(LIMA) for name in removed | claimed) else 4)
                for name in claimed:
                    row, = (row for row in rows if row["state"] == "unknown")
                    self.assertIn(os.path.basename(gone[name]).rsplit("-", 1)[0], row["reason"])
                self.restart(rows, check_leftover(self, self.home / "state", edges.steps()))

    def restart(self, rows, leftover):
        """Looking changes nothing. A new run needs a new answer, gets both
        locks that the dead one held and takes only what it lists. That is
        never a place where a name is in doubt."""
        after, saves = self.mac.everything(), unfinished(self.home / "state")
        env = self.mac.environment()
        for command in ("receipts", "clean"):
            run = subprocess.run([BINARY, command, "--json"], env=env, cwd=self.home, capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run)
        self.assertEqual(self.mac.everything(), after)
        self.assertEqual(unfinished(self.home / "state"), saves)
        self.assertEqual(self.journal(), rows)
        offered = {row["relative"] for row in json.loads(run.stdout)["entries"] if row["eligible"]}
        whole = {item for item in (LIMA, REEF) if {name for name in self.before if name.startswith(item)} == {name for name in after if name.startswith(item)}}
        self.assertLessEqual(whole, offered)
        self.assertLessEqual(offered, {LIMA, REEF})
        for name in after:
            self.assertFalse("Drift-review-" in name and name.startswith(tuple(offered) or "/"), name)
        view = Session(self, hurried(env), BINARY, "clean")
        if offered:
            view.choose()
        self.assertEqual(view.finish(), 0, view.text)
        if offered:
            self.assertEqual(unfinished(self.home / "state"), leftover)
        self.assertEqual("Cleanup complete" in view.text, bool(offered), view.text)
        self.assertEqual(self.mac.everything(), {name: row for name, row in after.items() if not name.startswith(tuple(offered) or "/")})
        self.assertEqual(self.journal()[:len(rows)], rows)
        self.assertEqual([row["state"] for row in self.journal()[len(rows):]], ["deleted"] * len(offered))

    def test_a_record_that_cannot_be_saved_stops_what_follows(self):
        full, broken = errno.ENOSPC, errno.EIO
        # The write that fails, the records that are left, and what is gone.
        lima, everything = {LIMA, f"{LIMA}/a", f"{LIMA}/b"}, {LIMA, f"{LIMA}/a", f"{LIMA}/b", REEF, f"{REEF}/data"}
        gone = (set(), set(), lima, lima, everything)
        for number in range(1, 6):
            for how in mine(([rule("write", "*", number, "refuse", full)], [rule("write", "*", number, "refuse", errno.EDQUOT)],
                        [rule("sync", "*", 2 * number - 1, "refuse", broken)], [rule("replace", "activity.json", number, "refuse", full)],
                        # Some of it fits. The next write finds the disk full.
                        [rule("write", "*", number, "short", 40), rule("write", "*", number + 1, "refuse", full)],
                        # The new record is in place, but not known to be durable.
                        [rule("sync", "/state", number, "refuse", broken)])):
                with self.subTest(write=number, how=how):
                    self.fresh()
                    view, code, edges = self.run_clean(*how)
                    self.assertEqual(len(edges.applied()), len(how), edges.text())
                    self.assertEqual(code, 1, view.text)
                    self.assertEqual(view.states[-1], "error")
                    self.assertNotIn("Cleanup complete", view.text)
                    self.assertEqual(set(self.lost()), gone[number - 1])
                    self.assertEqual(self.states(), WRITES[number if "/state\t" in how[0] else number - 1])
                    self.told(view, number)
                    self.assertEqual(unfinished(self.home / "state"), {})

    def told(self, view, number):
        """Nothing is said to be left that is gone, and nothing to be saved."""
        end = " ".join(view.text.split("=" * 70)[1].split())
        self.assertIn(f"Could not save {self.home}/state/activity.json: ", end)
        if number == 1:
            self.assertIn("Cleanup not started", end)
            self.assertIn(NOTHING, end)
            return
        done = [0, 1, 1, 2][number - 2]
        self.assertIn("Cleanup stopped, record not saved", end)
        self.assertRegex(end, rf" \u00b7 {done} items? ")
        self.assertEqual(f"Not started: {2 - done} item" in end, done < 2, end)
        self.assertIn(STALE, end)
        self.assertEqual(REST in end, number < 4, end)
        self.assertNotIn(NOTHING, end)

    def test_a_write_in_small_parts_is_the_same_write(self):
        view, code, edges = self.run_clean(rule("write", "*", 0, "short", 7))
        self.assertGreater(len(edges.applied()), 100)
        self.assertEqual((code, self.states()), (0, ["deleted"] * 2), view.text)

    def test_a_refused_removal_keeps_the_file_and_says_so(self):
        for step, answer, reason in (("claim", errno.EACCES, "stopped at b"), ("claim", errno.ENOSPC, "stopped at b"), ("remove", errno.EPERM, "stopped at b"),
                                     ("remove", errno.EIO, "stopped at b"), ("remove", errno.EBUSY, "in use"), ("remove", errno.EINVAL, "could not check open files")):
            with self.subTest(step=step, answer=answer):
                self.fresh()
                view, code, edges = self.run_clean(rule(step, f"{LIMA}/b", 1, "refuse", answer))
                self.assertEqual((code, edges.applied()), (2, ["refuse"]), view.text)
                # The file has its own name again and the other job went on.
                self.assertEqual(set(self.lost()), {f"{LIMA}/a", REEF, f"{REEF}/data"})
                rows = self.journal()
                self.assertEqual([row["state"] for row in rows], ["partial", "deleted"])
                self.assertTrue(rows[0]["reason"].endswith(reason), rows[0])
                self.assertIn(reason, view.text)

    def test_a_name_that_cannot_be_given_back_is_in_doubt_and_ends_the_run(self):
        view, code, edges = self.run_clean(rule("remove", f"{LIMA}/b", 1, "refuse", errno.EPERM), rule("return", f"{LIMA}/b", 1, "refuse", errno.EIO))
        self.assertEqual((code, edges.applied()), (1, ["refuse"] * 2), view.text)
        gone = self.lost()
        self.assertEqual({name: bool(now) for name, now in gone.items()}, {f"{LIMA}/a": False, f"{LIMA}/b": True})
        rows = self.journal()
        self.assertEqual([row["state"] for row in rows], ["unknown", "not attempted"])
        self.assertIn(os.path.basename(gone[f"{LIMA}/b"]).rsplit("-", 1)[0], rows[0]["reason"])
        self.assertIn("Unconfirmed: 1 item", view.text)
        self.assertIn("Not started: 1 item", view.text)
        self.assertEqual(edges.steps("claim")[-1][1], str(self.home / LIMA / "b"))

    def test_without_a_lock_nothing_starts(self):
        for name, states in (("activity.lock", []), ("operations.lock", ["not attempted"] * 2)):
            with self.subTest(lock=name):
                self.fresh()
                view, code, edges = self.run_clean(rule("lock", name, 1, "refuse", errno.ENOLCK))
                self.assertEqual((code, edges.applied(), self.lost(), self.states()), (1, ["refuse"], {}, states), view.text)
                self.assertRegex(view.text, rf"Could not lock {re.escape(str(self.home))}/\S*{name}: No locks available\. ({NOTHING}|{REST})")
                self.assertNotIn("Unknown error", view.text.split("=" * 70)[1])
        # A signal during the wait is not a refusal. It asks again.
        self.fresh()
        view, code, edges = self.run_clean(rule("lock", "operations.lock", 1, "refuse", errno.EINTR))
        self.assertEqual((code, edges.applied(), self.states()), (0, ["refuse"], ["deleted"] * 2), view.text)


class ItemFaults(unittest.TestCase):
    """The same for one reviewed item, which has a record for every entry."""
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory
    confirm = test_permanent.Permanent.confirm
    CACHE = "app/.pytest_cache"

    def setUp(self):
        self.fresh()

    def fresh(self):
        test_storage.Storage.setUp(self)
        self.plain = dict(self.env)
        self.make(f"{self.CACHE}/CACHEDIR.TAG").write_text("tag")
        self.make(f"{self.CACHE}/one").write_text("fixture")
        self.make("app/.gitignore").write_text(".pytest_cache/\n")
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "app"], check=True, env=self.env)
        self.inventory()

    def attempt(self, *rules):
        edges = Edges(self, self.plain, *rules)
        self.env = edges.env
        try:
            return self.confirm(self.CACHE, "project"), edges
        finally:
            self.env = self.plain

    def left(self):
        folder = self.root / self.CACHE
        return sorted(path.name for path in folder.iterdir()) if folder.exists() else None

    def journal(self):
        file = self.state / "activity.json"
        return json.loads(file.read_text()) if file.exists() else []

    def test_an_end_at_every_step_of_one_item_leaves_its_exact_place(self):
        code, edges = self.attempt()
        self.assertEqual(code, 0, edges.text())
        steps = edges.steps()
        # The plan, the intent, one for each of three entries, and the result.
        self.assertEqual([name for name, _ in steps].count("replace"), 6, steps)
        for number in mine(range(1, len(steps) + 1)):
            with self.subTest(step=number, call=steps[number - 1]):
                self.fresh()
                code, edges = self.attempt(rule("*", "*", number, "kill"))
                self.assertEqual((code, edges.applied()), (KILLED, ["kill"]))
                made = edges.steps()[:-1]
                removed = [os.path.basename(path) for name, path in made if name == "remove"]
                claimed = [os.path.basename(path) for name, path in made if name == "claim"][len(removed):]
                writes = sum(name == "replace" for name, _ in made)
                rows = self.journal()
                self.assertEqual([row["state"] for row in rows], [] if not writes else [["not attempted", "unknown", "unknown", "unknown", "unknown", "deleted"][writes - 1]])
                if removed or claimed:
                    self.assertGreaterEqual(writes, len(removed + claimed) + 2)
                    self.assertLessEqual(rows[0]["completed_entries"], len(removed))
                    self.assertGreaterEqual(rows[0]["completed_entries"], len(removed) - 1)
                if claimed:
                    # The record names the entry and the name it has now.
                    named = rows[0]["reason"].split(" and ", 1)[1].split(". Completed", 1)[0]
                    self.assertTrue(os.path.lexists(named), rows[0])
                    self.assertIn(claimed[0], rows[0]["reason"])
                names = {"CACHEDIR.TAG", "one"} - set(removed) - set(claimed)
                if ".pytest_cache" not in removed + claimed:
                    self.assertEqual({name for name in self.left() if not name.startswith("Drift-review-")}, names)
                left = self.left()
                saves, leftover = unfinished(self.state), check_leftover(self, self.state, edges.steps())
                self.assertEqual(json.loads(self.cli("receipts", "--json")), rows)
                self.cli("review", "--json")
                self.assertEqual(self.left(), left)
                self.assertEqual(unfinished(self.state), saves)
                self.assertTrue((self.root / "app/.gitignore").exists())
                # The next run gets the locks and keeps the old record.
                other = self.make("Downloads/other.txt")
                other.write_text("fixture")
                self.assertEqual(self.confirm("Downloads/other.txt", "personal"), 0)
                self.assertEqual(self.journal()[:len(rows)], rows)
                self.assertEqual(unfinished(self.state), leftover)

    def test_an_item_record_that_cannot_be_saved_stops_the_item(self):
        for number in range(1, 7):
            for how in mine(([rule("write", "*", number, "refuse", errno.ENOSPC)], [rule("write", "*", number, "short", 30), rule("write", "*", number + 1, "refuse", errno.ENOSPC)],
                        [rule("replace", "activity.json", number, "refuse", errno.EIO)])):
                with self.subTest(write=number, how=how):
                    self.fresh()
                    code, edges = self.attempt(*how)
                    self.assertEqual((code, len(edges.applied())), (1, len(how)), edges.text())
                    # The first three writes come before the first removal.
                    self.assertEqual(self.left(), [["CACHEDIR.TAG", "one"], ["one"], [], None][max(0, number - 3)])
                    self.assertEqual([row["state"] for row in self.journal()], [] if number == 1 else ["not attempted"] if number == 2 else ["unknown"])
                    self.assertEqual(unfinished(self.state), {})

    def agent(self, *rules):
        """The same removal for an agent, which gets one JSON object."""
        path = self.CACHE
        plan = json.loads(self.cli("clean", path, "--kind", "project", "--dry-run", "--json"))
        edges = Edges(self, self.plain, *rules)
        run = subprocess.run([BINARY, "clean", path, "--kind", "project", "--apply", "--json", "--confirm", plan["confirmation"]],
                             env=edges.env, capture_output=True, text=True, timeout=30)
        self.assertEqual((edges.applied(), run.stderr), (["refuse"] * len(rules), ""), run)
        return run.returncode, json.loads(run.stdout)

    def test_an_agent_learns_what_is_gone_when_a_record_is_not_saved(self):
        names = [["CACHEDIR.TAG", "one"], ["CACHEDIR.TAG", "one"], ["CACHEDIR.TAG", "one"], ["one"], [], None]
        ends = [None, ("not attempted", 0), ("not attempted", 0), ("partial", 1), ("partial", 2), ("deleted", 3)]
        for number in range(1, 7):
            for how in mine((rule("replace", "activity.json", number, "refuse", errno.ENOSPC), rule("sync", "/state", number, "refuse", errno.EIO), rule("record", "activity.lock", number, "refuse", errno.EIO))):
                with self.subTest(write=number, how=how):
                    self.fresh()
                    code, result = self.agent(how)
                    self.assertEqual((code, result["accepted"], result["saved"], result["failed"]), (1, number > 1, False, True), result)
                    self.assertEqual(result["done"], number == 6)
                    self.assertEqual(self.left(), names[number - 1])
                    self.assertEqual([(row["state"], row["completed_entries"]) for row in result["outcomes"]], [ends[number - 1]] if number > 1 else [])
                    self.assertIn(f"Could not save {self.state}/activity.json: ", result["reason"])
                    self.assertTrue(result["reason"].endswith(STALE if number > 1 else NOTHING), result)
        for name in ("activity.lock", "operations.lock"):
            with self.subTest(lock=name):
                self.fresh()
                code, result = self.agent(rule("lock", name, 1, "refuse", errno.ENOLCK))
                self.assertEqual((code, result["saved"], result["failed"], result["done"]), (1, True, True, 0), result)
                self.assertRegex(result["reason"], rf"^Could not lock /\S*/{name}: No locks available\. ({NOTHING}|{REST})$")
                self.assertEqual(self.left(), names[0])

    def test_a_lock_with_a_second_name_is_not_written(self):
        for lock in (self.state / "activity.lock", self.home / ".config/drift/operations.lock"):
            with self.subTest(lock=lock.name):
                self.fresh()
                lock = (self.state if lock.name == "activity.lock" else self.home / ".config/drift") / lock.name
                other = self.make("Documents/thesis.txt")
                lock.parent.mkdir(parents=True, exist_ok=True)
                lock.unlink(missing_ok=True)
                os.link(other, lock)
                code, result = self.agent()
                self.assertEqual((code, result["failed"], result["done"], self.left()), (1, True, 0, ["CACHEDIR.TAG", "one"]), result)
                self.assertIn(f"because {lock} has a second name.", result["reason"])
                self.assertEqual(other.stat().st_size, 0)

    def test_purge_says_first_that_its_record_is_behind(self):
        for number, state in ((1, None), (2, "not attempted"), (4, "partial"), (6, "deleted")):
            with self.subTest(write=number):
                self.fresh()
                edges = Edges(self, dict(self.plain, TERM="xterm-256color"), rule("replace", "activity.json", number, "refuse", errno.ENOSPC))
                view = Session(self, edges.env, BINARY, "purge")
                view.expect("q quit", b" ").expect("\u25cf", b"\r").expect("to cancel")
                phrase = re.findall(r"DELETE \d+", view.text)[-1]
                os.write(view.fd, phrase.encode() + b"\n")
                self.assertEqual((view.finish(), edges.applied()), (1, ["refuse"]), view.text)
                end = view.text.split("to cancel")[-1]
                self.assertIn(f"Could not save {self.state}/activity.json: No space left on device. {STALE if state else NOTHING}", end)
                self.assertEqual("Deleted 1 of 1" in end, state == "deleted", end)
                if state:
                    self.assertLess(end.index(STALE), end.index(state), end)


class SettingsFaults(unittest.TestCase):
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make

    def test_a_rule_is_saved_whole_or_not_at_all(self):
        test_storage.Storage.setUp(self)
        first, second = self.make("first/a").parent, self.make("second/a").parent
        self.cli("protect", first)
        file = self.home / ".config/drift/rules.json"
        saved = file.read_bytes()

        def protect(*rules):
            file.write_bytes(saved)
            edges = Edges(self, self.env, *rules)
            return subprocess.run([BINARY, "protect", second], env=edges.env, capture_output=True, text=True, timeout=30).returncode, edges
        code, edges = protect()
        self.assertEqual(code, 0)
        done, steps = file.read_bytes(), edges.steps()
        self.assertEqual([row["path"] for row in json.loads(done)["protected"]], [str(first), str(second)])
        at = [name for name, _ in steps].index("replace") + 1
        for number in range(1, len(steps) + 1):
            with self.subTest(step=number, call=steps[number - 1]):
                code, edges = protect(rule("*", "*", number, "kill"))
                self.assertEqual((code, edges.applied()), (KILLED, ["kill"]))
                self.assertEqual(file.read_bytes(), saved if number <= at else done)
                leftover = check_leftover(self, file.parent, edges.steps())
                self.cli("settings", "--json")
                self.assertEqual(protect()[0], 0)
                self.assertEqual((file.read_bytes(), unfinished(file.parent)), (done, leftover))
                for name in leftover:
                    (file.parent / name).unlink()
        for how in ([rule("write", "*", 1, "refuse", errno.ENOSPC)], [rule("write", "*", 1, "short", 20), rule("write", "*", 2, "refuse", errno.ENOSPC)],
                    [rule("sync", "*", 1, "refuse", errno.EIO)], [rule("replace", "rules.json", 1, "refuse", errno.EIO)]):
            with self.subTest(how=how):
                code, edges = protect(*how)
                self.assertEqual((code, len(edges.applied())), (1, len(how)))
                self.assertEqual(file.read_bytes(), saved)

    def test_every_command_that_saves_a_rule_names_the_lock(self):
        test_storage.Storage.setUp(self)
        folder = self.make("first/a").parent
        detectors = self.make("detectors.json")
        detectors.write_text("[]")
        lock = f"{self.home}/.config/drift/operations.lock"
        for command, file in ((("protect", folder), "rules.json"), (("settings", "--add", folder), "rules.json"), (("scan", "--json", "--detectors", detectors), None)):
            for how, said in ((rule("lock", "operations.lock", 1, "refuse", errno.ENOLCK), f"Could not lock {lock} · No locks available\n"),
                              (rule("record", "operations.lock", 1, "refuse", errno.EDQUOT), " · Disk quota exceeded\n")):
                with self.subTest(command=command[0], how=how):
                    before = {path.name for path in Path(lock).parent.iterdir()} if Path(lock).exists() else set()
                    edges = Edges(self, self.env, how)
                    run = subprocess.run([BINARY, *command], env=edges.env, capture_output=True, text=True, timeout=30)
                    self.assertEqual((run.returncode, run.stdout, edges.applied()), (1, "", ["refuse"]), run)
                    self.assertIn(said, run.stderr)
                    if "record" in how:
                        self.assertRegex(run.stderr, rf"Could not save {re.escape(str(self.home))}/.config/drift/{file or r'detectors-[0-9]+.json'} · ")
                    self.assertLessEqual({path.name for path in Path(lock).parent.iterdir()} - before, {"operations.lock"})


if __name__ == "__main__":
    unittest.main()
