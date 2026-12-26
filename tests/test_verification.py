"""Exercise what the gates start outside Blood: the processes of
tests/pool.py, the hook, the setup and a commit in a clone. Nothing here compiles
or starts Drift. The gates themselves have their tests in tools/gate/tests."""

import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from case import until


ROOT = Path(__file__).resolve().parents[1]


class Verification(unittest.TestCase):
    def test_fixture_builds_use_apple_clang_unless_a_compiler_is_set(self):
        from unittest.mock import patch
        from libraries import build_package

        with tempfile.TemporaryDirectory() as name, patch.dict(os.environ, PATH=name):
            folder = Path(name)
            blood = folder / "blood"
            blood.write_text('#!/bin/sh\nprintf %s "$BLOOD_CC" > compiler\n')
            blood.chmod(0o755)
            os.environ.pop("BLOOD_CC", None)
            build_package(folder)
            self.assertEqual((folder / "compiler").read_text(), "/usr/bin/clang")
            self.assertNotIn("BLOOD_CC", os.environ)
            os.environ["BLOOD_CC"] = "/custom/clang"
            build_package(folder)
            self.assertEqual((folder / "compiler").read_text(), "/custom/clang")

    def test_a_process_of_a_run_ends_soon_after_its_gate(self):
        """Nobody can tell the processes of a gate that was killed. They notice it,
        clean up and keep the lock until then. Control-C reaches them all at once.
        tools/gate/tests/schedule_tests.blood has the other ends of a run."""
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            tests, made, log = folder / "tests", folder / "made", folder / "log"
            shutil.copytree(ROOT / "tools/gate/tests/small", tests)
            for part in ("pool.py", "libraries.py"):
                shutil.copy(ROOT / "tests" / part, tests)
            made.mkdir()
            # Starts both kinds of process as a gate does.
            (folder / "gate.py").write_text("""import fcntl, json, os, signal, subprocess, sys
# This test may run in the background, where Control-C is ignored.
signal.signal(signal.SIGINT, signal.SIG_DFL)
lock = open("lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)
held, me = json.dumps([lock.fileno()]), str(os.getpid())
def start(*words):
    return subprocess.Popen([sys.executable, "-B", "tests/pool.py", *words], pass_fds=[lock.fileno()], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
beside, worker = start("beside", me, "60", held, sys.executable, "tests/beside.py", "waits"), start("work", me, held)
for case in sys.argv[1:]:
    print(json.dumps(dict(name=case, part=0, parts=1, watched=True)), file=worker.stdin, flush=True)
signal.pause()
""")

            def gone(pid):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
                return False
            for number, send in ((signal.SIGKILL, os.kill), (signal.SIGINT, os.killpg)):
                for cases in (("test_small.Small.test_waits",), ()):
                    with self.subTest(signal=number, cases=cases):
                        log.write_text("")
                        gate = subprocess.Popen([sys.executable, "-B", "gate.py", *cases], cwd=folder, env=dict(os.environ, TMPDIR=str(made)), stderr=subprocess.DEVNULL, start_new_session=True)
                        self.addCleanup(gate.wait)
                        self.addCleanup(gate.kill)
                        wanted = {"beside", "child", *(["library", "waits"] if cases else [])}
                        until(lambda: {row.split()[0] for row in log.read_text().splitlines()} == wanted and log.read_text().endswith("\n"), 20, "all have started", every=.02)
                        started = [int(row.split()[1]) for row in log.read_text().splitlines() if not row.startswith("library")]
                        with (folder / "lock").open("a") as lock:
                            with self.assertRaises(BlockingIOError):
                                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            send(gate.pid, number)

                            def free():
                                try:
                                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                                except BlockingIOError:
                                    return False
                                return True
                            until(free, 20, "the lock is free", every=.005)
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
            wrong = {**{f"held_{how}": "held .* open" for how in ("before", "append", "update", "folder", "inside", "later", "beside")},
                     **dict.fromkeys(("program", "program_later", "terminal"), "ran /bin/sleep"), "python": "ran .*[Pp]ython.*"}
            fine = {"plain", "harness"}
            # Every process keeps the lock of the run, which is no file of a case.
            lock = self.enterContext(tempfile.NamedTemporaryFile())
            for program, good in ((None, fine | set(wrong)), (drift, fine)):
                command = [sys.executable, "-B", tests / "pool.py", "work", str(os.getpid()), json.dumps([lock.fileno()]), *([program] if program else [])]
                with self.subTest(program=program), subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, pass_fds=[lock.fileno()]) as worker:
                    answers = {}
                    for case in sorted(fine | set(wrong)):
                        print(json.dumps(dict(name=f"test_small.Small.test_{case}", part=0, parts=1, watched=True)), file=worker.stdin, flush=True)
                        answers[case] = json.loads(worker.stdout.readline())
                    worker.stdin.close()
                    self.assertEqual(worker.wait(20), 0)
                    self.assertEqual({case for case, answer in answers.items() if answer["good"]}, good, answers)
            for case, why in wrong.items():
                self.assertRegex(answers[case]["said"], rf"test_{case} {why} beside a program that cannot see it")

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
                    until((Path(tmp) / "begun").exists, 20, "the check has begun", every=.02)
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
