"""A disposable home and a stand-in Mac. DRIFT_SYSTEM_ROOT sends every system
program and shared folder to this directory, so no test can reach the host."""
import os
import pathlib
import sqlite3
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
 read) cat "$file" 2>/dev/null || exit 1;;
 write) echo 1 > "$file";;
 delete) rm "$file";;
esac''')
        for name in ("plutil", "sqlite3"):
            (self.root / "usr/bin" / name).symlink_to(f"/usr/bin/{name}")
