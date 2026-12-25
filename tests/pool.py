"""One process that runs critical cases for a gate, and one that runs a command
beside them. tools/gate/src/schedule.blood says which case runs when and in which
process, and whether it passed. Here is only what has to be in Python: unittest,
and what can only be seen or ended from inside the process of a case.

    pool.py work GATE HELD [PROGRAM]             cases, asked on standard input
    pool.py beside GATE SECONDS HELD COMMAND...  a command that knows nothing of the run

GATE is the process that waits for this one. HELD lists the open files whose locks
last until every process of the run has ended. PROGRAM takes the place of the
release binary.

Nothing of an interrupted run may meet the next one. Every process ends soon
after the gate does, with all that it started, and keeps the lock until then.

A long case that repeats one check for many inputs passes them through mine(), so
that several processes can each run a part. Started by hand it runs whole."""
import contextlib
import ctypes
import fcntl
import importlib
import io
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

# Seconds in which an interrupted case has to clean up.
LEAVE = 15


# The program that the cases of this process start in place of the release binary.
# Only the gate can name one. Nothing in the environment does.
program = None


class Share:
    """Which inputs of the running case belong to this part."""
    part, parts, seen, taken = 0, 1, 0, 0


def mine(inputs):
    """The inputs that this part of a case runs, in their order."""
    for one in inputs:
        number, Share.seen = Share.seen, Share.seen + 1
        if number % Share.parts == Share.part:
            Share.taken += 1
            yield one


class Evidence(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []
        Leaving.result = self

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


class Watch:
    """The simulated program does not see a file that a case holds open or a
    program that it started. A case that has one while Drift starts or gets a key
    would pass without the check that it is about, so it fails here.

    Drift runs only on a Mac, and only there is anything asked. What the harness
    itself keeps open is in ours."""
    on, found, ours = False, set(), set()

    @classmethod
    def look(cls, event, given):
        starts = event == "os.forkpty" or event == "subprocess.Popen" and is_drift(given[1])
        if not cls.on or not starts and event not in ("open", "drift.session"):
            return
        running, drift = children(), os.path.realpath(program)
        if event == "open" and drift not in running:
            return
        cls.found |= {f"ran {path}" for path in running - {drift}}
        cls.found |= {f"held {path} open" for path in held() if path not in cls.ours}


def is_drift(words):
    return any(os.fsdecode(word).endswith("/drift") for word in words if not isinstance(word, int))


def children():
    """The programs that this process started and that still run. A child that
    has not started its program yet is only a copy of this process."""
    system, pids, facts, path = ctypes.CDLL(None), (ctypes.c_int * 4096)(), (ctypes.c_uint32 * 34)(), ctypes.create_string_buffer(4096)
    found = set()
    for pid in pids[:max(system.proc_listchildpids(os.getpid(), pids, ctypes.sizeof(pids)), 0)]:
        # PROC_PIDTBSDINFO begins with the flags, and PROC_FLAG_EXEC is one of them.
        if (system.proc_pidinfo(pid, 3, ctypes.c_uint64(0), facts, ctypes.sizeof(facts)) == ctypes.sizeof(facts) and facts[0] & 0x4000
                and system.proc_pidpath(pid, path, len(path)) > 0):
            found.add(os.fsdecode(path.value))
    return found


def held():
    """The files and folders of a case that this process has open, however it
    opened them, or works in. One without a name is no file of a home."""
    here, tests = os.path.realpath(tempfile.gettempdir()) + "/", os.path.realpath(Path(__file__).parents[1]) + "/"
    paths = {os.getcwd()}
    for number in map(int, os.listdir("/dev/fd")):
        with contextlib.suppress(OSError):
            facts = os.fstat(number)
            if facts.st_nlink and (stat.S_ISREG(facts.st_mode) or stat.S_ISDIR(facts.st_mode)):
                paths.add(os.fsdecode(fcntl.fcntl(number, fcntl.F_GETPATH, bytes(1024)).split(b"\0")[0]))
    return {path for path in paths if path.startswith(here) and not f"{path}/".startswith(tests)}


class Leaving:
    """How a process ends early: the run was interrupted, or is gone. A case
    that goes on alone would disturb the next run. The case that is interrupted
    still cleans up, and so does the process. After LEAVE seconds it ends anyway."""
    begun, result = False, None

    @classmethod
    def watch(cls, gate):
        def look(number, _):
            if number == signal.SIGALRM and cls.begun:
                os._exit(1)
            if cls.begun or number == signal.SIGALRM and os.getppid() == gate:
                return
            cls.begun = True
            signal.setitimer(signal.ITIMER_REAL, LEAVE)
            if cls.result:
                # unittest takes the exit for a failure of this input, and
                # would go on with the next one.
                cls.result.failfast = True
            sys.exit("the run was interrupted")
        for number in (signal.SIGALRM, signal.SIGTERM, signal.SIGINT):
            # A run in the background may ignore Control-C. Then so does this.
            if signal.getsignal(number) != signal.SIG_IGN:
                signal.signal(number, look)
        signal.setitimer(signal.ITIMER_REAL, 1, 1)

    @classmethod
    def done(cls):
        """No case runs any more. Nothing may interrupt what cleans up now."""
        cls.begun = True
        signal.setitimer(signal.ITIMER_REAL, 0)


def work(asked, answers):
    """One process. It reads a case and answers with what happened, until
    there is no more. What the case prints comes back with its answer."""
    started = 0

    def count(event, given):
        nonlocal started
        if event == "os.forkpty" or event == "subprocess.Popen" and is_drift(given[1]):
            started += 1
        Watch.look(event, given)
    if sys.platform == "darwin":
        # Before the first case, such as the lock of the run.
        Watch.ours |= held()
    sys.addaudithook(count)
    for line in asked:
        question = json.loads(line)
        name, Share.part, Share.parts = question["name"], question["part"], question["parts"]
        if not Share.parts:
            # Only what the cases of this module need. The files stay until
            # this process ends.
            importlib.import_module(name).prepare()
            print("{}", file=answers, flush=True)
            continue
        Share.seen = Share.taken = started = 0
        Watch.on, Watch.found = sys.platform == "darwin" and program is not None and question["watched"], set()
        said, begun = io.StringIO(), time.monotonic()
        with tempfile.TemporaryFile() as printed:
            kept = os.dup(1), os.dup(2)
            os.dup2(printed.fileno(), 1)
            os.dup2(printed.fileno(), 2)
            try:
                result = unittest.TextTestRunner(stream=said, verbosity=0, resultclass=Evidence).run(unittest.defaultTestLoader.loadTestsFromName(name))
            finally:
                Watch.on = False
                sys.stdout.flush()
                sys.stderr.flush()
                for number, old in enumerate(kept, 1):
                    os.dup2(old, number)
                    os.close(old)
            printed.seek(0)
            text = printed.read().decode(errors="replace")
        if Leaving.begun:
            return
        for what in sorted(Watch.found):
            said.write(f"{name} {what} beside a program that cannot see it. The case has to be live\n")
        print(json.dumps(dict(good=result.wasSuccessful() and not Watch.found, ran=result.testsRun, passed=result.passed, skipped=len(result.skipped), expected=len(result.expectedFailures),
                       seen=Share.seen, taken=Share.taken, milliseconds=round((time.monotonic() - begun) * 1000), started=started, printed=text, said=said.getvalue())), file=answers, flush=True)


def keep(command, gate, seconds):
    """Run a command that knows nothing of the run, and answer with its status.
    It has a folder for its files. When it ends, takes too long, or the run is
    interrupted or gone, all that it started is killed and the folder goes."""
    told = []
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        # Only noted, so that nothing is missed while the command starts.
        signal.signal(number, lambda *_: told.append("the run was interrupted"))
    with tempfile.TemporaryDirectory(prefix="drift-beside-") as folder:
        child = subprocess.Popen(command, env=dict(os.environ, TMPDIR=folder), stdin=subprocess.DEVNULL, start_new_session=True)
        end = time.monotonic() + seconds
        while child.poll() is None and not told and os.getppid() == gate:
            if time.monotonic() > end:
                told.append(f"still running after {seconds} s")
            time.sleep(.05)
        end = time.monotonic() + LEAVE
        while time.monotonic() < end:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                break
            except PermissionError:
                pass  # Only processes that have ended and are not collected yet.
            child.poll()
            time.sleep(.01)
    if told:
        sys.exit(f"{command}: {told[0]}")
    return child.wait()


def keep_to_itself(held):
    """What this process starts gets no copy of the locks."""
    for kept in json.loads(held):
        os.set_inheritable(kept, False)


def talk():
    """The pipes of the gate, away from the cases: what they start inherits
    standard input, and what they print is no answer."""
    asked, answers = open(os.dup(0)), open(os.dup(1), "w")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    os.dup2(2, 1)
    return asked, answers


if __name__ == "__main__":
    # The cases import this module by its name. Both have to be the same one.
    sys.modules["pool"] = sys.modules["__main__"]
    if sys.argv[1:2] == ["beside"]:
        keep_to_itself(sys.argv[4])
        sys.exit(keep(sys.argv[5:], int(sys.argv[2]), float(sys.argv[3])))
    elif sys.argv[1:2] == ["work"]:
        keep_to_itself(sys.argv[3])
        program = sys.argv[4] if sys.argv[4:] else None
        Leaving.watch(int(sys.argv[2]))
        try:
            work(*talk())
        except BrokenPipeError:
            pass  # Nobody waits for this answer any more.
        finally:
            Leaving.done()
    else:
        sys.exit(__doc__)
