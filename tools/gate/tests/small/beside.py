"""Stands in for the scanner matrix, which starts programs too."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def note(text):
    with (Path(__file__).parents[1] / "log").open("a") as log:
        log.write(text + "\n")


if sys.argv[1] == "child":
    note(f"child {os.getpid()}")
    time.sleep(60)
if sys.argv[1] == "ends":
    time.sleep(.5)
    note("beside ends")
    print("printed beside")
if sys.argv[1] == "fails":
    sys.exit(4)
if sys.argv[1] == "leaves":
    subprocess.Popen([sys.executable, __file__, "child"], stdout=subprocess.DEVNULL)
    time.sleep(.5)
if sys.argv[1] == "waits":
    Path(tempfile.mkdtemp(), "locked").mkdir(0)
    note(f"beside {os.getpid()}")
    subprocess.check_output([sys.executable, __file__, "child"])
