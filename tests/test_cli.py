"""Black-box tests for the built macOS executable. Only temporary fixtures are scanned."""

import fcntl
import json
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import tempfile
import termios
import time
import unittest


BINARY = Path(__file__).resolve().parents[1] / "drift"
MIB = 1024 * 1024


class DriftCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "worktrees"
        self.root.mkdir()
        self.state = self.base / "state"

    def cli(self, *args, status=0, state=None):
        result = subprocess.run(
            [BINARY, *args],
            env={**os.environ, "DRIFT_ROOT": str(self.root),
                 "DRIFT_STATE_DIR": str(state or self.state)},
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, status, result)
        return result.stdout if not status else result.stderr

    def diff(self):
        return json.loads(self.cli("diff", "--json"))

    def file(self, name, size):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as out:
            out.truncate(size)
        return path

    def test_first_scan_growth_and_no_change(self):
        self.assertIn("No baseline", self.cli(status=1))
        self.cli("scan")
        self.assertIn("again", self.cli("diff", status=1))
        self.file("project-a/feature-auth/node_modules/pkg/index", 10 * MIB)
        self.file("project-b/feature-api/tools/.venv/bin/python", 4 * MIB)
        self.cli("scan")
        result = self.diff()
        self.assertEqual(result["logical_delta_bytes"], 14 * MIB)
        first, second = result["changes"]
        self.assertEqual(first["path"], "project-a/feature-auth")
        self.assertEqual(first["delta"]["node_modules"], 10 * MIB)
        self.assertEqual(second["delta"]["venv"], 4 * MIB)
        self.assertEqual(self.cli(), self.cli("diff"))
        self.assertNotIn("\x1b", self.cli())
        self.cli("scan")
        self.assertEqual(self.diff()["changes"], [])
        self.assertEqual(self.diff()["logical_delta_bytes"], 0)

    def test_shared_links_loops_nested_dependencies_and_loose_files(self):
        self.cli("scan")
        source = self.file("a/tree/node_modules/pkg/.venv/file", 200)
        self.file("b/tree/file", 30)
        self.file("loose", 7)
        os.link(source, self.root / "b/tree/shared")
        (self.root / "b/tree/loop").symlink_to(self.root)
        (self.root / "outside").symlink_to(self.state)
        self.cli("scan")
        self.assertEqual(self.diff()["logical_delta_bytes"], 237)
        self.assertEqual(self.diff()["changes"][0]["delta"]["node_modules"], 200)
        self.cli("scan")
        self.assertEqual(self.diff()["changes"], [])
        self.assertEqual(source.stat().st_nlink, 2)

    def test_clone_counts_logical_length(self):
        source = self.file("proj/tree/src", 8192)
        self.cli("scan")
        subprocess.run(["cp", "-c", source, source.with_name("copy")], check=True)
        self.cli("scan")
        self.assertEqual(self.diff()["logical_delta_bytes"], 8192)
        self.assertIn("Recoverable space unknown", self.cli())

    @unittest.skipIf(os.getuid() == 0, "root can read mode 000")
    def test_partial_scan_preserves_last_pair(self):
        self.cli("scan")
        folder = self.file("p/w/.venv/data", 99).parent
        self.cli("scan")
        before = self.diff()
        folder.chmod(0)
        try:
            self.assertIn("Incomplete scan", self.cli("scan", status=2))
            self.assertEqual(self.diff(), before)
        finally:
            folder.chmod(0o700)
        self.cli("scan")
        self.assertEqual(self.diff()["logical_delta_bytes"], 0)

    def test_isolated_roots_and_state_outside_tree(self):
        second = self.base / "other"
        second.mkdir()
        self.cli("scan")
        self.cli("scan", "--root", second)
        self.cli("diff", status=1)
        alias = self.base / "alias"
        alias.symlink_to(self.root)
        for state in [self.root / "drift", alias / "drift"]:
            self.assertIn("outside", self.cli("scan", status=1, state=state))
        self.assertEqual(list(self.root.iterdir()), [])
        self.cli("scan", "--root", alias, status=1)
        self.cli("scan", "--root", f"{alias}/", status=1)

    def test_interactive_navigation_and_terminal_restore(self):
        self.cli("scan")
        self.file("one/auth/node_modules/index", 10 * MIB)
        self.file("two/api/.venv/bin", 4 * MIB)
        self.cli("scan")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 16, 80, 0, 0))
        mode = termios.tcgetattr(slave)
        proc = subprocess.Popen(
            [BINARY], stdin=slave, stdout=slave, stderr=slave,
            env={**os.environ, "DRIFT_ROOT": str(self.root), "TERM": "xterm",
                 "NO_COLOR": "1", "DRIFT_STATE_DIR": str(self.state)},
        )
        self.addCleanup(proc.wait, 3)
        self.addCleanup(proc.kill)

        def screen(keys=b"", until=b"q quit"):
            if keys:
                os.write(master, keys)
            deadline = time.monotonic() + 3
            data = b""
            while until not in data:
                timeout = max(0, deadline - time.monotonic())
                self.assertTrue(select.select([master], [], [], timeout)[0], data)
                data += os.read(master, 8192)
            return data.decode()

        self.assertIn("+14 MiB", screen())
        self.assertIn("› two/api", screen(b"\x1b[B"))
        self.assertIn("0 B → 4 MiB", screen(b"\r"))
        self.assertIn("[Dependencies]", screen(b"\t"))
        self.assertIn("› one/auth", screen(b"\r"))
        screen(b"q", until=b"\x1b[?1049l")
        self.assertEqual(proc.wait(timeout=3), 0)
        self.assertEqual(termios.tcgetattr(slave), mode)

    def test_names_and_corrupt_history(self):
        self.cli("scan")
        self.file("project/bad\n\x1b[2J/file", 4)
        self.cli("scan")
        self.assertIn("project/bad??[2J", self.cli())
        self.assertEqual(self.diff()["changes"][0]["path"], "project/bad\n\x1b[2J")
        file, = self.state.glob("*.json")
        history = json.loads(file.read_text())
        history["latest"]["trees"][0]["bytes"]["other"] = -1
        file.write_text(json.dumps(history))
        self.cli("diff", status=1)
        file.write_text("{")
        self.cli("scan", status=1)
        self.assertEqual(file.read_text(), "{")


if __name__ == "__main__":
    unittest.main()
