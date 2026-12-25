"""Run one case of the built program and report it as data:

    python3 -B case.py MODULE.CLASS.TEST REPORT

It says how many tests ran and why each failed one did: the last line that the
test itself was at with what it said, whether that was an assertion, and whether
the test had only waited until then."""

import json
import sys
import traceback
import unittest


class Waited(AssertionError):
    """What a test waited for did not come. Drift can be wrong, slow or hanging
    then, so this says nothing about what it did, and no gate counts it as
    noticing a mistake."""
    # Read by name, because this file runs as __main__ beside the imported one.
    waited = True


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
