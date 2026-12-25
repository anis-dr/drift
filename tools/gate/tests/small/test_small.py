"""Small cases for the tests of tools/gate/src/schedule.blood, beside a copy of
tests/pool.py. They say in the file log what they did."""
import contextlib
import os
from pathlib import Path
import select
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from libraries import library
from pool import Share, mine

ROOT = Path(__file__).parents[1]


def note(text):
    with (ROOT / "log").open("a") as log:
        log.write(text + "\n")


def keep_a_library():
    # A real folder for the whole process, without a compiler.
    with mock.patch("subprocess.run"):
        folder = library("").parent
    assert folder.is_dir() and folder.parent == Path(tempfile.gettempdir()).resolve()
    note(f"library {folder.name}")


def prepare():
    if (ROOT / "unprepared").exists():
        sys.exit(5)
    keep_a_library()


class Small(unittest.TestCase):
    def test_a(self):
        note("a")
        print("printed by a")

    def test_b(self):
        note("b")

    def test_program(self):
        # What every real case starts, and whether it takes it for the simulated one.
        sys.path.append(str(ROOT / "real"))
        import test_cli
        note(f"program {test_cli.BINARY.name} {test_cli.SIMULATED}")

    def test_shared(self):
        for number in mine(range(7)):
            note(f"shared {number}")
        for letter in mine("xyz"):
            note(f"shared {letter}")

    def test_uneven(self):
        for number in mine(range(3 + Share.part)):
            pass

    def test_library(self):
        keep_a_library()

    def test_one_part_fails(self):
        for number in mine(range(4)):
            with self.subTest(number):
                self.assertNotEqual(number, 2, "two is wrong")

    def test_copies(self):
        # A child closes its copies of all open files while it still waits for
        # them, as when Drift looks at a program that has only just started.
        child = os.fork()
        if not child:
            ends = [int(number) for number in os.listdir("/dev/fd") if int(number) > 2]

            def wait(end):
                with contextlib.suppress(OSError, ValueError):
                    select.select([end], [], [])
            for end in ends:
                threading.Thread(target=wait, args=(end,), daemon=True).start()
            time.sleep(.1)
            for end in ends:
                with contextlib.suppress(OSError):
                    os.close(end)
            os._exit(0)
        os.waitpid(child, 0)

    def test_copies_then_another(self):
        pass

    def test_fails(self):
        self.fail("on purpose")

    def test_skips(self):
        self.skipTest("on purpose")

    @unittest.expectedFailure
    def test_expected(self):
        self.fail("on purpose")

    def test_ends_the_process(self):
        # Not before the case beside it is in the middle.
        end = time.monotonic() + 20
        while (ROOT / "together").exists() and "waits" not in (ROOT / "log").read_text() and time.monotonic() < end:
            time.sleep(.01)
        os._exit(3)

    def test_alone(self):
        note("alone begins")
        time.sleep(.1)
        note("alone ends")

    def test_waits(self):
        self.addCleanup(note, "cleaned up")
        keep_a_library()
        for number in range(3):
            with self.subTest(number):
                note(f"waits {os.getpid()}")
                time.sleep(60)
