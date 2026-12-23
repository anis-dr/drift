"""Bounded real filesystem and daemon stress. All inputs are disposable."""

import argparse
import fcntl
import json
import pty
import select
import struct
import termios
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from test_cli import BINARY
from test_daemon import Monitor


def measure(env, *args):
    start = time.monotonic()
    result = subprocess.run(["/usr/bin/time", "-l", BINARY, *args], env=env, check=True,
                            text=True, capture_output=True, timeout=300)
    rss = int(re.search(r"(\d+)\s+maximum resident set size", result.stderr)[1])
    print(*args, f"{time.monotonic() - start:.3f}s max RSS {rss / 2**20:.1f} MiB", flush=True)
    return json.loads(result.stdout) if "--json" in args else None


def interactive(env):
    master, slave = pty.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 150, 0, 0))
        start = time.monotonic()
        proc = subprocess.Popen([BINARY, "usage"], stdin=slave, stdout=slave, stderr=slave,
                                env=dict(env, TERM="xterm-256color"))
        try:
            output = b""
            while b"q quit" not in output:
                if not select.select([master], [], [], max(0, start + 120 - time.monotonic()))[0]:
                    raise TimeoutError(output[-400:])
                output += os.read(master, 65536)
            ready = time.monotonic()
            os.write(master, b"q")
            while True:
                pid, status, resources = os.wait4(proc.pid, os.WNOHANG)
                if pid:
                    proc.returncode = os.waitstatus_to_exitcode(status)
                    break
                if time.monotonic() > ready + 10:
                    raise TimeoutError("quit")
                if select.select([master], [], [], 0.005)[0]:
                    os.read(master, 65536)
            assert proc.returncode == 0
            print(f"usage PTY first view {ready - start:.3f}s, quit {time.monotonic() - ready:.3f}s, "
                  f"max RSS {resources.ru_maxrss / 2**20:.1f} MiB", flush=True)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    finally:
        os.close(master)
        os.close(slave)


def scale(count):
    with tempfile.TemporaryDirectory(dir="/private/tmp") as home:
        base = Path(home)
        if shutil.disk_usage(base).free < 15 * 2**30:
            raise RuntimeError("Less than 15 GiB available")
        root = base / "work"
        env = dict(os.environ, HOME=home, DRIFT_ROOT=str(root), DRIFT_STATE_DIR=str(base / "state"))
        for i in range(0, count, 1000):
            folder = root / f"project-{i // 10000}" / f"branch-{i}" / ("node_modules" if i % 2000 else ".venv")
            folder.mkdir(parents=True)
            if i % 100000 == 0:
                print(i, "files created", flush=True)
                if shutil.disk_usage(base).free < 12 * 2**30:
                    raise RuntimeError("Stopping at disk reserve")
            for j in range(min(1000, count - i)):
                with open(folder / str(j), "xb") as sample:
                    sample.truncate(4096)
        print(count, "sparse files", flush=True)
        measure(env, "snapshot")
        for verb in ("usage", "discover"):
            report = measure(env, verb, "--json")
            assert report["logical_bytes"] == count * 4096 and not report["skipped"]
        source = root / "source"
        source.write_bytes(os.urandom(65536))
        copies = min(4096, count)
        for i in range(0, copies, 64):
            target = root / f"clones-{i}"
            target.mkdir()
            for j in range(min(64, copies - i)):
                subprocess.run(["/bin/cp", "-c", source, target / str(j)], check=True)
        print(copies, "additional clones", flush=True)
        report = measure(env, "usage", "--json")
        assert report["logical_bytes"] == count * 4096 + (copies + 1) * 65536
        assert report["allocated_bytes"] == source.stat().st_blocks * 512
        if count <= 100000:
            interactive(env)


def churn(seconds):
    case = Monitor()
    case.setUp()
    try:
        case.cli("daemon", "start", "--root", case.root)
        health = case.ready()

        def sample():
            return subprocess.check_output(["ps", "-o", "time=,rss=", "-p", str(health["pid"])],
                                           text=True).strip()

        print("idle CPU time and RSS KiB before", sample(), flush=True)
        time.sleep(6)
        print("after 6s idle", sample(), flush=True)
        start = time.monotonic()
        writes = 0
        while time.monotonic() - start < seconds:
            for i in range(50):
                folder = case.root / str(i)
                folder.mkdir(exist_ok=True)
                with (folder / "changing").open("wb") as handle:
                    handle.truncate(writes + 1)
                writes += 1
            time.sleep(0.05)
        expected = sum(range(writes - 49, writes + 1))
        last = case.ready(lambda h: h["logical_bytes"] == expected)
        print(f"{writes} writes in {seconds}s, {last['batches']} batches, {last['rescans']} rescans, "
              f"final CPU time and RSS KiB {sample()}", flush=True)
        case.stop()
        rows = json.loads(case.cli("history", "--daemon", "--json"))
        assert sum(row["logical_delta_bytes"] or 0 for row in rows) == expected
    finally:
        case.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--files", type=int, default=50000)
    parser.add_argument("--churn-seconds", type=int, default=15)
    options = parser.parse_args()
    if not 0 <= options.files <= 1000000 or not 0 <= options.churn_seconds <= 120:
        parser.error("Use 0–1000000 files and 0–120 seconds")
    if options.files:
        scale(options.files)
    if options.churn_seconds:
        churn(options.churn_seconds)
