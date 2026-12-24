"""A disposable home and a stand-in Mac. DRIFT_SYSTEM_ROOT sends every system
program and shared folder to this directory, so no test can reach the host."""
import fcntl
import hashlib
import os
import pathlib
import pty
import re
import select
import signal
import sqlite3
import stat
import struct
import termios
import time

DAY = 86400


class Machine:
    def __init__(self, base):
        self.home = pathlib.Path(base).resolve()
        self.root = self.home / "machine"
        self.log = self.home / "calls.log"
        for folder in ("usr/bin", "usr/sbin", "sbin", "bin", "Library/Logs/DiagnosticReports", "Library/Caches", "private/var/log"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        (self.home / "defaults").mkdir()
        (self.root / "usr/bin/find").symlink_to("/usr/bin/find")
        # Nothing on this Mac holds a system file open unless a test says so.
        self.tool("usr/sbin/lsof", "exit 1")
        # Stands in for sudo: asks on the terminal, accepts "ok", and forgets
        # on -k. The accounts and programs it is given stay in the fixture.
        self.tool("usr/bin/sudo", f'''
case "$1" in
 -k) rm -f "{self.home}/granted"; exit 0;;
 -v) printf 'Password:'; read reply < /dev/tty; echo; [ "$reply" = ok ] || exit 1; touch "{self.home}/granted"; exit 0;;
 -n) shift;;
esac
[ -f "{self.home}/granted" ] || exit 1
[ "$1" = -v ] && exit 0
[ "$1" = -u ] && shift 2
[ "$1" = -- ] && shift
exec "$@"''')

    def environment(self, **more):
        return {**{k: v for k, v in os.environ.items() if k not in ("DRIFT_ROOT", "TMUX", "NO_COLOR")}, "HOME": str(self.home),
                "DRIFT_STATE_DIR": str(self.home / "state"), "DRIFT_SYSTEM_ROOT": str(self.root), "TERM": "xterm-256color", **more}

    def tool(self, name, body):
        path = self.root / name
        path.unlink(missing_ok=True)
        path.write_text(f'#!/bin/sh\necho "{path.name} $*" >> "{self.log}"\n{body}\n')
        path.chmod(0o755)

    def calls(self, name=""):
        rows = self.log.read_text().splitlines() if self.log.exists() else []
        return [row for row in rows if row.startswith(name)]

    def file(self, relative, size=1000, days=40):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(size))
        self.age(path, days)
        return path

    def everything(self, skip=("state", "calls.log", "granted", ".config")):
        """Every name under this home with what identifies it, for a whole
        before and after comparison."""
        rows = {}
        for folder, folders, files in os.walk(self.home):
            for name in folders + files:
                path = pathlib.Path(folder, name)
                relative = str(path.relative_to(self.home))
                if relative.split("/")[0] in skip:
                    continue
                info = path.lstat()
                body = path.read_bytes() if stat.S_ISREG(info.st_mode) and os.access(path, os.R_OK) else b""
                rows[relative] = (info.st_ino, stat.S_IFMT(info.st_mode), hashlib.sha256(body).hexdigest())
        return rows

    def age(self, path, days):
        at = time.time() - days * DAY
        os.utime(path, (at, at), follow_symlinks=False)

    def database(self, relative, statements):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        connection.executescript(statements)
        connection.close()
        return path

    def maintenance(self):
        """Every program Optimize can call, on a healthy and connected Mac."""
        settings = self.home / "defaults"
        self.tool("usr/bin/qlmanage", "exit 0")
        self.tool("usr/bin/getconf", f'echo "{self.home}/cache-folder/"')
        self.tool("usr/bin/dscacheutil", '[ "$1" = -q ] && echo "ip_address: 192.0.2.1"\nexit 0')
        self.tool("usr/bin/killall", "exit 0")
        self.tool("usr/sbin/scutil", 'echo "Available network connection services in the current set:"')
        self.tool("sbin/route", 'echo "  interface: en0"')
        self.tool("usr/sbin/arp", "exit 0")
        self.tool("usr/bin/mdutil", 'echo "/: Indexing enabled."')
        self.tool("usr/bin/mdfind", "exit 0")
        self.tool("usr/bin/pgrep", "exit 1")
        self.tool("usr/bin/pmset", 'echo "Now drawing from \'AC Power\'"')
        self.tool("usr/sbin/diskutil", 'echo "   SMART Status:              Verified"')
        self.tool("bin/ps", 'echo "  1.0 launchd"')
        self.tool("usr/bin/defaults", f'''file="{settings}/$2.$3"
case "$1" in
 read) cat "$file" 2>/dev/null && exit 0
       echo "The domain/default pair of ($2, $3) does not exist" >&2; exit 1;;
 write) echo 1 > "$file";;
 delete) rm "$file";;
esac''')
        for name in ("plutil", "sqlite3"):
            link = self.root / "usr/bin" / name
            link.unlink(missing_ok=True)
            link.symlink_to(f"/usr/bin/{name}")


class Session:
    """One program on a real terminal, with every byte it wrote kept.

    The whole run has one limit in seconds. A program that hangs while it keeps
    drawing, or never reads its keys, runs into it like one that is silent."""

    STATUS = re.compile(rb"\x1b\]7501;state=([a-z]+(?::kind=[a-z]+)?):app=drift\x1b\\")
    CONTROL = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x1b]*\x1b\\")

    def __init__(self, case, env, *argv, rows=40, cols=100, limit=120):
        self.raw = b""
        self.at = 0
        self.code = None
        self.limit = limit
        self.end = time.monotonic() + limit
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.execve(argv[0], [str(a) for a in argv], env)
        case.addCleanup(self.stop)
        os.set_blocking(self.fd, False)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def stop(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        if self.code is None:
            # With the programs that it started and is still waiting for.
            os.killpg(self.pid, signal.SIGKILL)
            self.code = os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])

    def left(self):
        """Seconds until the limit. Past it the program is ended and reaped."""
        rest = self.end - time.monotonic()
        if rest <= 0:
            self.stop()
            raise AssertionError(f"still running after {self.limit}s\n{self.text[-2000:]}")
        return rest

    def read(self, limit):
        if not select.select([self.fd], [], [], min(limit, self.left()))[0]:
            self.left()
            raise AssertionError(f"no output for {limit}s\n{self.text}")
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            return False
        self.raw += data
        return bool(data)

    def send(self, keys):
        """All of these keys, as fast as the program takes them."""
        while keys:
            if select.select([], [self.fd], [], self.left())[1]:
                keys = keys[os.write(self.fd, keys):]
        return self

    def expect(self, text, keys=b""):
        """Wait for text written after the last match, then send keys."""
        wanted = text.encode()
        while wanted not in self.raw[self.at:]:
            if not self.read(15):
                raise AssertionError(f"ended before {text!r}\n{self.text}")
        self.at += self.raw[self.at:].index(wanted) + len(wanted)
        return self.send(keys)

    def signal(self, number):
        os.kill(self.pid, number)
        return self

    def finish(self):
        while self.read(15):
            pass
        # A program can close its terminal and stay.
        while not (ended := os.waitpid(self.pid, os.WNOHANG))[0]:
            self.left()
            time.sleep(.005)
        self.code = os.waitstatus_to_exitcode(ended[1])
        return self.code

    @property
    def states(self):
        return [state.decode() for state in self.STATUS.findall(self.raw)]

    @property
    def text(self):
        """The text a reader sees, with redrawn lines reduced to their last state."""
        plain = self.CONTROL.sub(b"", self.raw).decode("utf8", "replace").replace("\r\n", "\n")
        return "\n".join(line.rsplit("\r", 1)[-1] for line in plain.split("\n"))
