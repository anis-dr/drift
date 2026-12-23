"""Measure end-to-end wall time against a disposable sparse tree on macOS."""

import json
from pathlib import Path
from statistics import median
import subprocess
import tempfile
from time import perf_counter

from benchmark_usage import environment, validate_drift_totals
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
        root = Path(home).resolve() / "work"
        expected = populate(root)
        env = environment(root.parent, root)

        def run(command):
            start = perf_counter()
            output = subprocess.check_output([BINARY, command, "--json"], cwd=home, env=env, timeout=120)
            elapsed = perf_counter() - start
            result = json.loads(output)
            validate_drift_totals(result, root, command, expected)
            rows, count = (result["entries"], 3) if command == "usage" else (result["findings"], 1120)
            if len(rows) != count or not all(row["complete"] for row in rows):
                raise ValueError(f"incorrect or incomplete {command} listing")
            return elapsed

        print(f"12,020 files, {expected:,} logical bytes, 1,120 findings")
        for command in ("scan", "usage"):
            run(command)
            times = [run(command) for _ in range(5)]
            print(f"{command} --json median {median(times):.3f}s, range {min(times):.3f}–{max(times):.3f}s")


if __name__ == "__main__":
    main()
