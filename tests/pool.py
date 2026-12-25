"""Run the registered cases in several processes at once.

Each process runs one case after the other and takes the next one when it is
free. Every case makes its own home, so cases share no file. They still share
one thing: Drift looks at every process of this login. A case that is alone starts
a program that changes the answer for the others, or measures the Mac itself.
Those run after all others, one by one. The whole run holds the lock that
scripts/verify-release takes, so no second run changes that.

tools/gate/src/cases.blood names every case and how it runs. A gate starts this
file with `run` and its order as JSON, and reads the evidence from a file.

Another command that starts no Clean and measures nothing, such as the scanner
matrix, may run beside the cases. It has ended before the first case that is alone.

Nothing of an interrupted run may meet the next one. Every process ends soon
after the run does, with all that it started, and keeps the lock until then.

A long case that repeats one check for many inputs can be split into parts. The
order says into how many, and the case passes its inputs through mine(). Every part then
runs its share. All parts together have to run each input exactly once, or the
case fails. Without this file each case still runs whole."""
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
import threading
import time
import unittest

# Seconds in which an interrupted case has to clean up.
LEAVE = 15


# The program that the cases of this process start in place of the release binary.
# Only run() can name one. Nothing in the environment does.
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
        name, Share.part, Share.parts, watched = json.loads(line)
        if not Share.parts:
            # Only what the cases of this module need. The files stay until
            # this process ends.
            importlib.import_module(name).prepare()
            print("{}", file=answers, flush=True)
            continue
        Share.seen = Share.taken = started = 0
        Watch.on, Watch.found = sys.platform == "darwin" and program is not None and watched, set()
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
        print(json.dumps(dict(name=name, good=result.wasSuccessful() and not Watch.found, ran=result.testsRun, passed=result.passed, skipped=len(result.skipped), expected=len(result.expectedFailures),
                       seen=Share.seen, taken=Share.taken, seconds=time.monotonic() - begun, started=started, printed=text, said=said.getvalue())), file=answers, flush=True)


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


class Beside:
    """A command that runs beside the cases. Its output goes to check, which
    raises when it is wrong."""

    def __init__(self, command, check, seconds, held=()):
        self.command, self.check = command, check
        self.process = subprocess.Popen([sys.executable, "-B", __file__, "beside", str(os.getpid()), str(seconds), json.dumps(held), *map(str, command)],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, pass_fds=held, start_new_session=True)

    def finish(self):
        text = self.process.communicate()[0]
        if self.process.returncode:
            raise RuntimeError(f"{self.command} ended with {self.process.returncode}\n{text}")
        self.check(text)

    def leave(self):
        self.process.terminate()

    def stop(self):
        ended(self.process)


def ended(process):
    try:
        process.wait(LEAVE + 5)
    except subprocess.TimeoutExpired:
        print("A process of the run did not end by itself. It may have left files behind", file=sys.stderr)
        process.kill()
        process.wait()


class Worker:
    """One of the processes. It is asked over a pipe, because everything that a
    case starts inherits its standard input.

    A socket would not do. What a case starts has a copy of it for a moment. If
    that is closed while Drift or lsof looks at it, macOS ends every wait for the
    socket with "Bad file descriptor", here too."""

    def __init__(self, held=(), program=None):
        self.busy, self.before = False, "no case"
        (asked, ask), (answers, answer) = os.pipe(), os.pipe()
        self.ask, self.answers = open(ask, "w"), open(answers)
        with open(asked), open(answer, "w"):
            self.process = subprocess.Popen([sys.executable, "-B", __file__, "work", json.dumps([asked, answer]), str(os.getpid()), json.dumps(held), *([str(program)] if program else [])],
                                            stdin=subprocess.DEVNULL, pass_fds=(asked, answer, *held))

    def run(self, name, part, parts, watched=True):
        self.busy = True
        try:
            self.ask.write(json.dumps([name, part, parts, watched]) + "\n")
            self.ask.flush()
            answer = self.answers.readline()
        except BrokenPipeError:
            answer = ""
        if not answer:
            raise RuntimeError(f"the process that ran {name} ended with {self.process.wait()}. Before that it ran {self.before}")
        self.busy, self.before = False, name
        return json.loads(answer)

    def leave(self):
        """Without another case the process ends by itself and removes what it
        made for all its cases. In the middle of a case it has to be told."""
        with contextlib.suppress(OSError):
            self.ask.close()
        if self.busy:
            self.process.terminate()

    def stop(self):
        ended(self.process)
        self.answers.close()


class Outcome:
    """What all processes saw, with the fields of one result of unittest."""

    def __init__(self):
        self.passed, self.skipped, self.expectedFailures, self.failed, self.testsRun = [], [], [], [], 0

    def wasSuccessful(self):
        return not self.failed

    def add(self, name, answers):
        """All parts of one case. It counts as one, and only when each part
        passed and together they ran every input once."""
        why = [answer["said"] for answer in answers if not answer["good"] or answer["passed"] != [name] or answer["ran"] != 1]
        if len(answers) > 1 and (len({answer["seen"] for answer in answers}) != 1 or not answers[0]["seen"] or sum(answer["taken"] for answer in answers) != answers[0]["seen"]):
            why.append(f"the parts did not run each input once: {[(answer['taken'], answer['seen']) for answer in answers]}\n")
        self.testsRun += 1
        self.skipped += [name] * any(answer["skipped"] for answer in answers)
        self.expectedFailures += [name] * any(answer["expected"] for answer in answers)
        (self.failed if why else self.passed).append(name)
        parts = f" in {len(answers)} parts" if len(answers) > 1 else ""
        print("".join(answer["printed"] for answer in answers) + f"{name} ... {'FAILED' if why else 'ok'} "
              f"({sum(answer['seconds'] for answer in answers):.1f} s{parts}, {sum(answer['started'] for answer in answers)} starts of Drift)", flush=True)
        for text in why:
            print(text, flush=True)


def run(names, workers=4, alone=frozenset(), parts={}, neighbors=frozenset(), beside=(), held=(), prepared=frozenset(), program=None):
    """Every case once. The long ones begin first, so none is left at the end.
    neighbors start another program on purpose, which Watch otherwise refuses.
    beside has commands with their checks and limits in seconds. held are the
    open files whose locks last until every process has ended. program takes the
    place of the release binary."""
    outcome, lock, broken = Outcome(), threading.Lock(), []
    waiting = [(name, part, parts.get(name, 1)) for name in sorted(names - alone, key=lambda name: (-parts.get(name, 0), name)) for part in range(parts.get(name, 1))]
    found = {name: [] for name in names}

    def finish(name, answer, of):
        with lock:
            found[name].append(answer)
            if len(found[name]) == of:
                outcome.add(name, found[name])

    def take():
        try:
            worker = Worker(held, program)
            pool.append(worker)
            while not broken:
                with lock:
                    if not waiting:
                        return
                    name, part, of = waiting.pop(0)
                finish(name, worker.run(name, part, of, name not in neighbors), of)
        except BaseException as error:
            broken.append(error)

    def make():
        # One process for all cases that run alone.
        try:
            worker = Worker(held, program)
            pool.append(worker)
            last.append(worker)
            for module in sorted({name.split(".")[0] for name in names & alone} & prepared):
                worker.run(module, 0, 0)
        except BaseException as error:
            broken.append(error)

    def follow(other):
        try:
            other.finish()
        except BaseException as error:
            broken.append(error)
    pool, last = [], []
    try:
        threads = [threading.Thread(target=take, daemon=True) for _ in range(min(workers, len(waiting)))]
        for given in beside:
            pool.append(Beside(*given, held=held))
            threads.append(threading.Thread(target=follow, args=(pool[-1],), daemon=True))
        if names & alone:
            threads.append(threading.Thread(target=make, daemon=True))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if broken:
            raise broken[0]
        for name in sorted(names & alone):
            finish(name, last[0].run(name, 0, 1), 1)
    except BaseException as error:
        # No thread takes another case.
        broken.append(error)
        raise
    finally:
        for worker in pool:
            worker.leave()
        for worker in pool:
            worker.stop()
    return outcome


def obey(order):
    """Run what a gate ordered and write what happened. Only the gate judges it,
    so a failed case is no error here. An interrupted gate is, and one that is gone."""
    gate, told = os.getppid(), []

    def look(number, _):
        if not told and (number != signal.SIGALRM or os.getppid() != gate):
            told.append(number)
            sys.exit("the run was interrupted")
    for number in (signal.SIGALRM, signal.SIGTERM):
        signal.signal(number, look)
    signal.setitimer(signal.ITIMER_REAL, 1, 1)
    for kept in order["held"]:
        os.set_inheritable(kept, False)
    begun, said = time.monotonic(), [None] * len(order["beside"])

    def keeps(place, label):
        def check(text):
            print(f"{text.rstrip()}\n{label}: {time.monotonic() - begun:.0f} s", flush=True)
            said[place] = text
        return check
    cases = order["cases"]
    outcome = run({case["name"] for case in cases}, order["workers"], {case["name"] for case in cases if case["alone"]},
                  {case["name"]: case["parts"] for case in cases if case["parts"]}, set(order["neighbors"]),
                  [(side["command"], keeps(place, side["label"]), side["seconds"]) for place, side in enumerate(order["beside"])],
                  order["held"], set(order["prepared"]), order["program"])
    Path(order["out"]).write_text(json.dumps(dict(ran=outcome.testsRun, passed=outcome.passed, failed=outcome.failed, skipped=outcome.skipped,
                                                  expected=outcome.expectedFailures, beside=said)))


if __name__ == "__main__":
    # The cases import this module by its name. Both have to be the same one.
    sys.modules["pool"] = sys.modules["__main__"]
    if sys.argv[1:2] == ["beside"]:
        for kept in json.loads(sys.argv[4]):
            os.set_inheritable(kept, False)
        sys.exit(keep(sys.argv[5:], int(sys.argv[2]), float(sys.argv[3])))
    elif sys.argv[1:2] == ["work"]:
        for kept in json.loads(sys.argv[4]):
            os.set_inheritable(kept, False)
        program = sys.argv[5] if sys.argv[5:] else None
        asked, answers = json.loads(sys.argv[2])
        for end in asked, answers:
            os.set_inheritable(end, False)
        Leaving.watch(int(sys.argv[3]))
        try:
            work(open(asked), open(answers, "w"))
        except BrokenPipeError:
            pass  # Nobody waits for this answer any more.
        finally:
            Leaving.done()
    elif sys.argv[1:2] == ["run"] and len(sys.argv) == 3:
        obey(json.loads(sys.argv[2]))
    else:
        sys.exit(__doc__)
