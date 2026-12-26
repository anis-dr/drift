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
import socket
import sqlite3
import stat
import struct
import sys
import tempfile
import termios
import time

from case import Waited
from pool import Watch
from test_cli import SIMULATED

DAY = 86400
# The question of Clean says so once a Return counts.
READY, WAIT = "Enter choose", "Enter in a moment"
DOCKER = (("Images", "12", "18.4GB", "10.2GB (55%)"), ("Containers", "3", "120MB", "0B (0%)"), ("Local Volumes", "5", "2.1GB", "512.3MB (24%)"), ("Build Cache", "40", "3GB", "3GB"))
CHOICES = ("Clean now", "Include system files", "Clean system files", "Customize cleanup", "Cancel")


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

    def docker(self, case, body=None, running=True, disk=3000000):
        """Docker Desktop with a stand-in for its client, which answers with
        the usual four rows unless a test gives it something else to do."""
        rows = "".join("\\t".join(row) + "\\n" for row in DOCKER).replace("%", "%%")
        name = "Applications/Docker.app/Contents/Resources/bin/docker"
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        self.tool(name, body if body is not None else f"printf '{rows}'")
        if disk:
            self.file("Library/Containers/com.docker.docker/Data/vms/0/data/Docker.raw", disk, 1)
        path = self.home / ".docker/run/docker.sock"
        if running and not path.exists():
            path.parent.mkdir(parents=True)
            engine = socket.socket(socket.AF_UNIX)
            case.addCleanup(engine.close)
            # The path of a socket may be too long to bind by its full name.
            here = os.open(".", os.O_RDONLY)
            try:
                os.chdir(path.parent)
                engine.bind(path.name)
            finally:
                os.fchdir(here)
                os.close(here)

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


class Clock:
    """The time between keys for one start of the program with this env. In the
    one of tests/native/simulated.blood it only passes in wait()."""

    def __init__(self, case, env):
        self.at = 3600000
        if SIMULATED:
            self.file = tempfile.NamedTemporaryFile(prefix="drift-clock-", buffering=0)
            case.addCleanup(self.file.close)
            Watch.ours.add(os.path.realpath(self.file.name))
            env["TEST_CLOCK"] = self.file.name
            self.wait(0)

    def wait(self, seconds):
        if not SIMULATED:
            return time.sleep(seconds)
        self.at += int(seconds * 1000)
        os.pwrite(self.file.fileno(), b"%015d" % self.at, 0)


class Session:
    """One program on a real terminal, with every byte it wrote kept.

    The whole run has one limit in seconds. A program that hangs while it keeps
    drawing, or never reads its keys, runs into it like one that is silent."""

    STATUS = re.compile(rb"\x1b\]7501;state=([a-z]+(?::kind=[a-z]+)?):app=drift\x1b\\")
    CONTROL = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x1b]*\x1b\\")

    def __init__(self, case, env, *argv, rows=40, cols=100, limit=120, unread=False):
        """In a usual terminal a ^C throws away what the program wrote and nobody
        has read yet. unread keeps that, for a test that sends one at any time.
        Drift finds the terminal like this and leaves it so."""
        self.raw = b""
        self.at = 0
        self.answered = 0
        self.code = None
        self.limit = limit
        self.end = time.monotonic() + limit
        env = dict(env)
        self.clock = Clock(case, env)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            if unread:
                mode = termios.tcgetattr(0)
                mode[3] |= termios.NOFLSH
                termios.tcsetattr(0, termios.TCSANOW, mode)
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
            raise Waited(f"still running after {self.limit}s\n{self.text[-2000:]}")
        return rest

    def read(self, limit):
        if not select.select([self.fd], [], [], min(limit, self.left()))[0]:
            self.left()
            raise Waited(f"no output for {limit}s\n{self.text}")
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            return False
        self.raw += data
        return bool(data)

    def send(self, keys):
        """All of these keys, as fast as the program takes them."""
        sys.audit("drift.session")
        while keys:
            if select.select([], [self.fd], [], self.left())[1]:
                keys = keys[os.write(self.fd, keys):]
        return self

    @property
    def waiting(self):
        """How many bytes of the keys the program has not read yet."""
        return struct.unpack("i", fcntl.ioctl(self.fd, termios.FIONREAD, bytes(4)))[0]

    def taken(self):
        """Wait until the program has read every key, and then a little more
        than the time in which a further key would belong to them."""
        while self.waiting:
            self.left()
            # A terminal that is full would hold it up.
            if select.select([self.fd], [], [], .005)[0] and not self.read(1):
                return self
        end = time.monotonic() + .05
        while (rest := end - time.monotonic()) > 0:
            # What it drew in answer to them is part of this session too.
            if select.select([self.fd], [], [], rest)[0] and not self.read(1):
                break
        if SIMULATED:
            self.clock.wait(.05)
        return self

    def expect(self, text, keys=b""):
        """Wait for text written after the last match, then send keys."""
        wanted = text.encode()
        while wanted not in self.raw[self.at:]:
            if not self.read(15):
                raise Waited(f"ended before {text!r}\n{self.text}")
        self.at += self.raw[self.at:].index(wanted) + len(wanted)
        return self.send(keys)

    def first(self, *texts):
        """Wait for the next one of these texts and say which it is. A test also
        names what a mistake would show. Then it sees the mistake, and does not
        only wait for what never comes."""
        wanted = re.compile("|".join(map(re.escape, texts)).encode())
        while not (found := wanted.search(self.raw, self.at)):
            if not self.read(15):
                raise Waited(f"ended before any of {texts!r}\n{self.text}")
        self.at = found.end()
        return found[0].decode()

    def ask(self):
        """Wait until the question of Clean takes a Return. It says so again
        after every list and every new review."""
        while True:
            waits, ready = self.raw.rfind(WAIT.encode()), self.raw.rfind(READY.encode())
            if ready > max(self.answered, waits):
                # The first drawing of a question can say it a moment too early.
                if waits > self.answered or not select.select([self.fd], [], [], .3)[0]:
                    return self
            elif SIMULATED and waits > max(self.answered, ready) and not select.select([self.fd], [], [], .1)[0]:
                self.left()
                # Not before every key was read and judged at the old time.
                self.clock.wait(0 if self.waiting else 2)
                continue
            if not self.read(15):
                raise Waited(f"ended before the question\n{self.text}")

    @property
    def choice(self):
        return re.findall(rf"(?m)^\u27a4 ({'|'.join(CHOICES)})\b", self.text)[-1]

    def choose(self, label="Clean now"):
        """Go to one choice of Clean with the arrows and press Return."""
        self.ask()
        while (now := self.choice) != label:
            down = CHOICES.index(now) < CHOICES.index(label)
            at = len(self.raw)
            self.send(b"\x1b[B" if down else b"\x1b[A")
            while READY.encode() not in self.raw[at:]:
                self.read(5)
            if (self.choice, down) == (now, down) or (CHOICES.index(self.choice) > CHOICES.index(label)) == down and self.choice != label:
                raise AssertionError(f"{label} is not offered\n{self.text}")
        # A Return right behind another key is taken for pasted text.
        self.taken()
        self.answered = self.at = len(self.raw)
        return self.send(b"\r")

    def signal(self, number):
        os.kill(self.pid, number)
        return self

    def finish(self):
        sys.audit("drift.session")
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
        # A terminal whose buffer is full can begin the end of a line twice.
        plain = re.sub(r"\r+\n", "\n", self.CONTROL.sub(b"", self.raw).decode("utf8", "replace"))
        return "\n".join(line.rsplit("\r", 1)[-1] for line in plain.split("\n"))
