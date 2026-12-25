"""Inspect complete terminal screens after Blood's incremental frame updates."""

import os
from pathlib import Path
import re
import select
import shlex
import subprocess
import tempfile
import time


# The first one of a server.
PANE = "%0"
# What tmux says to one command. Its last line repeats the numbers of the first,
# so no text on a screen can end it. Other messages only come in between.
ANSWER = re.compile(rb"^%begin (.*)\n((?:.*\n)*?)%(end|error) \1\n", re.M)


class Ended(Exception):
    """The program has ended, and its screen went with it."""


class Terminal:
    """One program in a tmux server of its own, so no case sees the options,
    environment or screen of another. One client stays for all of its commands.
    Starting a new one for each took most of the time."""

    def __init__(self, case, env, *argv, cols=108, rows=28):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        case.addCleanup(tmp.cleanup)
        self.tmux = ["tmux", "-S", str(Path(tmp.name) / "socket"), "-f", "/dev/null"]
        self.last = ""
        self.unread = b""
        # The client has a session of its own. In that of the program, tmux
        # would answer for it when the program asks for the background color.
        self.client = subprocess.Popen([*self.tmux, "-C", "new-session", "-d", "-x", str(cols), "-y", str(rows), "--", "/usr/bin/env", *argv,
                                        ";", "new-session", "-f", "no-output", "--", "/bin/cat"],
                                       env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        case.addCleanup(self.stop)
        for _ in range(2):
            self.answer()

    def stop(self):
        try:
            # A process of its own, because the client may be gone.
            subprocess.run([*self.tmux, "kill-server"], capture_output=True, timeout=5)
            self.client.communicate(timeout=5)
        finally:
            self.client.kill()

    def answer(self):
        end = time.monotonic() + 5
        while not (answer := ANSWER.search(self.unread)):
            ready = select.select([self.client.stdout], [], [], max(0, end - time.monotonic()))[0]
            if not ready or not (data := os.read(self.client.stdout.fileno(), 65536)):
                raise AssertionError("tmux does not answer")
            self.unread += data
        self.unread = self.unread[answer.end():]
        text = answer[2].decode()
        if answer[3] == b"error":
            raise (Ended if text == f"can't find pane: {PANE}\n" else AssertionError)(f"tmux: {text}")
        return text

    def command(self, name, *words):
        """Run one tmux command on the pane of the program."""
        self.client.stdin.write(shlex.join((name, "-t", PANE, *words)).encode() + b"\n")
        return self.answer()

    def capture(self, *more):
        return self.command("capture-pane", "-p", *more)

    def resize(self, cols, rows, until="q quit"):
        self.command("resize-window", "-x", str(cols), "-y", str(rows))
        return self(until=until)

    def __call__(self, keys=b"", until="q quit"):
        # tmux may expose a new heading while the rest of the pane still
        # belongs to the previous view. Require all markers in one capture and
        # the same screen in the next one, or a frame may be only half drawn.
        markers = (until,) if isinstance(until, str) else until
        if keys:
            self.command("send-keys", "-H", *(f"{k:02x}" for k in keys))
        before, deadline = None, time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                screen = self.capture()
            except Ended:
                if keys == b"q":
                    return ""
                raise
            if ((keys != b"q" or until != "q quit") and before == screen != self.last
                    and all(marker in screen for marker in markers)):
                self.last = screen
                return self.last
            before = screen
            time.sleep(0.02)
        raise AssertionError(f"Terminal did not reach {until!r} after {keys!r}\n{screen}")
