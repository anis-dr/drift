"""What the tests compile. Each small C library that a test loads into Drift is
compiled once for one process of the test run, because the same source gives the
same library and no test writes to it."""
import atexit
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
_built = {}


def copy_package(folder):
    """The source, for a program with a change in it. What Blood has built already
    comes along, so that it only builds what the change reaches."""
    (folder / "tests").mkdir(parents=True)
    for name in ("src", "tests/native", "tests/affected.blood", "proofs", "package.blood", "package.lock"):
        if (ROOT / name).exists():
            subprocess.run(["/bin/cp", "-Rc", ROOT / name, folder / name], check=True)
    # All in one moment, because another Blood may write to it. Without it, the
    # copy builds everything.
    ctypes.CDLL(None).clonefile(os.fsencode(ROOT / ".blood"), os.fsencode(folder / ".blood"), 0)


def build_package(folder):
    # Direct test runs bypass mise. Keep the compiler and macOS SDK together.
    env = os.environ.copy()
    env.setdefault("BLOOD_CC", "/usr/bin/clang")
    subprocess.run(["blood", "build", "--release"], cwd=folder, env=env, check=True, timeout=300)
    return folder / "drift"


def library(source, *options):
    key = (source, options)
    if key not in _built:
        folder = tempfile.mkdtemp(prefix="drift-library-")
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        env = dict(os.environ)
        if not env.get("SDKROOT") and os.path.exists("/Library/Developer/CommandLineTools/usr/bin/clang"):
            env.setdefault("DEVELOPER_DIR", "/Library/Developer/CommandLineTools")
        path = Path(folder).resolve() / "library.dylib"
        subprocess.run(["/usr/bin/clang", "-dynamiclib", *options, "-x", "c", "-", "-o", path], input=source, env=env, text=True, check=True, timeout=30)
        _built[key] = path
    return _built[key]
