"""Hostile settings, file names, paths and keys against the release binary.

Every case comes from a seed and a number, so a failure can be made again:

  python3 tests/test_fuzz.py settings 2583 417          one case, with its input
  python3 tests/test_fuzz.py settings 9 0 100000        a longer search

What a case must do is decided here a second time, from the documentation and
without any code of Drift. tests/fuzz_corpus.json holds single inputs with the
answer written next to them. Add every input that ever failed to it."""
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
import unicodedata
import unittest

from edges import Edges, rule
from machine import Machine, Session
from test_cli import BINARY

SEED = 2583
# Seconds for one session, whatever it does. An ordinary one takes about one.
LIMIT_RUN = 30
CORPUS = json.loads(Path(__file__).with_name("fuzz_corpus.json").read_text())
LOG = "Library/Logs/VLC/run.log"
# Drift reads at most this much, and nests at most this deep.
LIMIT, DEPTH = 2097152, 64
NAMES = ("job:lima-download-cache", "job:vlc-cache", "job:npm-cache", "job:other-app-caches", "job:system-crash-reports", "task:databases")
PATHS = ("path:/etc/passwd", "path:Library/Caches/app", "path:.npm", "path:a b", "path:caf\u00e9", "path:cafe\u0301", "path:/Library/Logs/x.log", "path:job:npm-cache", "path:\U0001f980/x")
WRONG = ("lima-download-cache", "job:", "job:LIMA-download-cache", " job:vlc-cache", "job:databases", "task:vlc-cache", "path:", "path:/", "path:~/x", "path:~", "path:a//b", "path:a/",
         "path:../x", "path:a/./b", "path:.git/x", "path:.Trash", "path:a\nb", "path:a\u202eb", "path:\x1b[2J", "", "path://etc", "path:/etc/")
TOKENS = (b"{", b"}", b"[", b"]", b",", b":", b'"', b"\\", b"null", b"true", b"-1", b"1e9", b"0.5", b"18446744073709551616", b"\\u0000", b"\\ud800", b"\x00", b"\xff", b"\xc0\xaf",
          b"\xef\xbb\xbf", b"\n", b" ", b"/*", b"NaN", b'"excluded"', b'"protected":[]', b'"Excluded"', b"\\u0065")


class Refused(Exception):
    pass


def path_allowed(path):
    """The documented format of a saved location, written down again."""
    if any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0x202a <= ord(c) <= 0x202e or 0x2066 <= ord(c) <= 0x2069 for c in path):
        return False
    if path == "~" or path.startswith("~/"):
        return False
    return all(part not in ("", ".", "..", ".git", ".Trash") for part in path.removeprefix("/").split("/"))


def pairs(rows):
    if len({key for key, _ in rows}) != len(rows):
        raise Refused("a repeated entry")
    return dict(rows)


def no_constant(text):
    raise Refused(text)


def depth(value):
    inner = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return 1 + max(map(depth, inner), default=0) if isinstance(value, (dict, list)) else 0


def whole(text):
    """Half of a surrogate pair names no file. Drift reads it as U+FFFD."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def settings(data):
    """What these bytes say, or Refused. Python reads the JSON, and the rules
    about its content are written here from the documentation."""
    if len(data) > LIMIT:
        raise Refused("too long")
    try:
        body = json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_constant=no_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise Refused(error)
    if depth(body) > DEPTH or not isinstance(body, dict) or not set(body) <= {"protected", "locations", "excluded"}:
        raise Refused("not settings")
    found = {"protected": [], "locations": [], "excluded": []}
    for name in ("protected", "locations"):
        for row in checked(body.get(name, []), list):
            # All three are required, so a misspelled one cannot get lost. Any
            # further entry of a location says nothing and is not read.
            if not {"path", "device", "inode"} <= set(checked(row, dict)) or not checked(row["path"], str).startswith("/"):
                raise Refused("not a location")
            if not 0 <= checked(row["device"], int) < 2**64 or not 0 < checked(row["inode"], int) < 2**64:
                raise Refused("not an identity")
            found[name].append(dict(path=whole(row["path"]), device=row["device"], inode=row["inode"]))
    for rule in checked(body.get("excluded", []), list):
        rule = whole(checked(rule, str))
        if rule not in NAMES and not (rule.startswith("path:") and path_allowed(rule[5:])):
            raise Refused("not a rule")
        found["excluded"].append(rule)
    return found


def checked(value, kind):
    if type(value) is not kind:
        raise Refused(f"not {kind.__name__}")
    return value


def draw_settings(seed, number):
    """Whole settings, and settings that something damaged."""
    pick = random.Random(f"settings {seed} {number}")
    body = {}
    for name in pick.sample(("protected", "locations", "excluded"), pick.randrange(4)):
        if name == "excluded":
            body[name] = [pick.choice(WRONG if pick.random() < .12 else NAMES + PATHS) for _ in range(pick.randrange(5))]
        else:
            body[name] = [dict(path=pick.choice(("/a", "/Users/x/b c", "/\u00e9", "a", "")[:3 if pick.random() < .9 else 5]), device=pick.choice((0, 1, 2**32, 2**64 - 1)),
                               inode=pick.choice((1, 7, 2**64 - 1)) if pick.random() < .9 else 0) for _ in range(pick.randrange(3))]
    data = json.dumps(body, ensure_ascii=pick.random() < .5, indent=pick.choice((None, None, 1))).encode("utf-8", "surrogatepass")
    for _ in range(pick.choice((0, 0, 1, 1, 2, 5))):
        data = damage(pick, data)
    return data


def damage(pick, data):
    at, end = sorted((pick.randrange(len(data) + 1), pick.randrange(len(data) + 1)))
    end = min(end, at + 24)
    return pick.choice((lambda: data[:at], lambda: data[:at] + data[end:], lambda: data[:end] + data[at:], lambda: data[:at] + pick.choice(TOKENS) + data[at:],
                        lambda: data[:at] + pick.choice(TOKENS) + data[end:], lambda: data[:at] + bytes([pick.randrange(256)]) + data[at + 1:]))()


def hidden(name):
    """Characters that steer a terminal or turn the reading direction."""
    return any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0x202a <= ord(c) <= 0x202e or 0x2066 <= ord(c) <= 0x2069 for c in name)


PIECES = ("a", "B", "7", " ", "-", "~", "'", '"', "\\", "$(id)", "*", "?", "%s", ";", "&", "|", "#", ":", "job:npm-cache", "path:", "\u00e9", "e\u0301", "\u00df", "\u0130", "\u200d", "\ufeff", "\u2028",
          "\U0001f980", "\u4e2d", "Drift", "=", ",", "{", "<b>", "null")
CONTROLS = ("\n", "\r", "\t", "\x1b[2J", "\x1b]0;x\x07", "\x08", "\x7f", "\u009b2J", "\u202e", "\u2066", "\u0085")


def offered(name):
    """Clean takes any plain folder of an unknown app, but never its own or a
    lock file of Office. It also leaves a name that is only a byte order mark,
    which macOS compares as empty."""
    return not hidden(name) and not name.startswith((".", "~$")) and not name.lower().startswith("drift") and name != "\ufeff"


def draw_name(pick):
    name = "".join(pick.choice(PIECES) for _ in range(pick.randrange(1, 6)))
    if pick.random() < .25:
        at = pick.randrange(len(name) + 1)
        name = name[:at] + pick.choice(CONTROLS) + name[at:]
    if pick.random() < .1:
        name = "." + name
    if pick.random() < .05:
        name *= 40
    while len(name.encode()) > 240:
        name = name[:-1]
    return name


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


def stroke(row, keys):
    """The choice that is marked after these keys, and what else they did. An Escape takes up to 32 more bytes with it that came at once."""
    if 3 in keys:
        return row, "interrupted"
    if keys in (b"\r", b"\n"):
        return row, "chosen"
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
        if key in b"qQ\x04":
            return row, "cancelled"
        if key in b"dD":
            return row, "details"
        row = max(0, row - 1) if key == ord("k") else min(len(ROWS) - 1, row + 1) if key == ord("j") else row
    return row, None


def draw_phrase(seed, number, phrase):
    """Close to the exact words, and never the words themselves."""
    pick = random.Random(f"phrase {seed} {number}")
    text = phrase
    while text == phrase:
        at = pick.randrange(len(text) + 1)
        other = pick.choice("0123456789abcdefDELT \u00a0\u0415")
        text = pick.choice((lambda: text[:at], lambda: text[:at] + text[at + 1:], lambda: text[:at] + other + text[at + 1:], lambda: text[:at] + other + text[at:], text.lower, lambda: text + " ",
                            lambda: " " + text, lambda: text + text, lambda: text.replace(" ", "  ", 1), lambda: "yes", lambda: "", lambda: text.split(" ", 1)[-1]))()
    return text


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
        self.rules = machine.home / ".config/drift/rules.json"
        self.rules.parent.mkdir(parents=True)
        return machine

    def drift(self, machine, *argv):
        return subprocess.run([BINARY, *argv], env=machine.environment(), cwd=machine.home, capture_output=True, timeout=30)

    def quiet(self, output, more=""):
        """Nothing that a file name brought along may reach the terminal."""
        found = {c for c in output.decode("utf-8") if hidden(c) and c not in "\n" + more}
        self.assertEqual(found, set())

    def untouched(self, machine, before):
        self.assertEqual(machine.everything(), before)
        self.assertFalse((machine.home / "state/activity.json").exists())

    # Settings

    def settings(self, machine, data, wanted):
        """Wanted is what these bytes say, or None if they may not be used."""
        self.rules.write_bytes(data)
        result = self.drift(machine, "settings", "--json")
        self.quiet(result.stderr)
        self.assertEqual(self.rules.read_bytes(), data)
        if wanted is None:
            self.assertEqual((result.returncode, result.stdout), (1, b""))
            self.assertIn(str(self.rules), result.stderr.decode())
        else:
            self.assertEqual((result.returncode, result.stderr), (0, b""))
            self.assertEqual(json.loads(result.stdout), wanted)

    def check_settings(self, seed, number):
        data = draw_settings(seed, number)
        try:
            wanted = settings(data)
        except Refused:
            wanted = None
        if not hasattr(self, "shared"):
            self.shared = self.machine()
        self.settings(self.shared, data, wanted)
        return data, wanted is not None

    # File names

    def check_names(self, seed, number):
        """One home full of names. Clean offers exactly the plain ones, keeps
        the excluded ones, and an exact path removes one and no other."""
        with scope() as case:
            return self.names(random.Random(f"names {seed} {number}"), self.machine(case))

    def names(self, pick, machine):
        folder = machine.home / "Library/Caches"
        folder.mkdir(parents=True)
        for _ in range(24):
            name = draw_name(pick)
            if not (folder / name).exists():
                machine.file(f"Library/Caches/{name}/data", 1000)
        names = set(os.listdir(folder))
        plain = set(filter(offered, names))
        kept = set(pick.sample(sorted(plain), min(3, len(plain))))
        # macOS takes both spellings of an accent for the same name.
        spelled = [unicodedata.normalize(pick.choice(("NFC", "NFD")), name) for name in sorted(kept)]
        self.rules.write_text(json.dumps({"excluded": [f"path:Library/Caches/{name}" for name in spelled]}))

        seen = self.drift(machine, "usage", "Library/Caches", "--json")
        self.assertEqual({row["name"] for row in json.loads(seen.stdout)["entries"]}, names)
        self.quiet(self.drift(machine, "usage", "Library/Caches").stdout)
        self.quiet(self.drift(machine, "clean", "--dry-run").stdout)
        ready = {row["relative"].removeprefix("Library/Caches/") for row in json.loads(self.drift(machine, "clean", "--json").stdout)["entries"] if row["eligible"]}
        self.assertEqual(ready, plain - kept)

        for name in sorted(names - ready):
            result = self.drift(machine, "clean", f"Library/Caches/{name}", "--kind", "cache", "--json")
            self.assertFalse(json.loads(result.stdout)["eligible"], name)
        if ready:
            name = pick.choice(sorted(ready))
            path = f"Library/Caches/{name}"
            phrase = json.loads(self.drift(machine, "clean", path, "--kind", "cache", "--json").stdout)["confirmation"]
            done = self.drift(machine, "clean", path, "--kind", "cache", "--apply", "--json", "--confirm", phrase)
            self.assertEqual(done.returncode, 0, done)
            self.assertEqual(set(os.listdir(folder)), names - {name})
            record, = json.loads((machine.home / "state/activity.json").read_text())
            self.assertEqual((record["state"], record["items"]), ("deleted", [path]))
            self.quiet(self.drift(machine, "receipts").stdout)
        return sorted(names), bool(ready)

    # Exact paths

    def check_paths(self, seed, number):
        """Only the one exact spelling of an offered place is accepted."""
        pick = random.Random(f"path {seed} {number}")
        if not hasattr(self, "shared"):
            self.shared = self.machine()
            for path in ("Library/Caches/one/data", "Library/Caches/one two/data", "Documents/note.txt", LOG):
                self.shared.file(path)
            (self.shared.home / "link").symlink_to("Library/Caches")
            self.before = self.shared.everything()
        exact = ("Library/Caches/one", "Library/Caches/one two", LOG)
        path = pick.choice(exact + ("link/one", "Documents/note.txt", str(self.shared.home / exact[0])))
        for _ in range(pick.choice((0, 1, 1, 2, 3))):
            at = pick.randrange(len(path) + 1)
            piece = pick.choice(("/", "//", "/.", "/..", "../", "./", "~", "*", " ", "\n", "\x1b[2J", "\u202e", "\u0301", "Documents", "/one", "\x7f"))
            path = pick.choice((lambda: path[:at] + piece + path[at:], lambda: path[:at] + path[at + 1:], lambda: path + piece, lambda: piece + path, path.swapcase))()
        kind = pick.choice(("cache", "cache", "junk"))
        # An option is not a path, and an empty one means all of Clean.
        path = path.lstrip("-") or "/"
        result = self.drift(self.shared, "clean", path, "--kind", kind, "--json")
        self.quiet(result.stderr)
        # JSON is for programs. It escapes what JSON has to escape.
        self.assertNotRegex(result.stdout, rb"[\x00-\x09\x0b-\x1f]")
        view = json.loads(result.stdout)
        self.assertEqual(view["eligible"], path in (exact if kind == "cache" else (LOG,)), (path, view))
        self.assertEqual(view["confirmation"] is not None, view["eligible"])
        self.untouched(self.shared, self.before)
        return (kind, path), view["eligible"]

    # Answers

    def check_answers(self, seed, number):
        """The choices of Clean, until a key leaves or a Return chooses."""
        if not hasattr(self, "shared"):
            self.shared = self.machine()
        turns = draw_strokes(seed, number)
        return turns, self.clean_answers(self.shared, turns) == "removed"

    def clean_answers(self, machine, turns):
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
            run = Session(case, machine.environment(), BINARY, "clean", limit=LIMIT_RUN).ask()
            for keys in turns:
                if keys in (b"\r", b"\n"):
                    # A Return before this one delays it. After that long the
                    # question says again that it takes one.
                    time.sleep(2.2)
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

    def check_phrases(self, seed, number):
        """Words close to the exact confirmation, typed and as an option."""
        if not hasattr(self, "shared"):
            self.shared = self.machine()
            self.shared.file(LOG)
            self.before = self.shared.everything()
        machine = self.shared
        kind = ("cache", "junk")[number % 2]
        command = ("clean", LOG, "--kind", kind, "--apply")
        phrase = json.loads(self.drift(machine, *command[:4], "--json").stdout)["confirmation"]
        text = draw_phrase(seed, number, phrase)
        result = self.drift(machine, *command, "--json", f"--confirm={text}")
        self.assertEqual(result.returncode, 1, (text, result))
        self.untouched(machine, self.before)
        with scope() as case:
            run = Session(case, machine.environment(), BINARY, *command, limit=LIMIT_RUN).expect("to cancel")
            shown = re.search(r"Type (DELETE \d+|yes) to", run.text)[1]
            run.send(draw_phrase(seed, number, shown).encode() + b"\n")
            self.assertEqual(run.finish(), 1, run.text)
        self.untouched(machine, self.before)
        return (kind, text), True

    # Every screen

    def check_keys(self, seed, number):
        """Random keys on every screen. Nothing is confirmed, so nothing may
        change, and every screen can still be left."""
        screen, shown, chunks = draw_keys(seed, number)
        with scope() as case:
            self.keys(case, screen, shown, chunks)
        return (screen, chunks), True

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
        run = Session(case, edges.env, BINARY, *screen, rows=30, cols=100, limit=LIMIT_RUN)
        stopped = type_until_it_ends(run, shown, chunks)
        self.assertTrue(ended_well(run.code, run.raw, stopped), (run.code, stopped, run.raw[-2000:]))
        self.untouched(machine, before)
        started = {path for _, path in edges.steps("spawn") if not path.startswith(str(machine.root))}
        # These only answer questions. Finder is refused above.
        self.assertLessEqual(started, {"/usr/bin/open", "/usr/bin/git", "/usr/bin/pgrep", "/usr/sbin/lsof", "/usr/bin/hdiutil"})

    # The part that every release runs

    def several(self, name, count):
        """Every number up to count. Both kinds of answer must have come up."""
        kinds, held = set(), []
        for number in range(count):
            with self.subTest(again=f"python3 tests/test_fuzz.py {name} {SEED} {number}"):
                kinds.add(getattr(self, f"check_{name}")(SEED, number)[1])
            held.append(len(os.listdir("/dev/fd")))
        self.assertEqual(held[-1], held[0], "open files must not grow with the number of cases")
        return kinds

    def test_settings_that_were_damaged_are_read_exactly_or_refused(self):
        self.assertEqual(self.several("settings", 1500), {True, False})

    def test_settings_from_the_corpus_and_at_the_limits(self):
        machine = self.machine()
        empty = {"protected": [], "locations": [], "excluded": []}
        for row in CORPUS["settings"]:
            with self.subTest(row["why"]):
                self.settings(machine, row["bytes"].encode("latin-1"), None if row["says"] is None else dict(empty, **row["says"]))
        body = b'{"excluded":[]}'
        self.settings(machine, body + b" " * (LIMIT - len(body)), empty)
        self.settings(machine, body + b" " * (LIMIT - len(body) + 1), None)
        place = b'{"protected":[{"path":"/a","device":1,"inode":1,"more":%s}]}'
        for deep, wanted in ((DEPTH - 3, True), (DEPTH - 2, False), (100000, False)):
            data = place % (b"[" * deep + b"]" * deep)
            with self.subTest(deep=deep):
                self.settings(machine, data, dict(empty, protected=[dict(path="/a", device=1, inode=1)]) if wanted else None)

    def test_any_file_name_is_shown_safely_and_kept_apart(self):
        self.assertIn(True, self.several("names", 16))

    def test_file_names_from_the_corpus(self):
        machine = self.machine()
        for row in CORPUS["names"]:
            machine.file(f"Library/Caches/{row['name']}/data")
            self.assertEqual(offered(row["name"]), row["offered"], row["why"])
        self.quiet(self.drift(machine, "clean", "--dry-run").stdout)
        seen = {entry["relative"].removeprefix("Library/Caches/") for entry in json.loads(self.drift(machine, "clean", "--json").stdout)["entries"] if entry["eligible"]}
        self.assertEqual(seen, {row["name"] for row in CORPUS["names"] if row["offered"]})

    def test_only_the_exact_path_is_accepted(self):
        self.assertEqual(self.several("paths", 400), {True, False})

    def test_only_a_return_by_itself_answers_the_question(self):
        self.assertEqual(self.several("answers", 30), {True, False})

    def test_answers_from_the_corpus(self):
        machine = self.machine()
        for row in CORPUS["answers"]:
            with self.subTest(row["why"]):
                keys = row["keys"].encode("latin-1")
                self.assertEqual(self.clean_answers(machine, [keys]), row["says"])

    def test_words_close_to_the_confirmation_are_refused(self):
        self.several("phrases", 40)

    def test_random_keys_on_every_screen_change_nothing(self):
        opened, closed = b"\x1b[?1049h\x1b[?25l", b"\x1b[?25h\x1b[?1049l"
        working = b"\x1b]7501;state=working:app=drift\x1b\\"
        for code, raw, good in ((0, opened + closed, True), (130, b"", True), (-2, opened + closed + b"^C", True), (-2, opened + closed, False),
                                (-2, opened + b"^C", False), (0, opened, False), (-2, b"\x1b[?25l^C", False), (-2, opened + b"\x1b[?25h^C", False),
                                (-2, working + b"^C", False), (-6, opened + closed + b"^C", False), (-15, closed, False), (3, closed, False)):
            self.assertEqual(ended_well(code, raw, True), good, (code, raw))
            # Without a ^C from here, the same ending is only good without the signal.
            self.assertEqual(ended_well(code, raw, False), good and code >= 0, (code, raw))
        self.several("keys", 40)


class Limit(unittest.TestCase):
    """A session that hangs ends at its limit, is reaped and says so."""

    def ends(self, script, use, limit=1):
        held, at = len(os.listdir("/dev/fd")), time.monotonic()
        with scope() as case:
            run = Session(case, dict(os.environ), "/bin/sh", "-c", script, limit=limit)
            with self.assertRaisesRegex(AssertionError, f"still running after {limit}s"):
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
                if name == "settings":
                    print(draw_settings(int(seed), number), file=sys.stderr)
                raise
        print(repr(found[0]) if last is None else f"{number + 1 - int(first)} cases")
    finally:
        case.doCleanups()


if __name__ == "__main__":
    main(*sys.argv[1:]) if len(sys.argv) in (4, 5) else print(__doc__)
