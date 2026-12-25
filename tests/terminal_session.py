"""Inspect complete terminal screens after Blood's incremental frame updates."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from case import Waited


class Terminal:
    def __init__(self, case, env, *argv, cols=108, rows=28):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        case.addCleanup(tmp.cleanup)
        self.tmux = ["tmux", "-S", str(Path(tmp.name) / "socket"), "-f", "/dev/null"]
        self.last = ""
        # env is a program of Apple, which does not pass a library on.
        library = env.get("DYLD_INSERT_LIBRARIES")
        if library and not str(argv[0]).startswith(("/bin/", "DYLD_")):
            argv = (f"DYLD_INSERT_LIBRARIES={library}", *argv)
        subprocess.run([*self.tmux, "new-session", "-d", "-x", str(cols), "-y", str(rows),
                        "--", "/usr/bin/env", *argv], check=True, env=env, timeout=5)
        case.addCleanup(subprocess.run, [*self.tmux, "kill-server"], capture_output=True, timeout=5)

    def resize(self, cols, rows, until="q quit"):
        subprocess.run([*self.tmux, "resize-window", "-x", str(cols), "-y", str(rows)], check=True)
        return self(until=until)

    def __call__(self, keys=b"", until="q quit"):
        # tmux may expose a new heading while the rest of the pane still
        # belongs to the previous view. Require all markers in one capture and
        # the same screen in the next one, or it may be half drawn. Only the
        # count of a running scan may differ, because it never rests.
        markers = (until,) if isinstance(until, str) else until
        sys.audit("drift.session")
        if keys:
            subprocess.run([*self.tmux, "send-keys", "-H", *(f"{k:02x}" for k in keys)], check=True)
        before, deadline = None, time.monotonic() + 30
        while time.monotonic() < deadline:
            capture = subprocess.run([*self.tmux, "capture-pane", "-p"], text=True, capture_output=True, timeout=3)
            if capture.returncode:
                if keys == b"q":
                    return ""
                raise AssertionError(capture.stderr)
            if ((keys != b"q" or until != "q quit") and capture.stdout != self.last
                    and all(marker in capture.stdout for marker in markers)):
                screen = re.sub(r" *(Scanning · )?\d+ entries", r"\1", capture.stdout)
                if screen == before:
                    self.last = capture.stdout
                    return self.last
                before = screen
            time.sleep(0.02)
        raise Waited(f"Terminal did not reach {until!r} after {keys!r}\n{capture.stdout}")
