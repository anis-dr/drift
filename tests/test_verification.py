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
MUTATIONS = runpy.run_path(str(ROOT / "scripts/verify-mutations"))
MISSED = MUTATIONS["Missed"]
# Reads the source of the package it is started in, like the real one. The
# text after "value: " says what the test makes of it.
STAND_IN = """#!{python}
import hashlib, json, pathlib, sys, time
if sys.argv[1] == "--version": print("blood 0.0.22"); sys.exit()
if sys.argv[1] == "pkg": sys.exit()
source = pathlib.Path("src/rule.blood").read_text()
value = source.split("value: ")[1].strip()
if sys.argv[1] == "build":
    if value == "broken": sys.exit(1)
    pathlib.Path("drift").write_text("value: kept\\n" if value == "unnoticed" else source)
    sys.exit()
names = sys.argv[2:sys.argv.index("--engine")]
if value == "slow": time.sleep(20)
if value == "silent": sys.exit(1)
good = value in ("kept", "survives", "crashes")
place = 3 if value == "elsewhere" else 2 if "caught" in value else 1
detail = "" if good else f"blood failure: assert failed in drift:x (tests/rule_tests.blood:{place})"
if value == "trap": detail = "blood trap: ensures_violation in assert kept"
observation = dict(engine="native", stop="TimedOut" if value == "limit" else "Complete" if good else "Failed", ran=1, budget_reached=False, detail=detail)
cases = [dict(name=name, engine="native", cached=False, refusal="", cases=1, observation=observation) for name in names]
if value in ("empty", "broken"): cases = []
count = len(cases)
code = 2 if value == "broken" else int(not good)
digest = hashlib.sha256(b"value: kept\\n" if value == "stale" else source.encode()).hexdigest()
print(json.dumps(dict(choices=cases, picked=count, executed=count, passed=count * good, failed=count * (not good), cached=0, skipped=0,
    refused=int(value == "broken"), omitted=0, exit_code=code, ok=good, listing=value == "caught listing", exclusions=[],
    refusals=["did not compile"] if value == "broken" else [], evaluated="" if value == "broken" else digest,
    requested_engine="interp" if value == "caught interp" else "native")))
sys.exit(dict({"caught quietly": 0, "crashes": 139, "caught twice": 3}).get(value, code))
"""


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

    def test_only_a_fresh_failure_at_the_named_place_counts(self):
        mutant = MUTATIONS["Mutant"]("m", "src/a.blood", "a", "b", "drift.t", ("assert kept", '"2" != "1"'))
        seen = dict(engine="native", stop="Failed", ran=1, budget_reached=False,
                    detail='blood failure: assert failed in drift:drift.t#1 (tests/native/a_tests.blood:7)\n"2" != "1"')
        case = dict(name="drift.t", engine="native", cached=False, refusal="", cases=1, observation=seen)
        report = dict(choices=[case], picked=1, executed=1, passed=0, failed=1, cached=0, skipped=0, refused=0, omitted=0,
                      exclusions=[], refusals=[], evaluated="new", ok=False, exit_code=1, listing=False, requested_engine="native")

        def judge(exit, report, line="assert kept == 1"):
            asked = []
            evidence = MUTATIONS["judge_blood"](mutant, MUTATIONS["Run"](exit, report), "old", lambda *place: asked.append(place) or "\n" + line)
            self.assertEqual(asked, [("tests/native/a_tests.blood", 7)])
            self.assertIn(line, evidence)
        judge(1, report)

        def cases(**fault):
            return dict(report, choices=[dict(case, **fault)])

        def observed(**fault):
            return cases(observation=dict(seen, **fault))
        passed = dict(observed(stop="Complete", detail=""), passed=1, failed=0, ok=True, exit_code=0)
        for name, exit, fault, why in (
                ("stopped", None, None, "time limit"), ("stopped after its report", None, report, "time limit"), ("no report", 1, None, "no report"), ("not a report", 1, [report], "no report"),
                ("compile error", 2, dict(report, choices=[], picked=0, executed=0, failed=0, refused=1, refusals=["syntax"], evaluated="", exit_code=2), "exit 2: .*syntax"),
                ("crash after the report", 139, report, "exit 139"), ("killed after the report", -9, report, "exit -9"),
                ("done with a failure", 0, report, "does not fit"), ("failed with a pass", 1, passed, "does not fit"),
                ("another code in the report", 1, dict(report, exit_code=0), "does not fit"), ("ok beside a failure", 1, dict(report, ok=True), "does not fit"),
                ("no test", 1, dict(report, choices=[], picked=0, executed=0, failed=0), "instead of its test"), ("another test", 1, cases(name="drift.other"), "instead of its test"),
                ("two tests", 1, dict(report, choices=[case, case], picked=2), "instead of its test"),
                ("listing", 1, dict(report, listing=True), "listed, refused"), ("refusals", 1, dict(report, refusals=["x"]), "listed, refused"),
                ("refused", 1, dict(report, refused=1), "listed, refused"), ("refused case", 1, cases(refusal="no"), "listed, refused"),
                ("another engine asked for", 1, dict(report, requested_engine="interp"), "another engine"), ("another engine chosen", 1, cases(engine="interp"), "another engine"),
                ("another engine seen", 1, observed(engine="interp"), "another engine"), ("nothing seen", 1, cases(observation=None), "another engine"),
                ("unchanged source", 1, dict(report, evaluated="old"), "old result"), ("unnamed source", 1, dict(report, evaluated=""), "old result"),
                ("cached", 1, dict(report, cached=1), "old result"), ("cached case", 1, cases(cached=True), "old result"),
                ("skipped", 1, dict(report, skipped=1), "completely"), ("omitted", 1, dict(report, omitted=1), "completely"), ("excluded", 1, dict(report, exclusions=["x"]), "completely"),
                ("not executed", 1, dict(report, executed=0), "completely"), ("no case", 1, cases(cases=0), "completely"), ("not run", 1, observed(ran=0), "completely"),
                ("survived", 0, passed, "survived"), ("test limit", 1, observed(stop="TimedOut"), "no verdict"), ("search budget", 1, observed(budget_reached=True), "no verdict"),
                ("nothing failed", 1, dict(report, failed=0), "no verdict"),
                ("trap", 1, observed(detail='blood trap: assert kept "2" != "1"'), "before its assertion"),
                ("other values", 1, observed(detail=seen["detail"].replace('"2"', '"3"')), "somewhere else")):
            with self.subTest(fault=name), self.assertRaisesRegex(MISSED, why):
                judge(exit, fault)
        with self.assertRaisesRegex(MISSED, "somewhere else"):
            judge(1, report, "assert other")
        self.check_controls()

    def check_controls(self):
        """The unchanged copy counts only with every test complete and afresh."""
        seen = dict(engine="native", stop="Complete", ran=1, budget_reached=False, detail="")
        case = dict(name="a", engine="native", cached=False, refusal="", cases=1, observation=seen)
        other = dict(case, name="b")
        report = dict(choices=[other, case], picked=2, executed=2, passed=2, failed=0, cached=0, skipped=0, refused=0, omitted=0,
                      exclusions=[], refusals=[], ok=True, exit_code=0, listing=False, requested_engine="native")
        check = MUTATIONS["check_controls"]
        check(report, ["a", "b"])
        faults = [dict(choices=choices) for choices in ([], [case], [case, case], [case, other, other], [case, dict(case, name="c")])]
        faults += [dict(choices=[other, dict(case, **wrong)]) for wrong in (dict(cached=True), dict(cached=0), dict(refusal="no"), dict(cases=0), dict(cases=2), dict(engine="interp"),
                   *(dict(observation=dict(seen, **part)) for part in (dict(engine="interp"), dict(stop="Failed"), dict(ran=0), dict(ran=2), dict(budget_reached=True))))]
        faults += [dict(picked=1), dict(executed=1), dict(passed=1), dict(failed=1), dict(cached=1), dict(skipped=1), dict(refused=1), dict(omitted=1), dict(exclusions=["x"]),
                   dict(refusals=["x"]), dict(ok=False), dict(exit_code=1), dict(listing=True), dict(requested_engine="auto")]
        for fault in faults:
            with self.subTest(fault=fault), self.assertRaisesRegex(ValueError, "did not all pass afresh"):
                check(dict(report, **fault), ["a", "b"])

    def test_only_a_changed_program_and_the_named_assertion_count(self):
        mutant = MUTATIONS["Mutant"]("m", "src/a.blood", "a", "b", "test_a.A.test_b", ("self.assertIn(kept", "'x' not found"))
        failure = ["self.assertIn(kept, text)\n'x' not found in ''", True]
        report = dict(ran=1, errors=0, skipped=0, expected=0, failed=[failure])

        def judge(exit, report, built="new"):
            return MUTATIONS["judge_program"](mutant, MUTATIONS["Run"](exit, report), built, "old")
        self.assertEqual(judge(0, report), failure[0])
        for built in ("", "old"):
            with self.subTest(built=built), self.assertRaisesRegex(MISSED, "did not compile"):
                judge(0, report, built)
        other, later = ["self.assertTrue(other)\n'x' not found", True], ["self.assertIn(kept, text)\n'y' not found in ''", True]
        for name, exit, fault, why in (
                ("stopped", None, None, "time limit"), ("no report", 0, None, "no report"), ("failed after its report", 1, report, "exit 1"), ("killed after its report", -9, report, "exit -9"),
                ("no test", 0, dict(report, ran=0), "completely"), ("two tests", 0, dict(report, ran=2), "completely"), ("error", 0, dict(report, errors=1), "completely"),
                ("skipped", 0, dict(report, skipped=1), "completely"), ("expected", 0, dict(report, expected=1), "completely"), ("survived", 0, dict(report, failed=[]), "survived"),
                ("not an assertion", 0, dict(report, failed=[[failure[0], False]]), "somewhere else"), ("another line", 0, dict(report, failed=[other]), "somewhere else"),
                ("other values", 0, dict(report, failed=[later]), "somewhere else"), ("another one too", 0, dict(report, failed=[failure, other]), "somewhere else")):
            with self.subTest(fault=name), self.assertRaisesRegex(MISSED, why):
                judge(exit, fault)

    def test_every_mutant_is_one_change_of_the_current_source(self):
        mutants = MUTATIONS["MUTANTS"]
        check = MUTATIONS["check_mutants"]
        check(mutants)
        # The table is written by hand, so a mutant cannot disappear unnoticed.
        program = sum(map(MUTATIONS["is_program"], mutants))
        self.assertIn(f"\n| Mutants | {len(mutants)}: {len(mutants) - program} for proofs and native tests, {program} for the program | ",
                      (ROOT / "VERIFICATION.md").read_text())
        first = mutants[0]
        for fault in ((), (first, first), (first, first._replace(name="again")), (first._replace(file="tests/machine.py"),),
                      (first._replace(new=first.old),), (first._replace(at=()),), (first._replace(at=("", "x")),)):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                check(fault)
        registry, cases = ((ROOT / "tools/gate/src" / name).read_text() for name in ("registry.blood", "cases.blood"))
        for mutant in mutants:
            with self.subTest(mutant=mutant.name):
                self.assertEqual((ROOT / mutant.file).read_text().count(mutant.old), 1)
                self.assertIn(f'("{mutant.test}"', cases if MUTATIONS["is_program"](mutant) else registry)

    def test_the_mutation_gate_accepts_nothing_but_a_caught_change(self):
        """The whole runner on a small package with a stand-in for Blood."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            package, tools = root / "package", root / "tools"
            for folder in (package / "src", package / "tests", package / "proofs", package / ".blood", tools):
                folder.mkdir(parents=True)
            source = package / "src/rule.blood"
            source.write_text("value: kept\n")
            for name in ("package.blood", "package.lock"):
                (package / name).write_text("")
            (package / "tests/rule_tests.blood").write_text("assert setup\nassert kept\nassert other\n")
            (package / "tests/test_rule.py").write_text(
                "import atexit, os, pathlib, unittest\nTEXT = pathlib.Path('../drift').read_text()\nclass Rule(unittest.TestCase):\n"
                "    def test_kept(self):\n        if 'skips' in TEXT: self.skipTest('x')\n        if 'raises' in TEXT: raise OSError\n"
                "        if 'vanishes' in TEXT: os._exit(0)\n        if 'late' in TEXT: atexit.register(os._exit, 7)\n"
                "        self.assertNotIn('elsewhere', TEXT)\n        self.assertNotIn('caught', TEXT)\n")
            (tools / "blood").write_text(STAND_IN.replace("{python}", sys.executable))
            (tools / "blood").chmod(0o755)
            scope = MUTATIONS["main"].__globals__

            def gate(value, program=False, limit=60):
                """One change beside two that are caught, and what the runner says."""
                blood = lambda name, new: MUTATIONS["Mutant"](name, "src/rule.blood", "kept", new, "drift.rule", ("assert kept",))
                case = lambda name, new: MUTATIONS["Mutant"](name, "src/rule.blood", "value: kept", f"value: {new}", "test_rule.Rule.test_kept", ("self.assertNotIn('caught'", "'caught' unexpectedly found"))
                mutants = (blood("first", "caught"), (case if program else blood)("one", value), case("last", "caught by the program"))
                before, text, out = sorted(path.name for path in root.iterdir()), source.read_text(), io.StringIO()
                with mock.patch.dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", TMPDIR=str(root)), \
                        mock.patch.dict(scope, ROOT=package, MUTANTS=mutants, LIMIT=limit), mock.patch.object(sys, "argv", ["verify-mutations"]), \
                        mock.patch.object(tempfile, "tempdir", None), contextlib.redirect_stdout(out):
                    try:
                        scope["main"]()
                        code = None
                    except SystemExit as end:
                        code = end.code
                # The package is as it was, and no copy of it is left.
                self.assertEqual(source.read_text(), text)
                self.assertFalse((package / "drift").exists())
                self.assertEqual(sorted(path.name for path in root.iterdir()), before)
                return code, out.getvalue()

            for program, evidence in ((False, "blood failure: .*assert kept"), (True, r"self\.assertNotIn\('caught', TEXT\)")):
                code, text = gate("caught here", program)
                self.assertIsNone(code, text)
                self.assertRegex(text, f"CAUGHT one: {evidence}")
                self.assertIn("PASS 3 mutants caught", text)
            for program, value, why in ((False, "survives", "survived"), (False, "elsewhere", "failed somewhere else"), (False, "broken", "exit 2: .*did not compile"),
                                        (False, "silent", "no report, exit 1"), (False, "slow", "time limit"), (False, "stale", "an old result"),
                                        (False, "empty", "instead of its test"), (False, "limit", "no verdict: TimedOut"), (False, "trap", "before its assertion"),
                                        (False, "crashes", "exit 139"), (False, "caught twice", "exit 3"), (False, "caught quietly", "does not fit"),
                                        (False, "caught listing", "listed, refused"), (False, "caught interp", "another engine"),
                                        (True, "survives", "survived"), (True, "elsewhere", "failed somewhere else"), (True, "broken", "did not compile"),
                                        (True, "unnoticed", "without the change"), (True, "raises", "did not run completely"), (True, "skips", "did not run completely"),
                                        (True, "vanishes", "no report, exit 0"), (True, "caught late", "exit 7")):
                with self.subTest(program=program, value=value):
                    code, text = gate(value, program, 3 if value == "slow" else 60)
                    self.assertEqual(code, "1 of 3 mutants were not caught", text)
                    self.assertRegex(text, f"MISSED one: .*{why}")
            for body in ("value: gone\n", "value: kept kept\n"):
                source.write_text(body)
                with self.subTest(body=body), self.assertRaisesRegex(MISSED, "not once"):
                    scope["change"](package, MUTATIONS["Mutant"]("one", "src/rule.blood", "kept", "x", "drift.rule", ("x",)))
                self.assertEqual(source.read_text(), body)
            # Nothing counts when the unchanged copy already fails.
            source.write_text("value: caught kept\n")
            code, text = gate("caught here")
            self.assertRegex(code, "^Mutation control failed: ")
            self.assertNotIn("CAUGHT", text)
            with mock.patch.object(sys, "argv", ["verify-mutations", "one"]), self.assertRaises(SystemExit) as end:
                scope["main"]()
            self.assertIn("no filters", end.exception.code)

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
