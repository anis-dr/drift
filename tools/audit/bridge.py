"""What only Python can tell the audit in this folder: the mutants of the gate
and the program tests are Python.

    bridge.py export OUT            the mutants and the names of all program tests
    bridge.py case NAME LIMIT OUT   one program test, with the report of the gate"""

import json
from pathlib import Path
import runpy
import signal
import sys
import unittest


GATE = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/verify-mutations"))
sys.path.insert(0, ".")


class TimeLimit(Exception):
    pass


def stop(*_):
    raise TimeLimit


def names(suite):
    return [name for one in suite for name in (names(one) if isinstance(one, unittest.TestSuite) else [one.id()])]


if sys.argv[1] == "export":
    mutants = [dict(name=mutant.name, file=mutant.file, old=mutant.old, new=mutant.new, by=mutant.test) for mutant in GATE["MUTANTS"]]
    Path(sys.argv[2]).write_text(json.dumps(dict(mutants=mutants, cases=sorted(names(unittest.defaultTestLoader.discover("."))))))
else:
    # Inside the test, so that its own cleanup still ends what it started.
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(int(sys.argv[3]))
    sys.argv = ["-c", sys.argv[2], sys.argv[4]]
    exec(GATE["CASE"])
