"""Stop the release binary at one exact step of its work on the disk.

tests/edges.c is loaded into Drift and names each step: lock, record, write,
sync, replace, claim, remove, return, unlink, release, list and spawn. A rule says what happens at
one of them. list reads names in a folder, and a pause there holds a scan. inspect is a question about one process. The steps that were reached are read back in their order, so a
test never has to guess how far a run came."""
import os
from pathlib import Path
import select
import subprocess
import tempfile

from case import Waited

SOURCE = Path(__file__).with_name("edges.c")
# Seconds until a run that never reaches its step fails the test. The library
# gives up on a test that is gone after 30.
PATIENCE = 20
_built = None


def library():
    """Compile once for each test run."""
    global _built
    if _built is None:
        _built = tempfile.TemporaryDirectory(prefix="drift-edges-")
        env = dict(os.environ)
        if not env.get("SDKROOT") and os.path.exists("/Library/Developer/CommandLineTools/usr/bin/clang"):
            env.setdefault("DEVELOPER_DIR", "/Library/Developer/CommandLineTools")
        subprocess.run(["/usr/bin/clang", "-Wall", "-Wextra", "-Werror", "-dynamiclib", SOURCE, "-o", f"{_built.name}/edges.dylib"],
                       env=env, check=True, timeout=60)
    return f"{_built.name}/edges.dylib"


def hurried(env):
    """Clean waits two seconds before a Return may answer its question. In a
    test about something else those two seconds pass ten times faster. The
    program is the same, and tests/test_choice.py checks the real wait."""
    return dict(env, DYLD_INSERT_LIBRARIES=library(), EDGE_CLOCK="10")


def rule(step, path, which, action, value=0):
    """Which counts from 1 among the calls that this rule names, 0 is all."""
    return f"{step}\t{path}\t{which}\t{action}\t{value}"


class Edges:
    """The steps of one process. Pass env to it and nothing else."""

    def __init__(self, case, env, *rules):
        temporary = tempfile.TemporaryDirectory(prefix="drift-edge-")
        case.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.pipes = {}
        for text in rules:
            _, _, _, action, value = text.split("\t")
            if action.startswith("pause"):
                self.pipes[int(value)] = [self.pipe(case, f"{value}.{end}") for end in ("here", "go")]
        self.env = dict(env, DYLD_INSERT_LIBRARIES=library(), EDGE_DIR=str(self.folder), EDGE_RULES="\n".join(rules))

    def pipe(self, case, name):
        os.mkfifo(self.folder / name)
        # Open both ends here, so neither side ever waits for an open.
        fd = os.open(self.folder / name, os.O_RDWR | os.O_NONBLOCK)
        case.addCleanup(os.close, fd)
        return fd

    def arrived(self, number=1):
        """Wait until the process stands at its pause and nothing else moves."""
        here = self.pipes[number][0]
        if not select.select([here], [], [], PATIENCE)[0]:
            raise Waited(f"pause {number} was never reached\n{self.text()}")
        os.read(here, 1)

    def go(self, number=1):
        os.write(self.pipes[number][1], b"g")

    def text(self):
        log = self.folder / "log"
        return log.read_text(errors="replace") if log.exists() else ""

    def rows(self):
        return [line.split("\t", 2) for line in self.text().splitlines()]

    def steps(self, *names):
        """Each step on the disk, or each of these names, as (name, path) in
        the order of the calls."""
        return [(name, path) for name, _, path in self.rows() if (name in names if names else name not in ("applied", "spawn", "list"))]

    def times(self, name, end=""):
        """When this step was reached, on one clock for every process."""
        return [int(at) for step, at, path in self.rows() if step == name and path.endswith(end)]

    def applied(self):
        return [action for name, _, action in self.rows() if name == "applied"]
