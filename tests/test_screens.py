"""Whole screens, compared with the reviewed ones in tests/screens.

Each file there is one session: the keys that were sent and every screen that
followed, as tmux shows it after all updates. Colors are not part of it. A
change of a screen fails here until somebody has read the difference:

  python3 tests/test_screens.py            shows what differs
  python3 tests/test_screens.py --write    then takes the new screens over

Read the change of tests/screens like code before it is committed. The release
gate only compares and never writes."""
import difflib
import os
from pathlib import Path
import plistlib
import re
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from case import Waited
from edges import hurried
from machine import READY, WAIT, Clock, Machine
from pool import mine
from terminal_session import Terminal
from test_cli import BINARY, SIMULATED, VERSION

SCREENS = Path(__file__).with_name("screens")
SIZES = ((100, 30), (44, 24))
LOG = "Library/Logs/VLC/run.log"
CANCEL = "Enter to cancel"
CRASH = "machine/Library/Logs/DiagnosticReports/app.ips"
PREFIX = "drift-screen-"
SYSTEM = "\u2699 System  "
# The few things that belong to this Mac or to this moment. Everything else on
# a screen is compared as it is.
VOLATILE = (
    (r"\d+(\.\d+)? [KMGT]iB available", "<free> available"),
    (r"\d+(\.\d+)? [KMGT]iB total", "<size> total"),
    (r"Free space: [\d.]+[KMGT]?B", "Free space: <free>"),
    (r"\([+-][\d.]+[KMGT]?B measured\)", "(<change> measured)"),
    (r"DELETE \d{10,}", "DELETE <stamp>"),
    (r"(?m)^Volume \d+", "Volume <device>"),
    (r"\b20\d{6}-\d{6}\b", "<scan>"),
    (r"\b(20\d\d-)?\d\d-\d\d \d\d:\d\d\b", "<when>"),
    (r" +\d+ seconds?\b *", " <seconds> "),
    (r"\b20\d\d-\d\d-\d\d\b", "<date>"),
    # Only the right version. Any other one stays and is a difference.
    (rf"\bDrift {re.escape(VERSION)}(?![\w.])", "Drift <version>"),
)

# Name, command, and then the keys and what has to be on the screen after them.
SESSIONS = (
    ("launcher", (), ((b"", "Q Quit"), (b"\x1b[B", "\u27a4 2."), (b"m", "\u203a Storage"), (b"G", "\u203a Settings"), (b"\x1b", "Q Quit"), (b"v", "Native macOS"))),
    ("clean", ("clean",), ((b"", READY), (b"d", "Enter back"), (b"\x1b", READY), (b"\x1b[B", "Choose what stays"), (b"\r", "Exclusions"), (b"j ", "\u25cf"), (b"/vlc", "/vlc"), (b"\r\r", READY), (b"\r", "[exit 0]"))),
    ("clean-cancelled", ("clean",), ((b"", READY), (b"yes\r", "Enter in a moment"), (b"\x1b", "[exit 0]"))),
    ("clean-system", ("clean",), ((b"", READY), (b"\x1b[B", "macOS asks"), (b"\r", "Password:"), (b"\r", "[exit 2]"))),
    ("clean-system-only", ("clean",), ((b"", READY), (b"\r", "[exit 0]"))),
    ("clean-dry-run", ("clean", "--dry-run"), ((b"", "[exit 0]"),)),
    ("optimize", ("optimize",), ((b"", CANCEL), (b"\r", "[exit 0]"))),
    ("analyze", ("analyze",), ((b"", ("[Size]", "Read only")), (b"d", "Depth 1"), (b"\r", "film.mp4"), (b"\x1b", ("Depth 1", "Downloads/ ")), (b"\t", "[Created]"), (b"pp", "30d"), (b"\t", "[Modified]"), (b"\t", "[History]"), (b"\t", "Tab views"), (b"\t", "[Growth]"), (b"\r", "[Size]"), (b"q", "[exit 0]"))),
    ("growth", ("analyze",), ((b"", ("[Growth]", "Grew")), (b"d", "Depth 1"), (b"\r", "film.mp4"), (b"\r", "Read only · which"), (b"\x1b", "film.mp4"), (b"\x1b", "Downloads/ "), (b"h", "[History]"), (b"\r", "[Growth]"), (b"q", "[exit 0]"))),
    ("usage", ("usage",), ((b"", ("Downloads/", "q quit")), (b" ", "\u25cf"), (b"t", "Treemap"), (b"t/do\r", "/do"), (b"a", "q quit"), (b"q", "[exit 0]"))),
    ("storage", ("storage",), ((b"", ("old.dmg", "q quit")), (b"j", "\u203a Installer"), (b"\r", "Prevention"), (b"q", "[exit 0]"))),
    ("review", ("review",), ((b"", "v review"), (b"\r", "pytest_cache"), (b"p", "Enter back"), (b"\r", "0 selected"), (b"\t", "film.mp4"), (b" ", "1 selected"), (b"v", "Final review"), (b"j\r", "to confirm"), (b"no\r", "Enter back"))),
    ("purge", ("purge",), ((b"", "node_modules"), (b"e", "Eligible"), (b" ", "1 selected"), (b"\r", "to confirm"), (b"yes\r", "[exit 1]"))),
    ("uninstall", ("uninstall",), ((b"", "0/1 selected"), (b" ", "1/1 selected"), (b"v", "Final review"), (b"j\r", "to confirm"), (b"\r", "Cancelled"))),
    ("settings", (), ((b"m", "\u203a Storage"), (b"G\r", "Home"))),
)
# These work on the whole account. The others get a folder of their own.
ACCOUNT = ("launcher", "clean", "clean-cancelled", "clean-system", "clean-system-only", "clean-dry-run", "optimize", "settings")
APPS = ("uninstall",)


def home(case, name=""):
    # The length of this path is always the same, so lines wrap alike.
    temporary = tempfile.TemporaryDirectory(prefix=PREFIX, dir="/private/tmp")
    case.addCleanup(temporary.cleanup)
    machine = Machine(temporary.name)
    machine.maintenance()
    for path, size, days in ((LOG, 5000, 40), ("Library/Caches/com.example.editor/data", 9000, 40), ("Library/Caches/Drift/data", 9000, 40),
                             ("files/" + LOG, 5000, 40), ("files/Library/Caches/com.example.editor/data", 9000, 40), ("files/Downloads/film.mp4", 3000000, 200),
                             ("files/Downloads/old.dmg", 200000, 200), ("files/Documents/notes.pdf", 20000, 10), ("files/site/node_modules/a/index.js", 6000, 100)):
        machine.file(path, size, days)
    if name == "clean-system-only":
        for path in (LOG, "Library/Caches/com.example.editor/data"):
            (machine.home / path).unlink()
    if name in ("clean-system", "clean-system-only", "clean-dry-run"):
        machine.file(CRASH, 4000)
        machine.docker(case, running=name != "clean-dry-run")
    (machine.home / "files/site/package.json").write_text("{}")
    machine.file("files/tool/.pytest_cache/CACHEDIR.TAG", 6000, 100)
    (machine.home / "files/tool/.gitignore").write_text(".pytest_cache/\n")
    subprocess.run(["/usr/bin/git", "init", "-q", "--initial-branch=main", "--template=", machine.home / "files/tool"], check=True, env=machine.environment(), timeout=20)
    # Only the header of a program. A real one has another size on every
    # version of macOS.
    program = machine.file("Applications/Test.app/Contents/MacOS/Test")
    program.write_bytes(struct.pack("<8I", 0xfeedfacf, 0x0100000c, 0, 2, 1, 72, 0, 0).ljust(5000, b"\0"))
    program.chmod(0o755)
    machine.file("Applications/Test.app/Contents/Info.plist").write_bytes(plistlib.dumps(dict(
        CFBundlePackageType="APPL", CFBundleIdentifier="com.example.test", CFBundleExecutable="Test", CFBundleVersion="12", CFBundleShortVersionString="1.2")))
    return machine


def settled(view):
    """The screen once nothing on it has changed for a while."""
    last, same, end = None, 0, time.monotonic() + 10
    while time.monotonic() < end:
        now = capture(view)
        same = same + 1 if now == last else 0
        if same == 5:
            view.last = now
            return now
        last = now
        time.sleep(.03)
    raise Waited(f"the screen never came to rest\n{last}")


def ends_with(view, cols, way_out, rows, seconds=5):
    """Wait until the page is drawn for this width and the first of its last
    rows is whole."""
    end = time.monotonic() + seconds
    while True:
        late = time.monotonic() > end
        lines = (settled(view) if late else capture(view)).rstrip().split("\n")
        # The line across the page says that it was drawn anew. Until then there
        # can be fewer rows, or none.
        anew = "\u2500" * (cols - 1) in map(str.strip, lines) or "\u2500" * cols in lines
        last = lines[-rows:][0]
        if anew and re.search(way_out + "( back|   a logical)?$", last):
            return
        if late and not anew:
            raise Waited("the page was not drawn anew\n" + "\n".join(lines))
        if late:
            raise AssertionError(f"without {way_out!r}: {last!r}\n" + "\n".join(lines))
        time.sleep(.02)


def capture(view, *more):
    return subprocess.run([*view.tmux, "capture-pane", "-p", *more], text=True, capture_output=True, check=True, timeout=5).stdout


def record(case, name, command, steps, cols, rows):
    machine = home(case, name)
    env = machine.environment(NO_COLOR="1", **({} if name in ACCOUNT else {"DRIFT_ROOT": str(machine.home if name in APPS else machine.home / "files")}))
    if name == "growth":
        # One scan, and what happened until the one on the screen.
        subprocess.run([BINARY, "analyze", "--json"], env=env, check=True, capture_output=True, timeout=20)
        machine.file("files/Downloads/film.mp4", 5000000)
        machine.file("files/site/build/pack.bin", 1300000)
        (machine.home / "files/Downloads/old.dmg").unlink()
    clock = Clock(case, env)
    # Apple's shell drops DYLD_INSERT_LIBRARIES. Pass the fast clock to
    # Drift itself. Keep real time for the pasted Return and its short prompt.
    launch = [BINARY, *command]
    if not SIMULATED and command == ("clean",) and name != "clean-cancelled":
        launch = ["/usr/bin/env", *(f"{k}={v}" for k, v in hurried({}).items()), *launch]
    # The shell keeps the last screen of a program that has ended.
    view = Terminal(case, env, "/bin/sh", "-c", '"$@"; echo "[exit $?]"; exec /bin/cat >/dev/null', "sh", *launch, cols=cols, rows=rows)
    out = []
    for keys, until in steps:
        if until == READY and SIMULATED:
            view(keys, until=WAIT)
            clock.wait(2)
            view(until=until)
        else:
            view(keys, until=until)
        # The shell prints the exit marker after Drift has finished. Only
        # then is scrollback final without waiting for another redraw.
        part = ("-S", "-") if "[exit " in until else ()
        screen = capture(view, *part) if part else settled(view)
        # Clean can show READY on its first draw, before it starts timing
        # the question. The samples above cover the 50 ms on the fast clock.
        # On the real clock the hint can change back to WAIT in between.
        if until == READY and WAIT in screen:
            view(until=READY)
            screen = settled(view)
        if SIMULATED:
            # The next key does not belong to this one.
            clock.wait(.1)
        if SYSTEM in screen:
            screen = without_system(screen, capture(view, *part, "-J"), cols)
        if "to confirm" in screen:
            # The stamp is not always as long, so lines are joined before it
            # is replaced.
            screen = capture(view, "-J")
        # The path may be cut anywhere, so its random end keeps its length.
        ending = machine.home.name.removeprefix(PREFIX)
        for n in range(len(ending), 0, -1):
            screen = screen.replace(PREFIX + ending[:n], PREFIX + "x" * n)
        for pattern, name in VOLATILE:
            screen = re.sub(pattern, name, screen)
        out += [f"=== {ascii(keys.decode())[1:-1].replace(' ', '<Space>') or 'start'}", *(line.rstrip() for line in screen.rstrip("\n").split("\n"))]
    return "\n".join(out) + "\n"


def without_system(screen, joined, cols):
    """The line about this Mac is replaced with all of its rows and no other.
    Only tmux knows whether a full row goes on in the next one, and its joined
    text says so."""
    lines = iter([line.rstrip() for line in joined.split("\n") if line.startswith(SYSTEM)])
    rows, out = screen.split("\n"), []
    while rows:
        if not rows[0].startswith(SYSTEM):
            out.append(rows.pop(0))
            continue
        line = next(lines)
        own = [line[at:at + cols].rstrip() for at in range(0, len(line), cols)]
        if [row.rstrip() for row in rows[:len(own)]] != own:
            raise AssertionError(f"not on the screen as it was joined: {line!r}\n{screen}")
        del rows[:len(own)]
        out.append(f"{SYSTEM}<this Mac>")
    return "\n".join(out)


def files():
    every = [(name, command, steps, *size) for name, command, steps in SESSIONS for size in SIZES]
    every.append(("too-small", (), ((b"", "Enlarge"),), 30, 8))
    return {f"{name}-{cols}x{rows}.txt": (name, command, steps, cols, rows) for name, command, steps, cols, rows in every}


class Screens(unittest.TestCase):
    def test_only_the_line_about_this_mac_is_replaced(self):
        """Real rows of tmux. What follows each line directly is not part of
        it, also when it looks like one or the line ends at the last column."""
        mac = f"{SYSTEM}23/32 GB RAM | 850/995 GB Disk | Uptime 29d"
        other = f"{SYSTEM}6/14 GB RAM | 283/494 GB Disk | Uptime 0d"
        for cols, _ in SIZES:
            lines = [mac, other, f"{SYSTEM}1/8 GB RAM | Uptime 3d", *(SYSTEM.ljust(cols * rows + more, "x") for rows in (1, 2) for more in (-1, 0, 1))]
            text = [part for number, line in enumerate(lines) for part in (f"before {number}", line, "time 0d", "", "ptime 29d")]
            with self.subTest(cols=cols):
                view = Terminal(self, dict(os.environ), "/bin/sh", "-c", 'printf "%s\\n" "$@" end; exec /bin/cat >/dev/null', "sh", *text, cols=cols, rows=24)
                view(until="end")
                screen = capture(view, "-S", "-")
                if cols == 44:
                    # The two that were seen on this Mac and on CI.
                    self.assertIn("| U\nptime 29d\ntime 0d\n", screen)
                    self.assertIn("| Up\ntime 0d\ntime 0d\n", screen)
                seen = without_system(screen, capture(view, "-S", "-", "-J"), cols)
                self.assertEqual(seen.rstrip("\n").split("\n"), [f"{SYSTEM}<this Mac>" if line.startswith(SYSTEM) else line for line in text] + ["end"])

    def test_the_last_line_is_whole_at_every_width(self):
        """The keys of a page end with the way out of it. A line that is too
        long loses exactly that. The native cases cover every width, these are
        the ones around which a page changes its wording."""
        pages = (("analyze", b"", "q quit"), ("analyze", b"\t", "q quit"), ("analyze", b"h", "q quit"), ("analyze", b"b", "q quit"), ("usage", b"", "q quit"), ("usage", b"t", "q quit"), ("storage", b"", "q quit"),
                 ("review", b"\r", "Esc"), ("review", b"\r ", "Esc"), ("purge", b"", "q quit"), ("purge", b"\t", "q quit"), ("purge", b"/", "Esc clear"))
        machine = home(self)
        env = machine.environment(NO_COLOR="1", DRIFT_ROOT=str(machine.home / "files"))
        for command, keys, way_out in mine(pages):
            view = Terminal(self, env, BINARY, command, cols=108, rows=24)
            view(until="v review" if command == "review" else "q quit")
            if keys:
                view(keys, until=way_out)
            for cols in (90, 88, 87, 82, 81, 72, 71, 70, 69, 65, 64, 60, 59, 58, 57, 51, 47, 46, 45, 44, 43, 42, 41, 40):
                with self.subTest(command, keys=keys, cols=cols):
                    subprocess.run([*view.tmux, "resize-window", "-x", str(cols)], check=True)
                    # Browse has a second row where there is room.
                    ends_with(view, cols, way_out, 2 if keys == b"b" and cols >= 58 else 1)

    def test_a_page_that_is_half_drawn_is_waited_for(self):
        """While a page is drawn anew it can be blank for a moment. Only one that
        is there and rests can end wrongly."""
        old, line = "\u2500" * 107 + "\n q quit\n more\n", "\u2500" * 89
        good, wrong = f"{line}\n q quit\n more\n", f"{line}\n q qui\n more\n"

        def shows(*frames, rows=2):
            left = list(frames)
            with mock.patch.object(sys.modules[__name__], "capture", lambda view: left.pop(0) if len(left) > 1 else left[0]):
                ends_with(mock.Mock(), 90, "q quit", rows, seconds=.2)
        for unready in ("\n" * 24, "one row\n", old, f"{line}\n", wrong):
            shows(unready, unready, good)
        shows("\n" * 24, f"{line}\n q quit\n", rows=1)
        for never in ("\n" * 24, "one row\n", old):
            with self.subTest(never=never), self.assertRaisesRegex(Waited, "not drawn anew"):
                shows(never)
        for ends in (wrong, f"{line}\n"):
            with self.subTest(ends=ends), self.assertRaisesRegex(AssertionError, "without 'q quit': ") as failed:
                shows("\n" * 24, ends)
            self.assertNotIsInstance(failed.exception, Waited)

        # Replay one real comparison, including its reviewed text. A shortcut
        # that trusts the first match would miss a later redraw or type too soon.
        def replay(name, draw, ready_after=0):
            first, _, final = (SCREENS / name).read_text().removeprefix("=== start\n").partition("=== \\r\n")
            elapsed, answer = 0, None

            def advance(seconds):
                nonlocal elapsed
                elapsed += seconds

            def tmux(args, **options):
                nonlocal answer
                if "capture-pane" in args:
                    advance(.005)
                if "send-keys" in args:
                    answer = final if elapsed >= ready_after else "Return ignored\n[exit 0]\n"
                return subprocess.CompletedProcess(args, 0, stdout=answer or draw(first, elapsed))

            module = sys.modules[__name__]
            with (mock.patch.object(module, "mine", return_value=[(name, files()[name])]),
                  mock.patch.object(module, "home"), mock.patch.object(module, "hurried", return_value={}),
                  mock.patch.object(module, "SIMULATED", False if ready_after else SIMULATED),
                  mock.patch.object(subprocess, "run", tmux), mock.patch.object(time, "sleep", advance),
                  mock.patch.object(time, "monotonic", lambda: elapsed)):
                case = Screens()
                try:
                    case.test_every_screen_is_the_reviewed_one()
                finally:
                    case.doCleanups()

        for delay in (.08, .19):
            with self.subTest("late redraw", delay=delay):
                with self.assertRaisesRegex(AssertionError, r"\+wrong row") as failed:
                    replay("too-small-30x8.txt", lambda pane, t: pane if t < delay else pane + "wrong row\n")
                self.assertNotIsInstance(failed.exception, Waited)
        for delay in (.05, .5):
            with self.subTest("early prompt", delay=delay):
                def prompt(pane, t):
                    return pane.replace(READY, WAIT) if .1 <= t < delay else pane

                replay("clean-system-only-100x30.txt", prompt, ready_after=delay)

    def test_every_screen_is_the_reviewed_one(self):
        self.assertEqual({path.name for path in SCREENS.iterdir()}, set(files()))
        for name, session in mine(files().items()):
            with self.subTest(name):
                seen, reviewed = record(self, *session), (SCREENS / name).read_text()
                self.assertTrue(seen == reviewed, "\n" + "\n".join(difflib.unified_diff(reviewed.splitlines(), seen.splitlines(), "reviewed", "seen", lineterm="")))


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        case = unittest.TestCase()
        try:
            SCREENS.mkdir(exist_ok=True)
            for name, session in files().items():
                (SCREENS / name).write_text(record(case, *session))
                print(name)
        finally:
            case.doCleanups()
    else:
        unittest.main()
