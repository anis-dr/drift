"""Measure end-to-end wall time against a disposable sparse tree on macOS."""

import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
from time import perf_counter

from test_cli import BINARY, MIB


def populate(root):
    def sized(path, length):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as sample:
            sample.truncate(length)

    for i in range(100):
        deps = root / "web" / f"branch-{i}" / "node_modules"
        for n in range(100):
            sized(deps / f"file-{n}", 4096)
    for i in range(1000):
        venv = root / "jobs" / f"run-{i}" / ".venv"
        sized(venv / "pyvenv.cfg", 0)
        sized(venv / "site-packages" / "sample-1.dist-info" / "METADATA", MIB)
    for i in range(20):
        sized(root / "Downloads" / f"image-{i}.dmg", 256 * MIB)
    return 10000 * 4096 + (1000 + 20 * 256) * MIB


def main():
    with tempfile.TemporaryDirectory() as home:
        root = Path(home) / "work"
        expected = populate(root)
        env = dict(os.environ, DRIFT_ROOT=str(root), DRIFT_STATE_DIR=f"{home}/state", HOME=home)

        def run(*args):
            start = perf_counter()
            output = subprocess.check_output([BINARY, *args], env=env, timeout=120)
            elapsed = perf_counter() - start
            if "--json" in args:
                result = json.loads(output)
                assert result["logical_bytes"] == expected
                if args[0] == "usage":
                    assert len(result["entries"]) == 3 and result["complete"]
                else:
                    assert len(result["findings"]) == 1120
                assert not result["skipped"]
            return elapsed

        print(f"12,020 files, {expected:,} logical bytes, 1,120 findings")
        run("snapshot")
        run("usage", "--json")
        for _ in range(12):
            run("discover", "--json")
        for args in [("snapshot",), ("usage", "--json"), ("discover", "--json"), ("storage", "--since", "11", "--json")]:
            times = [run(*args) for _ in range(5)]
            print(f"{' '.join(args)} median {median(times):.3f}s, range {min(times):.3f}–{max(times):.3f}s")


if __name__ == "__main__":
    main()
