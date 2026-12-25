"""Exercise what the gates start outside Blood: tests/pool.py with real processes,
the hook, the setup and a commit in a clone. Nothing here compiles or starts Drift.
The gates themselves have their tests in tools/gate/tests."""

import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


class Verification(unittest.TestCase):
    def assert_all_passed(self, outcome, names):
        """The rule of check_cases in tools/gate/src/steps.blood."""
        self.assertEqual((sorted(outcome.passed), outcome.testsRun, outcome.failed, outcome.skipped, outcome.expectedFailures), (sorted(names), len(names), [], [], []))

    def test_cases_in_several_processes_each_count_once(self):
        """The real processes, on small cases beside a copy of tests/pool.py."""
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            for part in ("pool.py", "libraries.py"):
                (folder / part).write_text((ROOT / "tests" / part).read_text())
            made = folder / "made"
            made.mkdir()
            self.enterContext(mock.patch.dict(os.environ, TMPDIR=str(made)))
            (folder / "test_small.py").write_text(f"""import contextlib, os, select, sys, threading, time, unittest
from pathlib import Path
from unittest import mock
from libraries import library
from pool import Share, mine
LOG = Path({str(folder / "log")!r})
def note(text):
    with LOG.open("a") as log: log.write(text + "\\n")
def keep_a_library():
    # A real folder for the whole process, without a compiler.
    with mock.patch("subprocess.run"): folder = library("").parent
    assert folder.is_dir() and folder.parent == Path({str(made)!r})
    note(f"library {{folder.name}}")
def prepare():
    if "UNPREPARED" in os.environ: sys.exit(5)
    keep_a_library()
class Small(unittest.TestCase):
    def test_a(self): note("a"); print("printed by a")
    def test_b(self): note("b")
    def test_program(self):
        # What every real case starts, and whether it takes it for the simulated one.
        sys.path.append({str(ROOT / "tests")!r})
        import test_cli
        note(f"{{test_cli.BINARY}} {{test_cli.SIMULATED}}")
    def test_shared(self):
        for number in mine(range(7)): note(f"shared {{number}} {{os.getpid()}}")
        for letter in mine("xyz"): note(f"shared {{letter}} {{os.getpid()}}")
    def test_uneven(self):
        for number in mine(range(3 + Share.part)): pass
    def test_library(self): keep_a_library()
    def test_one_part_fails(self):
        for number in mine(range(4)):
            with self.subTest(number): self.assertNotEqual(number, 2, "two is wrong")
    def test_copies(self):
        # A child closes its copies of all open files while it still waits for
        # them, as when Drift looks at a program that has only just started.
        child = os.fork()
        if not child:
            ends = [int(number) for number in os.listdir("/dev/fd") if int(number) > 2]
            def wait(end):
                with contextlib.suppress(OSError, ValueError): select.select([end], [], [])
            for end in ends: threading.Thread(target=wait, args=(end,), daemon=True).start()
            time.sleep(.1)
            for end in ends:
                with contextlib.suppress(OSError): os.close(end)
            os._exit(0)
        os.waitpid(child, 0)
    def test_copies_then_another(self): pass
    def test_fails(self): self.fail("on purpose")
    def test_skips(self): self.skipTest("on purpose")
    @unittest.expectedFailure
    def test_expected(self): self.fail("on purpose")
    def test_ends_the_process(self): os._exit(3)
    def test_alone(self): note("alone begins"); time.sleep(.1); note("alone ends")
    def test_waits(self):
        self.addCleanup(note, "cleaned up")
        keep_a_library()
        for number in range(3):
            with self.subTest(number): note(f"waits {{os.getpid()}}"); time.sleep(60)
""")
            # Stands in for the scanner matrix, which starts programs too.
            (folder / "beside.py").write_text(f"""import os, subprocess, sys, tempfile, time
from pathlib import Path
def note(text):
    with Path({str(folder / "log")!r}).open("a") as log: log.write(text + "\\n")
if sys.argv[1] == "child": note(f"child {{os.getpid()}}"); time.sleep(60)
if sys.argv[1] == "ends": time.sleep(.5); note("beside ends"); print("printed beside")
if sys.argv[1] == "fails": sys.exit(4)
if sys.argv[1] == "leaves": subprocess.Popen([sys.executable, __file__, "child"], stdout=subprocess.DEVNULL); time.sleep(.5)
if sys.argv[1] == "waits":
    Path(tempfile.mkdtemp(), "locked").mkdir(0)
    note(f"beside {{os.getpid()}}")
    subprocess.check_output([sys.executable, __file__, "child"])
""")

            def beside(how, check=str, seconds=30):
                return [([sys.executable, folder / "beside.py", how], check, seconds)]

            def gone(pid):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
                return False
            pool, log = runpy.run_path(str(folder / "pool.py"), run_name="pool"), folder / "log"

            def run(*cases, **options):
                log.write_text("")
                names = {f"test_small.Small.test_{case}" for case in cases}
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    outcome = pool["run"](names, **{"alone": set(), "parts": {}, **options})
                return outcome, names, said.getvalue(), log.read_text().splitlines()
            parts = {"test_small.Small.test_shared": 3}
            outcome, names, said, notes = run("a", "b", "shared", "alone", alone={"test_small.Small.test_alone"}, parts=parts)
            self.assert_all_passed(outcome, names)
            self.assertEqual(notes[-2:], ["alone begins", "alone ends"])
            shared = [note.split()[1] for note in notes if note.startswith("shared")]
            self.assertEqual(sorted(shared), sorted("0123456xyz"))
            self.assertRegex(said, r"(?m)^printed by a\ntest_small\.Small\.test_a \.\.\. ok \(\d+\.\d s, 0 starts of Drift\)$")
            self.assertRegex(said, r"(?m)^test_small\.Small\.test_shared \.\.\. ok \(\d+\.\d s in 3 parts, 0 starts of Drift\)$")
            # A process still hears its next case after that, five times.
            for _ in range(5):
                outcome, names, _, _ = run("copies", "copies_then_another", workers=1)
                self.assert_all_passed(outcome, names)
            # The release binary, unless the run names another program.
            # What this process inherited never names one, for no kind of worker.
            shipped, other = f"{ROOT / 'drift'} False", folder / "other"
            for inherited in ({}, dict(TEST_PROGRAM="/usr/bin/false")):
                for options in ({}, dict(alone={"test_small.Small.test_program"})):
                    with self.subTest(inherited=inherited, options=options), mock.patch.dict(os.environ, inherited):
                        self.assertEqual(run("program", **options)[3], [shipped])
                        self.assertEqual(run("program", program=other, **options)[3], [f"{other} True"])
            by_hand = subprocess.check_output([sys.executable, "-B", "-c", "import test_cli; print(test_cli.BINARY, test_cli.SIMULATED)"],
                                              cwd=ROOT / "tests", env=dict(os.environ, TEST_PROGRAM="/usr/bin/false"), text=True)
            self.assertEqual(by_hand.strip(), shipped)
            # Whole, when nobody splits it.
            self.assertEqual(len([note for note in run("shared")[3]]), 10)
            for case, why, options in (("fails", "on purpose", {}), ("skips", "", {}), ("expected", "", {}), ("missing", "has no attribute", {}),
                                       # Without inputs every part would run all of it, and with other inputs in each part some are lost.
                                       ("b", "did not run each input once", dict(parts={"test_small.Small.test_b": 2})),
                                       ("uneven", "did not run each input once", dict(parts={"test_small.Small.test_uneven": 2})),
                                       ("one_part_fails", "two is wrong", dict(parts={"test_small.Small.test_one_part_fails": 2}))):
                with self.subTest(case=case):
                    outcome, names, said, _ = run("a", case, **options)
                    self.assertIn(why, said)
                    self.assertEqual(outcome.testsRun, 2)
                    with self.assertRaises(AssertionError):
                        self.assert_all_passed(outcome, names)
            # Another command has ended before the first case that needs the Mac alone, and its failure counts.
            said = []
            notes = run("a", "alone", alone={"test_small.Small.test_alone"}, beside=beside("ends", said.append))[3]
            self.assertEqual((sorted(notes[:-2]), notes[-2:], said), (["a", "beside ends"], ["alone begins", "alone ends"], ["printed beside\n"]))
            # What it needs is made beside the others, by its own process.
            options = dict(alone={"test_small.Small.test_library"}, prepared={"test_small"})
            outcome, _, _, notes = run("a", "library", beside=beside("ends"), **options)
            made_first, last = [row for row in notes if row.startswith("library")]
            self.assertEqual((len(outcome.passed), made_first, notes[-1]), (2, last, last))
            self.assertIn("beside ends", notes[:-1])
            self.assertEqual(list(made.iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, "test_small ended with 5"), mock.patch.dict(os.environ, UNPREPARED="1"), open(os.devnull, "w") as quiet, contextlib.redirect_stderr(quiet):
                run("a", "library", **options)
            with self.assertRaisesRegex(ValueError, "invalid literal"):
                run("a", beside=beside("ends", int))
            with self.assertRaisesRegex(RuntimeError, "ended with 4"):
                run("a", beside=beside("fails"))
            with self.assertRaisesRegex(RuntimeError, "ended with 1"), mock.patch.dict(os.environ, PYTHONUNBUFFERED="1"):
                run("a", beside=beside("waits", seconds=1.5))
            for row in log.read_text().splitlines():
                self.assertTrue(row == "a" or gone(int(row.split()[1])), row)
            # Nothing that it started is left, even when it ended well.
            child = [row for row in run("a", beside=beside("leaves"))[3] if row.startswith("child")]
            self.assertTrue(child and gone(int(child[0].split()[1])), child)
            self.assertEqual(list(made.iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, r"test_ends_the_process ended with 3\. Before that it ran (no case|test_small\.Small\.test_a)"):
                run("a", "ends_the_process")
            # What a process made for all its cases goes with it, after success and failure.
            for options in ({}, dict(alone={"test_small.Small.test_library"})):
                outcome, names, _, notes = run("library", "fails", **options)
                self.assertEqual((outcome.passed, len(notes)), (["test_small.Small.test_library"], 1))
                self.assertEqual(list(made.iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, "ended with 3"):
                run("library", "ends_the_process", workers=2)
            self.assertEqual(list(made.iterdir()), [])
            # Nothing goes on after a run that was interrupted or killed, and
            # nothing stays. The next run gets the lock when all have ended.
            # Started like a gate does. "gone" is a gate that is killed, so only this
            # command is left to notice it.
            (folder / "gate.py").write_text(f"""import fcntl, json, os, signal, subprocess, sys
# This test may run in the background, where Control-C is ignored.
signal.signal(signal.SIGINT, signal.SIG_DFL)
lock = open({str(folder / "lock")!r}, "w")
fcntl.flock(lock, fcntl.LOCK_EX)
order = dict(cases=[dict(name=name, alone=False, parts=0) for name in sys.argv[2:]], workers=4, program=None, neighbors=[], prepared=[], held=[lock.fileno()],
             beside=[dict(label="beside", command=[sys.executable, {str(folder / "beside.py")!r}, "waits"], seconds=60)], out={str(folder / "evidence")!r})
command = [sys.executable, "-B", {str(folder / "pool.py")!r}, "run", json.dumps(order)]
os.set_inheritable(lock.fileno(), True)
if sys.argv[1] == "gone": subprocess.run(command, pass_fds=[lock.fileno()])
os.execv(sys.executable, command)
""")
            for how, number in (("asked", signal.SIGINT), ("asked", signal.SIGTERM), ("asked", signal.SIGKILL), ("gone", signal.SIGKILL)):
                for cases in (("test_small.Small.test_waits",), ()):
                    with self.subTest(how=how, signal=number, cases=cases):
                        log.write_text("")
                        gate = subprocess.Popen([sys.executable, "-B", folder / "gate.py", how, *cases], cwd=folder, stderr=subprocess.DEVNULL)
                        self.addCleanup(gate.wait)
                        self.addCleanup(gate.kill)
                        end, wanted = time.monotonic() + 20, {"beside", "child", *(["library", "waits"] if cases else [])}
                        while {row.split()[0] for row in log.read_text().splitlines()} != wanted or not log.read_text().endswith("\n"):
                            self.assertLess(time.monotonic(), end)
                            time.sleep(.02)
                        started = [int(row.split()[1]) for row in log.read_text().splitlines() if not row.startswith("library")]
                        with (folder / "lock").open("w") as lock:
                            with self.assertRaises(BlockingIOError):
                                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            # To this process alone, as from another one and not from a terminal.
                            gate.send_signal(number)
                            while True:
                                try:
                                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                                    break
                                except BlockingIOError:
                                    self.assertLess(time.monotonic(), end)
                                    time.sleep(.005)
                            notes = sorted(row.split()[0] for row in log.read_text().splitlines())
                            left = list(made.iterdir())
                            # A process gives up the lock a moment before it is gone itself.
                            time.sleep(.2)
                            self.assertEqual([pid for pid in started if not gone(pid)], [])
                        self.assertEqual((notes, left), (sorted([*wanted, *(["cleaned"] if cases else [])]), []))

    def test_a_simulated_case_that_needs_a_real_answer_fails(self):
        """The simulated program sees no open file and no other program, so a
        case that has one would pass without its check."""
        with tempfile.TemporaryDirectory() as name:
            tests, drift = Path(name).resolve() / "copy/tests", Path(name).resolve() / "drift"
            tests.mkdir(parents=True)
            (tests / "pool.py").write_text((ROOT / "tests/pool.py").read_text())
            shutil.copyfile("/bin/sleep", drift)
            drift.chmod(0o755)
            # macOS ends a copy of its own programs that still has their signature.
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", drift], check=True, capture_output=True)
            (tests / "test_small.py").write_text(f"""import contextlib, os, pty, signal, subprocess, sys, tempfile, time, unittest
from pool import Watch
DRIFT, OTHER = {str(drift)!r}, ["/bin/sleep", "60"]
class Small(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = os.path.join(folder.name, "file")
        with open(self.file, "w"): pass
    def start(self, *command):
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child
    def test_plain(self):
        # A write between two steps and a program that has ended are fine.
        subprocess.run(["/usr/bin/true"], check=True)
        self.start(DRIFT, "60")
        with open(self.file, "a"): pass
        sys.audit("drift.session")
    def test_harness(self):
        # So are a file of the harness, one without a name and a copy of this
        # process that has started nothing yet.
        with open(self.file, "ab") as clock, tempfile.TemporaryFile():
            Watch.ours.add(os.path.realpath(clock.name))
            copy = os.fork()
            if not copy: time.sleep(60)
            self.addCleanup(os.waitpid, copy, 0)
            self.addCleanup(os.kill, copy, signal.SIGKILL)
            self.start(DRIFT, "60")
            sys.audit("drift.session")
    def test_held_before(self):
        with open(self.file): self.start(DRIFT, "60")
    def test_held_append(self):
        with open(self.file, "ab"): self.start(DRIFT, "60")
    def test_held_update(self):
        with open(self.file, "r+b"): self.start(DRIFT, "60")
    def test_held_folder(self):
        folder = os.open(os.path.dirname(self.file), os.O_RDONLY)
        self.addCleanup(os.close, folder)
        self.start(DRIFT, "60")
    def test_held_inside(self):
        with contextlib.chdir(os.path.dirname(self.file)): self.start(DRIFT, "60")
    def test_held_later(self):
        self.start(DRIFT, "60")
        with open(self.file, "ab"): sys.audit("drift.session")
    def test_held_beside(self):
        self.start(DRIFT, "60")
        with open(self.file), open(os.devnull): pass
    def test_python(self):
        self.start(sys.executable, "-c", "import time; time.sleep(60)")
        self.start(DRIFT, "60")
    def test_program(self):
        self.start(*OTHER)
        self.start(DRIFT, "60")
    def test_program_later(self):
        self.start(DRIFT, "60")
        self.start(*OTHER)
        sys.audit("drift.session")
    def test_terminal(self):
        self.start(*OTHER)
        pid, fd = pty.fork()
        if not pid: os.execv(DRIFT, ["drift", "0"])
        os.waitpid(pid, 0)
        os.close(fd)
""")
            pool = runpy.run_path(str(tests / "pool.py"), run_name="pool")
            wrong = {**{f"held_{how}": "held .* open" for how in ("before", "append", "update", "folder", "inside", "later", "beside")},
                     **dict.fromkeys(("program", "program_later", "terminal"), "ran /bin/sleep"), "python": "ran .*[Pp]ython.*"}
            fine = {f"test_small.Small.test_{case}" for case in ("plain", "harness")}
            names = fine | {f"test_small.Small.test_{case}" for case in wrong}
            # Every process keeps the lock of the run, which is no file of a case.
            lock = self.enterContext(tempfile.NamedTemporaryFile())
            for program, passed in ((None, names), (drift, fine)):
                with self.subTest(program=program), contextlib.redirect_stdout(io.StringIO()) as said:
                    outcome = pool["run"](names, alone=set(), parts={}, program=program, held=(lock.fileno(),))
                self.assertEqual(set(outcome.passed), passed, said.getvalue())
            for case, why in wrong.items():
                self.assertRegex(said.getvalue(), rf"test_{case} {why} beside a program that cannot see it")

    def test_integration_tests_a_commit_and_shows_its_result(self):
        """The commit is tested, not the files beside it, and its result is
        shown for exactly that commit."""
        # Compiled once, before anything starts it in the clone.
        built = subprocess.run([ROOT / "tools/gate/start"], text=True, capture_output=True)
        self.assertEqual((built.returncode, built.stderr), (1, "Start a gate with its script, scripts/verify-*\n"), built)
        with tempfile.TemporaryDirectory() as tmp:
            repo, seen = Path(tmp) / "repo", Path(tmp) / "seen"
            (repo / "scripts").mkdir(parents=True)
            (Path(tmp) / "bin").mkdir()
            env = dict(PATH=f"{tmp}/bin:/usr/bin:/bin", HOME=tmp, TMPDIR=tmp, GIT_CONFIG_NOSYSTEM="1")
            hub = Path(tmp) / "bin/gh"
            hub.write_text(f'#!/bin/sh\necho "$@" >> "{seen}"\n[ ! -e "{tmp}/offline" ] || {{ echo "HTTP 422" >&2; exit 1; }}\n')
            hub.chmod(0o755)

            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org", *args], env=env, cwd=repo, text=True).strip()
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "before")
            script = repo / "scripts/verify-integration"
            # The copy in the commit only says what it was given.
            script.write_text('#!/bin/sh\ncd "$(dirname "$0")/.."\n[ "$1" = --here ] && [ ! -e .git ] || exit 9\n[ ! -e wait ] || { trap \'touch "$TMPDIR/cleaned"; exit 1\' TERM; touch "$TMPDIR/begun"; while :; do sleep 0.05; done; }\nexit "$(cat code)"\n')
            script.chmod(0o755)
            commits = {}
            for code in "03":
                (repo / "code").write_text(code)
                git("add", ".")
                git("commit", "-qm", code)
                commits[code] = git("rev-parse", "HEAD")
            # On GitHub, main moves without this clone.
            hosted = Path(tmp) / "hosted.git"
            git("init", "-q", "--bare", str(hosted))
            git("remote", "add", "origin", str(hosted))
            git("push", "-q", "origin", "HEAD~2:refs/heads/main", "HEAD:refs/heads/topic")
            git("--git-dir", str(hosted), "update-ref", "refs/heads/main", commits["0"])
            (repo / "code").write_text("5")

            gate = ROOT / "tools/gate/.blood/gate"

            def run(*given):
                seen.write_text("")
                run = subprocess.run([gate, "integration", *given], env=env, cwd=repo, text=True, capture_output=True)
                return run, shown()

            def shown():
                return re.findall(r"statuses/(\w+) -f state=(\w+) -f context=Integration tests \(Mac\)", seen.read_text())
            for given, code, state in (((), "0", "success"), (("HEAD",), "3", "failure")):
                result, told = run(*given)
                self.assertEqual((result.returncode, told), (int(code != "0"), [(commits[code], "pending"), (commits[code], state)]), result)
            (Path(tmp) / "offline").touch()
            result, _ = run("HEAD")
            self.assertEqual((result.returncode, result.stderr.count("Not shown on GitHub: HTTP 422")), (1, 2), result)
            result, told = run("HEAD~2")
            self.assertIn("has no scripts/verify-integration", result.stderr)
            self.assertEqual((result.returncode, told), (1, []))
            # An interrupted run lets the copy clean up, says so and leaves nothing.
            (Path(tmp) / "offline").unlink()
            (repo / "wait").touch()
            git("add", "wait")
            git("commit", "-qm", "wait")
            waits = git("rev-parse", "HEAD")
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                with self.subTest(signal=number):
                    for name in ("begun", "cleaned"):
                        (Path(tmp) / name).unlink(missing_ok=True)
                    seen.write_text("")
                    running = subprocess.Popen([gate, "integration", "HEAD"], env=env, cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    self.addCleanup(running.kill)
                    end = time.monotonic() + 20
                    while not (Path(tmp) / "begun").exists():
                        self.assertLess(time.monotonic(), end)
                        time.sleep(.02)
                    running.send_signal(number)
                    _, err = running.communicate(timeout=20)
                    self.assertEqual((running.returncode, err, shown()), (1, "Stopped before the end\n", [(waits, "pending"), (waits, "error")]))
                    self.assertTrue((Path(tmp) / "cleaned").exists())
                    self.assertEqual(list(Path(tmp).glob("*drift-*")) + list(Path(tmp).glob(".*drift-*")), [])
            # An old copy of main never stands in for the one that is out of reach.
            hosted.rename(hosted.with_name("gone.git"))
            result, told = run()
            self.assertIn("Cannot get main from GitHub", result.stderr)
            self.assertEqual((result.returncode, told), (1, []))

    def test_setup_keeps_every_hook_that_may_exist(self):
        """An unreadable answer about hooks is not the answer that there are none."""
        def own(hooks):
            (hooks / "pre-commit").write_text("#!/bin/sh\necho ran >> hook-ran\n")
            (hooks / "pre-commit").chmod(0o755)

        def closed(hooks):
            own(hooks)
            hooks.chmod(0o111)
            # Root reads every folder, so the case would show nothing there.
            with self.assertRaises(PermissionError):
                os.listdir(hooks)

        def missing(hooks):
            shutil.rmtree(hooks)

        def dangling(hooks):
            shutil.rmtree(hooks)
            hooks.symlink_to("gone")

        def samples(hooks):
            (hooks / "pre-commit.sample").write_text("")

        cases = [(None, samples, True, False), (None, missing, True, False), (None, own, False, True), (None, closed, False, True),
                 (None, dangling, False, False), (".own", samples, False, False), ("", samples, False, False), (".githooks", samples, True, False)]
        for path, prepare, turned_on, runs in cases:
            with self.subTest(path=path, folder=prepare.__name__), tempfile.TemporaryDirectory() as tmp:
                repo, tools = Path(tmp) / "repo", Path(tmp) / "tools"
                tools.mkdir()
                (tools / "blood").write_text("#!/bin/sh\necho \"$@\"\n")
                (tools / "blood").chmod(0o755)
                env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
                env.update(HOME=tmp, XDG_CONFIG_HOME=tmp, GIT_CONFIG_NOSYSTEM="1", PATH=f"{tools}:{env['PATH']}")

                def git(*args, check=True):
                    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
                                          cwd=repo, env=env, check=check, text=True, capture_output=True).stdout
                subprocess.run(["git", "init", "-q", repo], env=env, check=True)
                for name in ("scripts/setup", ".githooks/pre-push"):
                    (repo / name).parent.mkdir()
                    shutil.copy2(ROOT / name, repo / name)
                hooks = repo / ".git/hooks"
                hooks.mkdir(exist_ok=True)
                prepare(hooks)
                self.addCleanup(lambda hooks=hooks: hooks.is_dir() and hooks.chmod(0o755))
                if path is not None:
                    git("config", "core.hooksPath", path)
                before = git("config", "--list", "--local")
                for _ in range(2):
                    done = subprocess.run([repo / "scripts/setup"], cwd=tmp, env=env, text=True, capture_output=True)
                    self.assertEqual(done.returncode, 0, done)
                    self.assertIn("pkg fetch\n", done.stdout)
                    self.assertEqual("Left your Git hooks" in done.stdout, not turned_on, done)
                    if turned_on:
                        self.assertEqual(git("config", "core.hooksPath"), ".githooks\n")
                    else:
                        self.assertEqual(git("config", "--list", "--local"), before)
                git("commit", "-q", "--allow-empty", "-m", "one")
                self.assertEqual((repo / "hook-ran").exists(), runs)
                if hooks.is_dir():
                    hooks.chmod(0o755)

    def test_hook_exports_outgoing_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = dict(PATH="/usr/bin:/bin", HOME=tmp, TMPDIR=tmp, GIT_CONFIG_NOSYSTEM="1")

            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                                                *args], env=env, cwd=repo, text=True).strip()

            git("init", "-q")
            gate = repo / "scripts" / "verify-push"
            gate.parent.mkdir()
            # Only the stores of Blood are left from the push before, each beside its package.
            gate.write_text('#!/bin/sh\ncd "$(dirname "$0")/.."\ncase "$PWD" in */.git/drift-push) ;; *) exit 9 ;; esac\n'
                            '[ ! -e left ] && [ ! -e tools/gate/left ] || exit 8\nmkdir -p .blood tools/gate/.blood\necho run >> .blood/runs\necho run >> tools/gate/.blood/runs\ntouch left tools/gate/left\n'
                            'value=$(cat marker)\necho "$value"\n[ "$value" != outgoing ] || exit 13\n')
            gate.chmod(0o755)
            (repo / "tools/gate").mkdir(parents=True)
            (repo / "tools/gate/package.blood").touch()
            marker = repo / "marker"
            marker.write_text("outgoing")
            git("add", ".")
            git("commit", "-qm", "outgoing")
            outgoing = git("rev-parse", "HEAD")
            marker.write_text("head")
            git("commit", "-qam", "other")
            marker.write_text("dirty")
            head = git("rev-parse", "HEAD")
            zero = "0" * 40

            def push(*updates):
                return subprocess.run([ROOT / ".githooks/pre-push"], cwd=repo, env=env, text=True,
                                      input="".join(line + "\n" for line in updates), capture_output=True)

            for branch in ("main", "feature/check"):
                run = push(f"HEAD {outgoing} refs/heads/{branch} {zero}")
                self.assertEqual(run.stdout, "outgoing\n", run)
                self.assertEqual(run.returncode, 13)
            skipped = push(f"(delete) {zero} refs/heads/old {head}",
                           f"refs/tags/test {outgoing} refs/tags/test {zero}")
            self.assertEqual(skipped.returncode, 0, skipped)
            self.assertEqual(skipped.stdout, "")
            combined = push(f"HEAD {head} refs/heads/topic {zero}",
                            f"HEAD {head} refs/heads/second {zero}",
                            f"HEAD {outgoing} refs/heads/other {head}")
            self.assertEqual(combined.stdout, "head\noutgoing\n", combined)
            self.assertEqual(combined.returncode, 13)
            self.assertEqual(marker.read_text(), "dirty")
            marker.write_text("outgoing")
            git("commit", "-qam", "again")
            push(f"HEAD {git('rev-parse', 'HEAD')} refs/heads/old {zero}")
            for store in (".blood", "tools/gate/.blood"):
                self.assertEqual((repo / ".git/drift-push" / store / "runs").read_text(), "run\n" * 5)
            # A commit from before the push check is refused. It gets no other check.
            git("mv", "scripts/verify-push", "scripts/verify-release")
            git("commit", "-qm", "old")
            old = push(f"HEAD {git('rev-parse', 'HEAD')} refs/heads/old {zero}")
            self.assertEqual((old.stdout, old.returncode), ("", 1), old)
            self.assertIn("has no scripts/verify-push", old.stderr)
            for store in (".blood", "tools/gate/.blood"):
                self.assertEqual((repo / ".git/drift-push" / store / "runs").read_text(), "run\n" * 5)
            git("reset", "-q", "--hard", "HEAD~1")
            # A file keeps its time as long as its content is the same, whatever
            # its commit says, because Blood reuses nothing for a newer file.
            copy = repo / ".git/drift-push/marker"
            os.utime(copy, (1, 1))
            git("commit", "-q", "--allow-empty", "-m", "same")
            push(f"HEAD {git('rev-parse', 'HEAD')} refs/heads/old {zero}")
            self.assertEqual((copy.read_text(), copy.stat().st_mtime), ("outgoing", 1))
            # Other content of the same size and time is still replaced.
            copy.write_text("OUTGOING")
            os.utime(copy, (1, 1))
            push(f"HEAD {git('rev-parse', 'HEAD')} refs/heads/old {zero}")
            self.assertEqual(copy.read_text(), "outgoing")
            self.assertGreater(copy.stat().st_mtime, 1)
            # The check of another push is waited for.
            with (repo / ".git/drift-push.lock").open("w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                waiting = subprocess.Popen([ROOT / ".githooks/pre-push"], cwd=repo, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.addCleanup(waiting.kill)
                waiting.stdin.write(f"HEAD {head} refs/heads/topic {zero}\n")
                waiting.stdin.close()
                said = waiting.stderr.readline() + waiting.stderr.readline()
                self.assertIn("Waiting for the check of another push", said)
                self.assertIsNone(waiting.poll())
            self.assertEqual((waiting.stdout.read(), waiting.wait(20)), ("head\n", 0))
            waiting.stdout.close()
            waiting.stderr.close()
