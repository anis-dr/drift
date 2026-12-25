"""The one question of Clean on a disposable Mac: what a Return may start, what
each choice takes and what Docker holds. sudo and Docker are stand-ins."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import termios
import time
import unittest

from machine import DOCKER, READY, WAIT, Machine, Session
from pool import mine
from terminal_session import Terminal
from test_cli import BINARY

CACHE = "Library/Caches/lima/download/by-url-sha256"
QUESTION = "Customize cleanup"


class Mac(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.home = self.mac.home
        self.env = self.mac.environment()
        self.caches = [self.mac.file(f"{CACHE}/{name}/data", 20000) for name in ("one", "two")]
        self.before = self.mac.everything()
        # What the stand-ins write down is not part of the home.
        notes = tempfile.TemporaryDirectory()
        self.addCleanup(notes.cleanup)
        self.notes = Path(notes.name)

    def docker(self, body=None, **more):
        self.mac.docker(self, body, **more)
        self.before = self.mac.everything()

    def open(self, *args, env=None, **size):
        return Session(self, env or self.env, BINARY, *(args or ("clean",)), **size)

    def crash(self):
        report = self.mac.file("machine/Library/Logs/DiagnosticReports/app.ips", 4000)
        self.before = self.mac.everything()
        return report

    def untouched(self):
        self.assertEqual(self.mac.everything(), self.before)
        self.assertFalse((self.home / "state").exists())
        self.assertEqual(self.mac.calls("sudo"), [])

    def leave(self, view):
        """Nothing was started and the question is still open until now."""
        self.assertNotIn("\u00b7 permanently remove", view.text)
        self.untouched()
        view.send(b"\x1b")
        self.assertEqual(view.finish(), 0, view.text)
        self.assertIn("Nothing was removed", view.text)
        self.untouched()


class Consent(Mac):
    def hold(self, view, seconds, every):
        """A held Return as macOS repeats it, from now on."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            view.send(b"\r").taken()
            time.sleep(every)

    def test_a_return_held_from_the_launcher_never_chooses(self):
        for every in mine((.02, .4, 1.6)):
            with self.subTest(every=every):
                view = Session(self, self.env, BINARY)
                view.expect("Q Quit")
                self.hold(view, 6, every)
                self.assertIn(WAIT, view.text)
                self.assertNotIn(READY, view.text)
                self.leave(view)

    def test_keys_from_before_the_question_do_not_answer_it(self):
        """Typed while the scan runs, and the moment the question appears."""
        self.docker("exec /bin/sleep 1")
        view = self.open()
        view.expect("Checking Docker").send(b"\r")
        view.expect(WAIT).send(b"\r").taken()
        time.sleep(1)
        view.send(b"\r").taken()
        view.ask()
        self.leave(view)

    def test_a_return_from_the_details_or_the_exclusions_does_not_choose(self):
        for opened, shown in ((b"d", "Enter back"), (None, "Esc back")):
            with self.subTest(shown):
                view = self.open()
                if opened:
                    view.ask().send(opened)
                else:
                    view.choose(QUESTION)
                view.expect(shown)
                self.hold(view, 3, .3)
                self.assertGreater(view.raw.rfind(WAIT.encode()), view.raw.rfind(shown.encode()))
                self.assertGreater(view.raw.rfind(WAIT.encode()), view.raw.rfind(READY.encode()))
                self.assertEqual(view.raw.count(shown.encode()), 1)
                view.ask()
                self.leave(view)

    def test_a_pasted_return_does_not_choose(self):
        view = self.open()
        for keys in (b"yes\r", b"y\n", b"\x1b[B\r", b"\x1b[200~clean\r\x1b[201~", b"\r\r", b"\r\n"):
            view.send(keys).taken()
            time.sleep(2.2)
            view.ask()
        self.leave(view)

    def test_a_program_that_was_held_up_does_not_take_a_paste_for_a_key(self):
        """A terminal that takes no more output holds the program between the
        last two keys of a paste, so the pause that it measures is long."""
        view = self.open().ask().taken()
        for number in range(400):
            view.send(b"jk"[number % 2:][:1])
            end = time.monotonic() + .2
            while view.waiting and time.monotonic() < end:
                time.sleep(.001)
            if view.waiting:
                break
        else:
            self.fail("the terminal took everything")
        # It is still drawing after the last key that it took. The next one
        # becomes a Return.
        termios.tcflush(view.fd, termios.TCIFLUSH)
        self.assertEqual(view.send(b"\r").waiting, 1)
        time.sleep(.2)
        self.assertEqual(view.waiting, 1)
        self.assertNotRegex(view.taken().text, "permanently remove|Exclusions", "the Return was taken for a new one")
        self.leave(view)

    def test_a_shell_in_between_starts_the_wait_again(self):
        view = Session(self, dict(self.env, PS1="ready> "), "/bin/sh", "-i")
        view.expect("ready> ", f"{BINARY} clean\n".encode()).ask().send(b"\x1a")
        view.expect("ready> ").answered = len(view.raw)
        # The end of the first hint after the shell. Whatever that hint says
        # about Return is on the screen by then.
        view.send(b"fg\n").expect("D details")
        hints = re.findall(f"{READY}|{WAIT}", view.raw[view.answered:view.at].decode())
        self.assertEqual(hints, [WAIT], "the first hint after the shell")
        view.send(b"\r").taken()
        time.sleep(.5)
        self.untouched()
        view.ask()
        # It is drawn once more and answers as before.
        self.assertGreater(view.raw.rfind(QUESTION.encode()), view.raw.rfind(b"ready> "))
        view.choose("Clean now").expect("Cleanup complete").expect("ready> ", b"exit\n")
        self.assertEqual(view.finish(), 0)
        self.assertFalse(any(path.exists() for path in self.caches))

    def test_no_terminal_no_question(self):
        for words in ('printf "\\r\\r\\n" | "$0" clean', '"$0" clean </dev/null', 'yes | "$0" clean', 'printf "\\r" | "$0"'):
            with self.subTest(words):
                view = Session(self, self.env, "/bin/sh", "-c", words, BINARY)
                self.assertIn(view.finish(), (0, 1, 2), view.text)
                self.assertNotIn(QUESTION, view.text)
                self.untouched()
        view = Session(self, self.env, "/bin/sh", "-c", '"$0" clean | /bin/cat', BINARY)
        self.assertEqual(view.finish(), 0)
        self.assertIn("no changes made", view.text)
        self.untouched()


class Choices(Mac):
    def test_clean_now_leaves_system_files_and_never_asks_macos(self):
        report = self.crash()
        view = self.open()
        self.assertEqual(view.ask().choice, "Clean now")
        self.assertIn("Permanently removes 2 items, 41KB. No undo.", view.text)
        self.assertNotIn("asks for administrator", view.text)
        view.choose("Clean now")
        self.assertEqual(view.finish(), 0, view.text)
        self.assertIn("Clean now \u00b7 permanently remove 2 items, 41KB", view.text)
        self.assertRegex(view.text, r"Removed: 41KB \u00b7 2 items")
        self.assertIn("Not chosen: 1 system item, 4KB", view.text)
        self.assertEqual(self.mac.calls("sudo"), [])
        self.assertNotIn("blocked:kind=auth", view.states)
        self.assertTrue(report.exists())
        self.assertFalse(any(path.exists() for path in self.caches))
        row, = json.loads((self.home / "state/activity.json").read_text())
        self.assertEqual((row["category"], row["reviewed_entries"]), ("cache", 2))

    def test_system_files_are_named_counted_and_asked_for_once(self):
        report = self.crash()
        view = self.open()
        view.ask().send(b"\x1b[B").expect("Permanently removes 3 items, 45KB. No undo. macOS asks for administrator access to 1 system item.")
        self.assertEqual((view.choice, self.mac.calls("sudo")), ("Include system files", []))
        view.choose("Include system files").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 0, view.text)
        self.assertIn("Include system files \u00b7 permanently remove 3 items, 45KB", view.text)
        self.assertEqual(sum("-v" in call.split() and "-n" not in call.split() for call in self.mac.calls("sudo")), 1)
        self.assertFalse(report.exists() or any(path.exists() for path in self.caches))
        self.assertNotIn("Not chosen", view.text)
        self.assertEqual(self.mac.calls("sudo")[-1], "sudo -k")

    def test_leaving_the_password_prompt_starts_nothing(self):
        report = self.crash()
        view = self.open()
        view.choose("Include system files").expect("Password:", b"\x03")
        self.assertEqual(view.finish(), 130, view.text)
        self.assertIn("Not started: 3 items", view.text)
        self.assertTrue(report.exists() and all(path.exists() for path in self.caches))
        self.assertFalse(any("find" in call for call in self.mac.calls("sudo")))

    def test_an_exclusion_that_is_taken_back_brings_the_items_back(self):
        rules = self.home / ".config/drift/rules.json"
        rules.parent.mkdir(parents=True)
        rules.write_text(json.dumps({"excluded": ["job:lima-download-cache"]}))
        self.mac.file("Library/Logs/VLC/run.log", 4000)
        self.before = self.mac.everything()
        view = self.open()
        view.ask()
        self.assertIn("Permanently removes 1 item, 4KB.", view.text)
        view.choose(QUESTION).expect("Enter save", b"/Lima download\r")
        time.sleep(.4)
        view.expect("\u25cf", b" ").expect("\u25cb")
        view.send(b"\r")
        view.expect("New review with your exclusions").expect("Permanently removes 3 items, 45KB.")
        self.untouched()
        self.assertEqual(json.loads(rules.read_text())["excluded"], [])
        view.choose("Clean now")
        self.assertEqual(view.finish(), 0)
        self.assertFalse(any(path.exists() for path in self.caches))

    def test_unchanged_exclusions_return_to_the_same_review(self):
        view = self.open()
        view.choose(QUESTION).expect("Esc back", b"\x1b").ask()
        self.assertEqual(view.choice, QUESTION)
        self.assertNotIn("New review", view.text)
        self.leave(view)

    def test_the_details_name_every_place_and_reason(self):
        self.mac.file(f"{CACHE}/busy/now", days=0)
        self.crash()
        view = self.open()
        self.assertNotIn(f"{CACHE}/one", view.ask().text)
        self.assertIn("1 item stays \u00b7 D shows why", view.text)
        view.send(b"d").expect("Enter back")
        for text in ("Details \u00b7 3 can go, 1 stays", f"~/{CACHE}/one \u00b7 20KB", f"~/{CACHE}/two \u00b7 20KB", "/DiagnosticReports/app.ips \u00b7 4KB", "needs administrator access", f"~/{CACHE}/busy \u00b7 recently used"):
            self.assertIn(text, view.text)
        view.answered = len(view.raw)
        view.send(b"q").ask()
        self.leave(view)

    def test_a_smaller_window_leaves_no_second_question(self):
        view = Terminal(self, dict(self.env, NO_COLOR="1"), BINARY, "clean", cols=100, rows=40)
        view(until=READY)
        for cols, rows in ((60, 40), (44, 24), (90, 30), (40, 12)):
            screen = view.resize(cols, rows, until=("Clean now", "Esc"))
            time.sleep(.5)
            screen = subprocess.run([*view.tmux, "capture-pane", "-p"], text=True, capture_output=True, check=True).stdout.rstrip()
            lines = screen.split("\n")
            with self.subTest(cols=cols, screen=screen):
                self.assertRegex(lines[-1], r"Enter choose")
                last = max(n for n, line in enumerate(lines) if "Clean now" in line)
                self.assertEqual([line.strip().split("  ")[0] for line in lines[last:last + 3]], ["\u27a4 Clean now", QUESTION, "Cancel"])
        self.untouched()


class Docker(Mac):
    def gone(self):
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.notes / "pid").read_text()), 0)

    def test_its_storage_is_shown_apart_and_only_read(self):
        env = dict(self.env, DOCKER_HOST="ssh://far.example", DOCKER_CONTEXT="far", DOCKER_CONFIG="/elsewhere")
        rows = "".join("\\t".join(row) + "\\n" for row in DOCKER).replace("%", "%%")
        self.docker(f'/usr/bin/env > "{self.notes}/env"\nprintf "{rows}"')
        view = self.open(env=env).ask()
        for row in ("Docker \u00b7 separate from this cleanup", "Images \u00b7 12 \u00b7 18.4GB \u00b7 10.2GB reclaimable", "Volumes \u00b7 5 \u00b7 2.1GB \u00b7 512.3MB reclaimable", "Build cache \u00b7 40 \u00b7 3GB \u00b7 3GB reclaimable", "Permanently removes 2 items, 41KB."):
            self.assertIn(row, view.text)
        view.choose("Clean now")
        self.assertEqual(view.finish(), 0)
        self.assertIn("Removed: 41KB \u00b7 2 items", view.text)
        call, = self.mac.calls("docker")
        self.assertTrue(call.startswith("docker system df --format "), call)
        seen = dict(line.split("=", 1) for line in (self.notes / "env").read_text().splitlines() if "=" in line)
        self.assertEqual(seen["DOCKER_HOST"], f"unix://{self.home}/.docker/run/docker.sock")
        self.assertEqual({name for name in seen if name.startswith("DOCKER")}, {"DOCKER_HOST"})

    def test_a_slow_docker_does_not_hold_up_the_question(self):
        self.docker(f'echo $$ > "{self.notes}/pid"\nexec /bin/sleep 60')
        at = time.monotonic()
        view = self.open()
        view.expect(QUESTION)
        # Two seconds for Docker, and the rest for this small scan.
        self.assertLess(time.monotonic() - at, 6)
        self.gone()
        self.assertIn("Disk image \u00b7 3.0MB \u00b7 no answer from Docker", view.ask().text)
        self.leave(view)

    def test_leaving_while_docker_is_asked_ends_it_too(self):
        pid = self.notes / "pid"
        for keys, code in ((b"\x1b", 130), (b"\x03", 130), (b"q", 130)):
            with self.subTest(keys):
                pid.unlink(missing_ok=True)
                self.docker(f'echo $$ > "{self.notes}/pid"\nexec /bin/sleep 60')
                view = self.open()
                view.expect("Checking Docker")
                # The line appears before the client runs.
                while not pid.exists() or not pid.read_text():
                    time.sleep(min(.01, view.left()))
                at = time.monotonic()
                self.assertEqual(view.send(keys).finish(), code)
                self.assertLess(time.monotonic() - at, 1.5)
                self.assertIn("Nothing was removed", view.text)
                self.gone()
                self.untouched()

    def test_without_an_answer_only_the_disk_is_named(self):
        bad = {"an error": "echo down >&2; exit 1", "an error with rows": "printf 'Images\\t1\\t1GB\\t1GB\\n'; exit 1", "nothing": "exit 0", "no table": "echo '<html>1GB</html>'",
               "a missing column": "printf 'Images\\t12\\t18.4GB\\n'", "one bad row": "printf 'Images\\t12\\t18.4GB\\t1GB\\nContainers\\tmany\\t1GB\\t1GB\\n'", "two of a kind": "printf 'Images\\t1\\t1GB\\t1GB\\nImages\\t1\\t1GB\\t1GB\\n'",
               "a terminal sequence": "printf 'Images\\t12\\t\\033[2J1GB\\t1GB\\n'", "too much": "/usr/bin/head -c 6000 /dev/zero | /usr/bin/tr '\\0' 1", "more than a pipe holds": "/usr/bin/head -c 200000 /dev/zero"}
        for why, body in bad.items():
            with self.subTest(why):
                self.mac.docker(self, body)
                raw = subprocess.run([BINARY, "clean", "--dry-run"], env=self.env, capture_output=True, timeout=20)
                self.assertEqual(raw.returncode, 0)
                self.assertIn("Disk image \u00b7 3.0MB \u00b7 no answer from Docker", raw.stdout.decode())
                self.assertNotIn("reclaimable", raw.stdout.decode())
                self.assertNotIn(b"\x1b", raw.stdout)

    def test_docker_is_never_started_and_programs_get_no_docker(self):
        text = lambda *args: subprocess.run([BINARY, "clean", *args], env=self.env, text=True, capture_output=True, timeout=20, check=True).stdout
        self.assertNotIn("Docker", text("--dry-run"))
        self.mac.docker(self, running=False)
        self.assertIn("Disk image \u00b7 3.0MB \u00b7 Docker is not running", text("--dry-run"))
        (self.home / "Library/Containers/com.docker.docker/Data/vms/0/data/Docker.raw").unlink()
        self.assertIn("Size unknown \u00b7 Docker is not running", text("--dry-run"))
        self.assertEqual(self.mac.calls("docker"), [])
        self.mac.docker(self)
        self.assertNotIn("docker", json.dumps(json.loads(text("--json"))).lower().replace("com.docker", ""))
        self.assertEqual(self.mac.calls("docker"), [])


if __name__ == "__main__":
    unittest.main()
