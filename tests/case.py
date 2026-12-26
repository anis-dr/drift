"""Run one case of the built program and report it as data:

    python3 -B case.py MODULE.CLASS.TEST REPORT

It says how many tests ran and why each failed one did: the last line that the
test itself was at with what it said, whether that was an assertion, and whether
the test had only waited until then.

A test that waits for something of its own does it with heard, until or exits.
They raise Waited when it does not come. What did come is then compared."""

import json
import os
import select
import subprocess
import sys
import time
import traceback
import unittest


class Waited(AssertionError):
    """What a test waited for did not come. Drift can be wrong, slow or hanging
    then, so this says nothing about what it did, and no gate counts it as
    noticing a mistake."""
    # Read by name, because this file runs as __main__ beside the imported one.
    waited = True


def heard(fd, seconds, before=b""):
    """The next output on this terminal. before is what came until now."""
    if not select.select([fd], [], [], max(0, seconds))[0]:
        raise Waited(f"no output for {max(0, seconds):.1f}s\n{before[-1000:]!r}")
    return os.read(fd, 65536)


def until(done, seconds, what, every=.001):
    """Look again and again until there is an answer, and return it."""
    end = time.monotonic() + seconds
    while not (found := done()):
        if time.monotonic() > end:
            raise Waited(f"not within {seconds}s: {what}")
        time.sleep(every)
    return found


def exits(process, seconds):
    """The status of a process once it has ended."""
    try:
        return process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        raise Waited(f"still running after {seconds}s") from None


class Report(unittest.TextTestResult):
    lines = []

    def note(self, error):
        at = [frame.line for frame in traceback.extract_tb(error[2]) if frame.name.startswith("test_")]
        self.lines.append(dict(evidence=(at[-1] if at else "") + "\n" + str(error[1]), asserted=issubclass(error[0], AssertionError),
                               waited=getattr(error[1], "waited", False)))

    def addFailure(self, test, error):
        super().addFailure(test, error)
        self.note(error)

    def addSubTest(self, test, part, error):
        super().addSubTest(test, part, error)
        if error:
            self.note(error)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])
    with open(sys.argv[2], "w") as out:
        result = unittest.TextTestRunner(stream=sys.stderr, resultclass=Report).run(suite)
        json.dump(dict(ran=result.testsRun, errors=len(result.errors), skipped=len(result.skipped),
                       expected=len(result.expectedFailures) + len(result.unexpectedSuccesses), failed=result.lines), out)
