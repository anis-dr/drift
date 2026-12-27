"""What only the Python process of a program test can tell the audit or do for it.

    python3 -B watch.py names                              every test of this folder as JSON
    python3 -B watch.py case TEST REPORT NOTES LIMIT END PART PARTS PROGRAM
                                                           one test, with the report of case.py

Both start in the folder with the tests. NOTES gets one line for each reason why
the profiles of the test cannot show all that it depends on:

- it opens a file of src/ or names one to another program, such as a compiler
- it starts Python or Blood, which nobody watches
- it starts a program without the variable that says where the profile goes

PART of PARTS says which inputs of mine() in pool.py are run. NOTES then says how
many there were and how many of them ran. PROGRAM takes the place of the release
binary, unless it is empty. NOTES says "blind" when the test had a file open or a
program running that PROGRAM cannot see, as Watch in pool.py finds it.

After LIMIT seconds the test gets an error, so that its own cleanup ends what it
started. It gets one too when the audit is gone. NOTES then says "limit". After
END seconds the audit ends the test itself, and so does this when it is gone."""
import atexit
import json
import os
import runpy
import signal
import sys
import time
import unittest

# Seconds in which an interrupted test has to clean up.
LEAVE = 15


class Interrupted(Exception):
    pass


def names(suite):
    return [name for one in suite for name in (names(one) if isinstance(one, unittest.TestSuite) else [one.id()])]


def show_names():
    found = sorted(names(unittest.defaultTestLoader.discover(".")))
    broken = [name for name in found if name.startswith("unittest.")]
    if broken:
        sys.exit("Not loaded: " + ", ".join(broken))
    print("\n" + json.dumps(found))


def case(test, report, notes, limit, end, part, parts, program):
    file = os.open(notes, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    source = os.path.realpath("../src")
    seen = set()

    def note(why):
        if why not in seen:
            seen.add(why)
            os.write(file, f"{why}\n".encode())

    def in_source(path):
        path = os.path.realpath(path)
        return path == source or path.startswith(source + "/")

    def look(event, given):
        if event == "open" and isinstance(given[0], (str, bytes)) and in_source(os.fsdecode(given[0])):
            note("opens the source")
        if event == "subprocess.Popen":
            words, env = [given[0], *([given[1]] if isinstance(given[1], (str, bytes)) else given[1])], given[3]
        elif event in ("os.exec", "os.posix_spawn"):
            words, env = [given[0], *given[1]], given[2]
        else:
            return
        words = [os.fsdecode(word) for word in words if not isinstance(word, int)]
        if any(in_source(word[2:] if word.startswith("-I") else word) for word in words if "/" in word):
            note("names the source to a program")
        if any(os.path.basename(word).startswith(("python", "blood")) for word in words[:2]):
            note("starts a program that nobody watches")
        if "LLVM_PROFILE_FILE" in os.environ and "LLVM_PROFILE_FILE" not in {os.fsdecode(key) for key in (os.environ if env is None else env)}:
            note("starts a program without a profile")

    begun, audit = time.monotonic(), os.getppid()
    ending = False

    def check(*_):
        nonlocal ending
        if ending:
            os._exit(1)
        if time.monotonic() - begun > limit or os.getppid() != audit:
            ending = True
            note("limit")
            signal.setitimer(signal.ITIMER_REAL, LEAVE)
            raise Interrupted("the audit ended this test")

    def last():
        # Python forgets the handler after this, so the next signal ends it. A
        # test that is in time gets one at END, and any other keeps the one it has.
        if not ending:
            signal.setitimer(signal.ITIMER_REAL, max(1, begun + end - time.monotonic()))
    # Registered first, this runs last: threads and other callbacks of the test
    # that are still at work before it have the same limit as the test.
    atexit.register(last)
    signal.signal(signal.SIGALRM, check)
    signal.setitimer(signal.ITIMER_REAL, 1, 1)
    if parts > 1 or program:
        # Before the test is loaded, because test_cli.py reads the program once.
        import pool
        pool.program = program or None
        pool.Share.part, pool.Share.parts = part, parts
    if program:
        # The notes are open already, and case.py opens the report.
        pool.Watch.ours |= pool.held() | {os.path.realpath(report)}
        sys.addaudithook(pool.Watch.look)
        pool.Watch.on = True
    sys.addaudithook(look)
    sys.argv = ["case.py", test, report]
    runpy.run_path("case.py", run_name="__main__")
    if program:
        pool.Watch.on = False
        if pool.Watch.found:
            note("blind")
    if parts > 1:
        note(f"inputs {pool.Share.seen} {pool.Share.taken}")


if __name__ == "__main__":
    sys.path[0] = "."
    if sys.argv[1] == "names":
        show_names()
    else:
        case(*sys.argv[2:5], *map(int, sys.argv[5:9]), sys.argv[9])
