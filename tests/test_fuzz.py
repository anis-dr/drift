"""Hostile keys, replies and file names against the release binary.

Every case comes from a seed and a number, so a failure can be made again:

  python3 tests/test_fuzz.py keys 2583 17          one case, with its input
  python3 tests/test_fuzz.py answers 9 0 300       a longer search

What a case must do is decided here a second time, from the documentation and
without any code of Drift. tests/fuzz_corpus.json holds single inputs with the
answer written next to them. Add every input that ever failed to it. Generated
settings, names and paths are native tests. Generated answers also run
as whole commands in tests/native/answers_tests.blood."""
import contextlib
import errno
import itertools
import json
import os
from pathlib import Path
import random
import re
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from case import Waited
from edges import Edges, rule
from machine import Machine, READY, Session, WAIT
from pool import mine
from test_cli import BINARY

SEED = 2583
ANSWERS = 30
# Seconds for one session, whatever it does. An ordinary one takes about one.
LIMIT_RUN = 30
CORPUS = json.loads(Path(__file__).with_name("fuzz_corpus.json").read_text())
LOG = "Library/Logs/VLC/run.log"


def hidden(name):
    """Characters that steer a terminal or turn the reading direction."""
    return any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0x202a <= ord(c) <= 0x202e or 0x2066 <= ord(c) <= 0x2069 for c in name)


# A key that the terminal itself takes away, stops or holds never reaches
# Drift: ^O ^Q ^S ^T ^V ^Y ^Z and ^\.
TAKEN = {0x0f, 0x11, 0x13, 0x14, 0x16, 0x19, 0x1a, 0x1c}
# Keys at the choices of Clean, sent at once. Only a Return by itself chooses,
# so none of these with more than one key does.
STROKES = (b"j", b"j", b"k", b"\x1b[A", b"\x1b[B", b"\x1bOB", b"\r", b"\r", b"\r\r\r\r", b"\n", b"yes\r", b"YES", b"y", b"Y\r", b" ", b"\t", b"\x7f", b"\x08", b"1", b"e", b"\xff", b"\xc3\xa9", b"\x00", b"DELETE 1\r",
           b"\x1b[200~\r", b"\x1b[200~yes\x1b[201~\r", b"\x1b[C", b"\x1b[13~", b"\x1b[13u", b"\x1bOM", b"\x1b]0;x\x07", b"jjjjj", b"kkkkk")
LEAVES = (b"q", b"Q", b"\x03", b"\x04", b"\x1b")
ROWS = ("Clean now", "Customize cleanup", "Cancel")


def draw_strokes(seed, number):
    """Keys sent at once, and the last of them may leave."""
    pick = random.Random(f"answer {seed} {number}")
    turns = []
    for _ in range(8):
        keys = b"".join(pick.choices(STROKES, k=pick.choice((1, 2, 2, 3, 5))))
        for _ in range(pick.choice((0, 0, 1, 2))):
            at = pick.randrange(len(keys) + 1)
            keys = keys[:at] + bytes([pick.randrange(256)]) + keys[at:]
        # What follows a key that opens a list belongs to that list, and the
        # ones that leave are drawn on their own.
        keys = bytes(c for c in keys[:90] if c not in TAKEN and c not in b"qQdD\x03\x04")
        # By itself a Return is an answer and an Escape leaves.
        turns.append(b"-" + keys + b"-" if keys in (b"", b"\r", b"\n") or stroke(0, keys)[1] else keys)
    if pick.random() < .4:
        turns.append(b"".join(pick.choices(STROKES, k=2)) + pick.choice(LEAVES))
    return turns + [b"\r"]


def stroke(row, keys, decoded=None):
    """The choice that is marked after these keys, and what else they did. An Escape takes up to 32 more bytes with it that came at once."""
    if 3 in keys:
        return row, "interrupted"
    # Drift leaves ICRNL on. The terminal translates CR to LF before
    # Drift reads a key, even in a paste or at the final Return.
    keys = keys.replace(b"\r", b"\n")
    at = 0
    while at < len(keys):
        key = keys[at]
        at += 1
        if key == 27:
            rest = keys[at:at + 32]
            at += 32
            if not rest:
                return row, "cancelled"
            key = {b"[A": ord("k"), b"OA": ord("k"), b"[B": ord("j"), b"OB": ord("j")}.get(rest[:2], 0)
        if decoded is not None:
            decoded.append(key)
        if keys == b"\n":
            return row, "chosen"
        if key in b"qQ\x04":
            return row, "cancelled"
        if key in b"dD":
            return row, "details"
        row = max(0, row - 1) if key == ord("k") else min(len(ROWS) - 1, row + 1) if key == ord("j") else row
    return row, None


def answer_trials():
    """Keep the raw groups for the terminal. For turns ending on Clean now
    or Cancel, save every decoded group including the separate Return."""
    for number in range(ANSWERS):
        turns = draw_strokes(SEED, number)
        row, groups = 0, []
        for keys in turns:
            group = []
            row, left = stroke(row, keys, group)
            groups.append(group)
            if left:
                if left == "chosen" and row != 1:
                    yield dict(number=number, groups=groups, choice=ROWS[row])
                break


# What each screen shows once it takes keys.
SCREENS = (((), "Quit"), (("usage",), "refresh"), (("storage",), "inspect"), (("review",), "review"), (("purge",), "0 selected"), (("clean",), "Cancel"),
           (("clean", "--exclusions"), "Enter save"), (("uninstall",), "Cancel"), (("optimize",), "Enter to cancel"), (("status",), "Refresh"))
# No y. Without it nothing can be confirmed, so any removal is an accident. A
# Return by itself chooses in Clean, so there it comes with one behind it.
KEYS = [bytes([c]) for c in b"   \r\r\r\rjjjjkkhlaaeeffggmmnnoopprrssttuuvvwwxxzzEAMRSTUVY0123456789/?+-[]\x7f\t\tq\x1b"] + [
    b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D", b"\x1b[5~", b"\x1b[6~", b"\x1b[H", b"\x1b[3~", b"\x1b[200~/tmp\x1b[201~", b"\x1b[200~\x1b[201~", b"\x1b[", b"\x1b]0;x\x07", b"\x1b[999;999R",
    b"\xc3\xa9", b"\xff", b"\x00", b"\xf0\x9f", b"\x1b[<0;5;5M", b"DELETE \r", b"DELETE 1\r"]


def draw_keys(seed, number):
    pick = random.Random(f"keys {seed} {number}")
    screen, shown = SCREENS[number % len(SCREENS)]
    # Every second round starts to type before the screen is there.
    chunks = [b"".join(pick.choices(KEYS, k=pick.choice((1, 1, 2, 5)))) for _ in range(pick.randrange(8, 24))]
    if screen == ("clean",):
        chunks = [keys * 2 if keys == b"\r" else keys for keys in chunks]
    return screen, "" if number // len(SCREENS) % 2 else shown, chunks


def type_until_it_ends(run, shown, chunks):
    """These keys, and then ^C until the program is gone. The limit of the
    session ends one that stays, also while it keeps drawing. Says whether a ^C
    was sent."""
    run.expect(shown)
    stopped = False
    for chunk in itertools.chain(chunks, itertools.repeat(b"\x03")):
        try:
            run.send(chunk)
        except OSError as error:
            if error.errno != errno.EIO:
                raise
            break
        stopped = stopped or b"\x03" in chunk
        pause = time.monotonic() + .5
        while time.monotonic() < pause and select.select([run.fd], [], [], .02)[0]:
            if not run.read(1):
                run.finish()
                return stopped
    run.finish()
    return stopped


def ended_well(code, raw, stopped):
    """Whether a session ended by itself and left a terminal that works. If the
    test sent a ^C, it can come after Drift has given the terminal back, while
    the process is still going away. Then it ends it like any other program, and
    only then does the terminal show ^C. Without one, SIGINT is a failure."""
    back = all(raw.rfind(off) >= raw.rfind(on) for on, off in ((b"\x1b[?25l", b"\x1b[?25h"), (b"\x1b[?1049h", b"\x1b[?1049l")))
    states = Session.STATUS.findall(raw)
    idle = not states or not states[-1].startswith(b"working")
    return back and idle and (code in (0, 1, 2, 130) or stopped and code == -signal.SIGINT and raw.endswith(b"^C"))


@contextlib.contextmanager
def scope():
    """Processes, terminals and folders of one case end with that case, so a
    search of any length holds no more than one of each."""
    case = unittest.TestCase()
    try:
        yield case
    finally:
        # Not an assert statement, which python -O leaves out with its call.
        if not case.doCleanups():
            raise AssertionError("a case left something behind")


class Fuzz(unittest.TestCase):
    maxDiff = None

    def machine(self, case=None):
        temporary = tempfile.TemporaryDirectory()
        (case or self).addCleanup(temporary.cleanup)
        machine = Machine(temporary.name)
        return machine

    def drift(self, machine, *argv):
        return subprocess.run([BINARY, *argv], env=machine.environment(), cwd=machine.home, capture_output=True, timeout=30)

    def quiet(self, output):
        """Nothing that a file name brought along may reach the terminal."""
        found = {c for c in output.decode("utf-8") if hidden(c) and c != "\n"}
        self.assertEqual(found, set())

    def printed(self, machine, *argv, status=0):
        """The lines of a page for people. Printing nothing is not safe, it is
        broken, so every caller also says what the page has to hold."""
        result = self.drift(machine, *argv)
        self.assertEqual((result.returncode, result.stderr), (status, b""), argv)
        self.quiet(result.stdout)
        # Python also ends a line at characters that a name can hold.
        return result.stdout.decode().split("\n")

    def names_shown(self, machine, names, ready, status):
        """Usage names every folder, and the dry run of Clean every one it would
        take, with a mark for each hidden character. Up to twelve of them have
        a line of their own."""
        shown = lambda names: sorted("".join("?" if hidden(c) else c for c in name) for name in names)
        rows = [re.fullmatch(r".{34}[\u25ae\u00b7]{12}  (.*)/", line) for line in self.printed(machine, "usage", "Library/Caches")]
        self.assertEqual(sorted(row[1] for row in rows if row), shown(names))
        rows = [re.fullmatch(r" {6}~/Library/Caches/(.*) \u00b7 \S+", line) for line in self.printed(machine, "clean", "--dry-run", status=status)]
        self.assertEqual(sorted(row[1] for row in rows if row), shown(ready))

    def untouched(self, machine, before):
        self.assertEqual(machine.everything(), before)
        self.assertFalse((machine.home / "state/activity.json").exists())

    # Answers

    def check_answers(self, seed, number):
        """The choices of Clean, until a key leaves or a Return chooses."""
        if not hasattr(self, "shared"):
            self.shared = self.machine()
        turns = draw_strokes(seed, number)
        self.clean_answers(self.shared, turns)
        return turns

    def clean_answers(self, machine, turns, prefixes=()):
        """What these keys did, each turn sent at once and read before the
        next. Without an end it is the choice that is marked."""
        log = machine.home / LOG
        record = machine.home / "state/activity.json"
        record.unlink(missing_ok=True)
        if not log.exists():
            machine.file(LOG)
        before = machine.everything()
        row, left = 0, None
        with scope() as case:
            run = Session(case, machine.environment(), BINARY, "clean", limit=LIMIT_RUN)
            # Moving and leaving work as soon as the choices appear. Wait
            # for consent to be possible even for the two encoded Returns.
            if not prefixes and len(turns) == 1 and all(key in b"jkdDqQ\x03\x04\x1b" for key in turns[0]):
                run.first(WAIT, READY)
            else:
                run.ask()
            # Each sequence starts on Clean now with Return enabled. Moving
            # back to the first row alone would leave a paste on cooldown.
            for trial in prefixes:
                number = trial["number"]
                again = f"python3 tests/test_fuzz.py answers {SEED} {number}"
                for keys in draw_strokes(SEED, number)[:-1]:
                    run.send(keys).taken()
                    self.assertEqual(run.states[-1], "blocked:kind=permission", again)
                self.assertEqual(run.choice, trial["choice"], again)
                run.send(b"kk").taken().ask()
                self.assertEqual(run.choice, ROWS[0], again)
            for index, keys in enumerate(turns):
                if keys in (b"\r", b"\n"):
                    if index:
                        run.ask()
                    self.assertEqual(run.choice, ROWS[row], turns)
                run.send(keys).taken()
                row, left = stroke(row, keys)
                if left in ("details", "chosen"):
                    run.answered = len(run.raw)
                if left == "details":
                    run.expect("Enter back", b"\x1b").ask()
                elif left == "chosen" and ROWS[row] == "Customize cleanup":
                    run.expect("Exclusions").expect("Esc back", b"\x1b").ask()
                elif left:
                    break
                left = None
            else:
                self.assertEqual(run.choice, ROWS[row], turns)
                run.send(b"\x03")
            code = run.finish()
        said = ROWS[row] if left is None else left
        if left == "chosen":
            said = "removed" if row == 0 else "cancelled"
        if said == "removed":
            self.assertIn("Cleanup complete", run.text)
            self.assertFalse(log.exists())
            entry, = json.loads(record.read_text())
            self.assertEqual((entry["state"], entry["items"]), ("deleted", [LOG]))
            del before[LOG]
            self.assertEqual({k: v for k, v in machine.everything().items() if k != LOG}, before)
        else:
            self.assertIn("Cleanup cancelled", run.text, turns)
            self.assertEqual(code, 130 if left in (None, "interrupted") else 0)
            self.untouched(machine, before)
        self.assertNotEqual(run.states[-1], "working")
        self.assertGreater(run.raw.rfind(b"\x1b[?25h"), run.raw.rfind(b"\x1b[?25l"))
        return said

    # Every screen

    def check_keys(self, seed, number):
        """Random keys on every screen. Nothing is confirmed, so nothing may
        change, and every screen can still be left."""
        screen, shown, chunks = draw_keys(seed, number)
        with scope() as case:
            self.keys(case, screen, shown, chunks)
        return screen, chunks

    def keys(self, case, screen, shown, chunks):
        machine = self.machine(case)
        machine.maintenance()
        for path in ("Library/Caches/one/data", LOG, "Downloads/old.dmg", "Downloads/film.mp4", "site/node_modules/a/index.js", "Library/Application Support/App/data"):
            machine.file(path)
        (machine.home / "site/package.json").write_text("{}")
        app = machine.file("Applications/Test.app/Contents/Info.plist")
        app.write_text('<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>test.app</string><key>CFBundlePackageType</key><string>APPL</string></dict></plist>')
        before = machine.everything()
        # Optimize only works on a whole account, which here is the fixture.
        env = machine.environment(**({} if screen == ("optimize",) else {"DRIFT_ROOT": str(machine.home)}))
        edges = Edges(case, env, rule("spawn", "/open", 0, "refuse", errno.ENOENT))
        run = Session(case, edges.env, BINARY, *screen, rows=30, cols=100, limit=LIMIT_RUN, unread=True)
        stopped = type_until_it_ends(run, shown, chunks)
        self.assertTrue(ended_well(run.code, run.raw, stopped), (run.code, stopped, run.raw[-2000:]))
        self.untouched(machine, before)
        started = {path for _, path in edges.steps("spawn") if not path.startswith(str(machine.root))}
        # These only answer questions. Finder is refused above.
        self.assertLessEqual(started, {"/usr/bin/open", "/usr/bin/git", "/usr/bin/pgrep", "/usr/sbin/lsof", "/usr/bin/hdiutil"})

    # The part that every release runs

    def test_file_names_from_the_corpus(self):
        machine = self.machine()
        for row in CORPUS["names"]:
            machine.file(f"Library/Caches/{row['name']}/data")
        listed = self.drift(machine, "clean", "--json")
        seen = {entry["relative"].removeprefix("Library/Caches/") for entry in json.loads(listed.stdout)["entries"] if entry["eligible"]}
        self.assertEqual(seen, {row["name"] for row in CORPUS["names"] if row["offered"]})
        self.names_shown(machine, os.listdir(machine.home / "Library/Caches"), seen, listed.returncode)

    def test_a_path_is_taken_as_it_was_typed(self):
        """Native tests start after the arguments were read."""
        machine = self.machine()
        exact = "Library/Caches/one"
        machine.file(f"{exact}/data")
        before = machine.everything()
        close = (f"{exact} ", f" {exact}", f"{exact}/", f"{exact}/.", f"{exact}/../one", "Library//Caches/one", "Library/Caches/*", f"{exact}\n", f"{exact}\x1b[2J", f"{exact}\u202e", exact.upper(), str(machine.home / exact))
        for path in (exact, *close):
            with self.subTest(path=path):
                result = self.drift(machine, "clean", path, "--kind", "cache", "--json")
                self.quiet(result.stderr)
                self.assertEqual(json.loads(result.stdout)["eligible"], path == exact)
        self.untouched(machine, before)

    def test_only_a_return_by_itself_answers_the_question(self):
        trials = list(answer_trials())
        saved = Path(__file__).with_name("native") / "answers.json"
        self.assertEqual(json.loads(saved.read_text()), trials)
        # A sequence can need two seconds to accept Return again. Five per
        # terminal leaves room for the scan and removal within LIMIT_RUN.
        batches = []
        for choice in (ROWS[0], ROWS[2]):
            matching = [trial for trial in trials if trial["choice"] == choice]
            for start in range(0, len(matching), 5):
                *prefixes, last = matching[start:start + 5]
                batches.append((last["number"], prefixes, choice == ROWS[0]))
        covered = {trial["number"] for trial in trials}
        batches.extend((i, [], False) for i in range(ANSWERS) if i not in covered)
        machine = self.machine()
        held = len(os.listdir("/dev/fd"))
        for number, prefixes, removes in mine(batches):
            with self.subTest(again=f"python3 tests/test_fuzz.py answers {SEED} {number}"):
                said = self.clean_answers(machine, draw_strokes(SEED, number), prefixes)
                self.assertEqual(said == "removed", removes)
                self.assertEqual(len(os.listdir("/dev/fd")), held)

    def test_answers_from_the_corpus(self):
        machine = self.machine()
        for row in mine(CORPUS["answers"]):
            with self.subTest(row["why"]):
                keys = row["keys"].encode("latin-1")
                self.assertEqual(self.clean_answers(machine, [keys]), row["says"])

    def test_words_close_to_the_confirmation_are_refused(self):
        """Every reply is also typed in commands_tests.blood, without a terminal."""
        machine = self.machine()
        machine.file(LOG)
        before = machine.everything()
        for kind, edit in itertools.product(("cache", "junk"), (lambda words: f" {words}", lambda words: f"{words} ", str.swapcase)):
            command = ("clean", LOG, "--kind", kind, "--apply")
            phrase = json.loads(self.drift(machine, *command[:4], "--json").stdout)["confirmation"]
            with self.subTest(kind=kind, close=edit(phrase)):
                self.assertEqual(self.drift(machine, *command, "--json", f"--confirm={edit(phrase)}").returncode, 1)
                with scope() as case:
                    run = Session(case, machine.environment(), BINARY, *command, limit=LIMIT_RUN).expect("to cancel")
                    shown = re.search(r"Type (DELETE \d+|yes) to", run.text)[1]
                    run.send(edit(shown).encode() + b"\n")
                    self.assertEqual(run.finish(), 1, run.text)
                self.untouched(machine, before)

    def test_random_keys_on_every_screen_change_nothing(self):
        opened, closed = b"\x1b[?1049h\x1b[?25l", b"\x1b[?25h\x1b[?1049l"
        working = b"\x1b]7501;state=working:app=drift\x1b\\"
        for code, raw, good in ((0, opened + closed, True), (130, b"", True), (-2, opened + closed + b"^C", True), (-2, opened + closed, False),
                                (-2, opened + b"^C", False), (0, opened, False), (-2, b"\x1b[?25l^C", False), (-2, opened + b"\x1b[?25h^C", False),
                                (-2, working + b"^C", False), (-6, opened + closed + b"^C", False), (-15, closed, False), (3, closed, False)):
            self.assertEqual(ended_well(code, raw, True), good, (code, raw))
            # Without a ^C from here, the same ending is only good without the signal.
            self.assertEqual(ended_well(code, raw, False), good and code >= 0, (code, raw))
        held = []
        for number in mine(range(40)):
            with self.subTest(again=f"python3 tests/test_fuzz.py keys {SEED} {number}"):
                self.check_keys(SEED, number)
            held.append(len(os.listdir("/dev/fd")))
        self.assertEqual(held[-1], held[0], "open files must not grow with the number of cases")


class Limit(unittest.TestCase):
    """A session that hangs ends at its limit, is reaped and says so."""

    def ends(self, script, use, limit=1):
        held, at = len(os.listdir("/dev/fd")), time.monotonic()
        with scope() as case:
            run = Session(case, dict(os.environ), "/bin/sh", "-c", script, limit=limit)
            with self.assertRaisesRegex(Waited, f"still running after {limit}s"):
                use(run)
            self.assertLess(time.monotonic() - at, limit + 2)
            self.assertEqual(run.code, -9)
            with self.assertRaises(ProcessLookupError):
                os.kill(run.pid, 0)
        self.assertEqual(len(os.listdir("/dev/fd")), held)

    def test_a_program_that_never_stops_drawing(self):
        draws = "trap '' INT HUP TERM; stty -isig; while :; do printf 'frame\\r'; done"
        self.ends(draws, lambda run: run.expect("never shown"))
        self.ends(draws, lambda run: run.finish())
        self.ends(draws, lambda run: type_until_it_ends(run, "frame", [b"j", b"k"] * 9))

    def test_a_program_that_never_reads_or_answers(self):
        sleeps = "trap '' INT HUP TERM; stty raw -isig -echo; echo ready; while :; do sleep 9; done"
        self.ends(sleeps, lambda run: run.expect("ready").send(b"j" * 100000))
        self.ends(sleeps, lambda run: type_until_it_ends(run, "ready", [b"j"]))

    def test_a_late_control_c_hides_no_missing_restoration(self):
        """A ^C after the program gave the terminal back, and before anybody
        read that. With unread, only a program that did not do it fails."""
        back = r"printf '\033[?25h\033[?1049l'; "
        for given, unread, good in ((back, True, True), ("", True, False), (back, False, False)):
            with self.subTest(given=given, unread=unread), scope() as case, tempfile.TemporaryDirectory() as folder:
                def after(name):
                    return f'while [ ! -e "{folder}/{name}" ]; do sleep .01; done; '

                def until(done):
                    while not done():
                        self.assertGreater(run.left(), 0)
                        time.sleep(.005)
                script = rf"""trap "" INT; printf '\033[?1049h\033[?25lframe'; {after("read")}{given}: > "{folder}/written"; {after("typed")}"""
                run = Session(case, dict(os.environ), "/bin/sh", "-c", script, unread=unread)
                run.expect("frame")
                Path(folder, "read").touch()
                until(Path(folder, "written").exists)
                run.send(b"\x03")
                until(lambda: not run.waiting)
                Path(folder, "typed").touch()
                self.assertEqual(run.finish(), 0)
                self.assertEqual(ended_well(run.code, run.raw, True), good, run.raw)

    def test_a_program_that_closes_its_terminal_and_stays(self):
        self.ends("trap '' HUP; exec 0<&- 1>&- 2>&-; while :; do /bin/sleep 9; done", lambda run: run.finish())


def main(name, seed, first, last=None):
    case = Fuzz()
    try:
        for number in range(int(first), int(last or int(first) + 1)):
            try:
                found = getattr(case, f"check_{name}")(int(seed), number)
            except BaseException:
                print(f"python3 tests/test_fuzz.py {name} {seed} {number}", file=sys.stderr)
                raise
        print(repr(found) if last is None else f"{number + 1 - int(first)} cases")
    finally:
        case.doCleanups()


if __name__ == "__main__":
    main(*sys.argv[1:]) if len(sys.argv) in (4, 5) else print(__doc__)
