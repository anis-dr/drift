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

from terminal_session import Terminal


BINARY = Path(__file__).resolve().parents[1] / "drift"
MIB = 1024 * 1024


class DriftCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "Family archive"
        self.root.mkdir()
        self.state = self.base / "state"

    def cli(self, *args, status=0, state=None):
        result = subprocess.run(
            [BINARY, *args],
            env={**os.environ, "HOME": str(self.base), "DRIFT_ROOT": str(self.root),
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

    def test_generated_help_version_and_completions(self):
        help_text = self.cli("--help")
        for verb in ("monitor", "media", "apps", "duplicates", "files", "settings", "junk", "installers", "watch", "daemon", "history", "storage", "alerts", "discover", "clean", "scan", "snapshot", "diff", "compare", "usage"):
            self.assertRegex(help_text, rf"(?m)^  {verb} +")
            page = self.cli(verb, "-h")
            self.assertIn(f"Usage: drift {verb}", page)
            self.assertIn("--root", page)
            self.assertEqual("--apply" in page, verb == "clean")
            self.assertEqual("--samples" in page, verb == "watch")
        self.assertIn("home directory", help_text)
        self.assertIn("drift usage .", help_text)
        self.assertIn("DRIFT_ROOT or home", self.cli("usage", "--help"))
        watch = self.cli("watch", "--help")
        for hint in ("foreground", "Ctrl-C", "250,000", "drift watch --root ."):
            self.assertIn(hint, watch)
        self.assertIn("[default: 3]", watch)
        self.assertIn("[default: 2]", watch)
        self.assertEqual(self.cli("--version").strip(), "drift 3.0.0")
        for shell in ("bash", "zsh", "fish"):
            script = self.cli("--completions", shell)
            for word in ("drift", "discover", "detectors", "clean", "apply", "watch", "compare", "usage", "logical", "daemon", "notify"):
                self.assertIn(word, script)
        self.assertFalse(self.state.exists())

    def test_cli_rejects_invalid_requests_before_io(self):
        for args in ("snapshot --json", "missing", "clean a b", "clean a --apply --json",
                     "--json --apply clean a", "clean a --apply --apply", "storage --json --json",
                     "discover --docker --docker", "watch --processes --processes", "watch --interval 0",
                     "watch --interval 3601", "watch --samples 3601", "watch --samples -1", "watch --samples x",
                     "alerts --since 0", "history --since -1", "storage --since 1 --since 2", "diff --since 1",
                     "scan --root", "scan --root --apply", "scan --root a --root b", "discover --detectors",
                     "diff --apply", "discover --processes", "--apply garbage clean", "--completions pwsh"):
            with self.subTest(args=args):
                self.assertIn("error:", self.cli(*args.split(), status=1))
        self.assertFalse(self.state.exists())

    def test_legacy_flag_order_and_explicit_root_precedence(self):
        alt = self.base / "other"
        alt.mkdir()
        self.cli("--root", alt, "snapshot")
        self.cli("snapshot", "--root", alt)
        self.assertEqual(self.cli("--json", "--root", alt, "diff"), self.cli("diff", "--root", alt, "--json"))
        self.assertIn("No baseline", self.cli("diff", status=1))
        self.cli("--json", "discover")
        self.cli("discover", "--json")
        for verb in ("storage", "alerts", "history"):
            self.assertEqual(self.cli("--since", "1", "--json", verb), self.cli(verb, "--json", "--since", "1"))

    def test_first_scan_growth_and_no_change(self):
        self.assertIn("No baseline", self.cli("compare", status=1))
        self.cli("snapshot")
        self.assertIn("again", self.cli("diff", status=1))
        self.file("project-a/feature-auth/node_modules/pkg/index", 10 * MIB)
        self.file("project-b/feature-api/tools/.venv/bin/python", 4 * MIB)
        self.cli("snapshot")
        result = self.diff()
        self.assertEqual(result["logical_delta_bytes"], 14 * MIB)
        first, second = result["changes"]
        self.assertEqual(first["path"], "project-a/feature-auth/node_modules/pkg")
        self.assertEqual(first["categories"], [dict(category="Files", before_bytes=0, after_bytes=10*MIB, delta_bytes=10*MIB)])
        self.assertEqual(second["delta_bytes"], 4 * MIB)
        self.assertEqual(self.cli("compare"), self.cli("diff"))
        self.assertNotIn("\x1b", self.cli("compare"))
        self.cli("snapshot")
        self.assertEqual(self.diff()["changes"], [])
        self.assertEqual(self.diff()["logical_delta_bytes"], 0)

    def test_shared_links_loops_nested_dependencies_and_loose_files(self):
        self.cli("snapshot")
        source = self.file("a/tree/node_modules/pkg/.venv/file", 200)
        self.file("b/tree/file", 30)
        self.file("loose", 7)
        os.link(source, self.root / "b/tree/shared")
        (self.root / "b/tree/loop").symlink_to(self.root)
        (self.root / "outside").symlink_to(self.state)
        self.cli("snapshot")
        self.assertEqual(self.diff()["logical_delta_bytes"], 237)
        self.assertEqual(self.diff()["changes"][0]["delta_bytes"], 200)
        self.cli("snapshot")
        self.assertEqual(self.diff()["changes"], [])
        self.assertEqual(source.stat().st_nlink, 2)

    def test_clone_counts_logical_length(self):
        source = self.file("proj/tree/src", 8192)
        self.cli("snapshot")
        subprocess.run(["cp", "-c", source, source.with_name("copy")], check=True)
        self.cli("snapshot")
        self.assertEqual(self.diff()["logical_delta_bytes"], 8192)
        self.assertIn("Recoverable space unknown", self.cli("compare"))

    @unittest.skipIf(os.getuid() == 0, "root can read mode 000")
    def test_partial_scan_preserves_last_pair(self):
        self.cli("snapshot")
        folder = self.file("p/w/.venv/data", 99).parent
        self.cli("snapshot")
        before = self.diff()
        folder.chmod(0)
        try:
            self.assertIn("Incomplete scan", self.cli("snapshot", status=2))
            self.assertEqual(self.diff(), before)
        finally:
            folder.chmod(0o700)
        self.cli("snapshot")
        self.assertEqual(self.diff()["logical_delta_bytes"], 0)

    def test_isolated_roots_and_state_outside_tree(self):
        second = self.base / "other"
        second.mkdir()
        self.cli("snapshot")
        self.cli("snapshot", "--root", second)
        self.cli("diff", status=1)
        alias = self.base / "alias"
        alias.symlink_to(self.root)
        for state in [self.root / "drift", alias / "drift"]:
            self.assertIn("outside", self.cli("snapshot", status=1, state=state))
        self.assertEqual(list(self.root.iterdir()), [])
        self.cli("snapshot", "--root", alias, status=1)
        self.cli("snapshot", "--root", f"{alias}/", status=1)

    def test_interactive_navigation_and_terminal_restore(self):
        self.cli("snapshot", "--classify")
        self.file("one/auth/node_modules/index", 10 * MIB)
        self.file("two/api/.venv/bin", 4 * MIB)
        self.cli("snapshot", "--classify")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 16, 80, 0, 0))
        mode = termios.tcgetattr(slave)
        proc = subprocess.Popen(
            [BINARY, "compare"], stdin=slave, stdout=slave, stderr=slave,
            env={**os.environ, "HOME": str(self.base), "DRIFT_ROOT": str(self.root), "TERM": "xterm",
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

        first = screen()
        self.assertIn("+14 MiB", first)
        self.assertNotIn("\x1b[38;", first)
        os.write(master, b"\x1b[")
        time.sleep(0.005)
        self.assertIn("›", screen(b"B", until="›".encode()))
        screen(b"\x03", until=b"\x1b[?1049l")
        self.assertEqual(proc.wait(timeout=3), 0)
        # Darwin sets PENDIN until the first canonical read after raw mode.
        os.write(master, b"restored\n")
        self.assertTrue(select.select([slave], [], [], 2)[0])
        self.assertEqual(os.read(slave, 64), b"restored\n")
        self.assertEqual(termios.tcgetattr(slave), mode)

        env = dict(os.environ, HOME=str(self.base), DRIFT_ROOT=str(self.root), NO_COLOR="1", DRIFT_STATE_DIR=str(self.state))
        view = Terminal(self, env, BINARY, "compare", cols=80, rows=16)
        self.assertIn("+14 MiB", view())
        self.assertIn("› two/api", view(b"\x1b[B"))
        self.assertIn("0 B → 4 MiB", view(b"\r"))
        self.assertIn("[Categories]", view(b"\t"))
        self.assertIn("› one/auth", view(b"\r"))
        self.assertIn("[Categories]", view(b"\r"))
        self.assertIn("Enlarge terminal", view.resize(32, 10, "Enlarge terminal"))
        self.assertIn("[Categories]", view.resize(80, 16, "[Categories]"))
        view(b"q")

    def test_names_and_corrupt_history(self):
        self.cli("snapshot")
        self.file("project/bad\n\x1b[2J/file", 4)
        self.cli("snapshot")
        self.assertIn("project/bad??[2J", self.cli("compare"))
        self.assertEqual(self.diff()["changes"][0]["path"], "project/bad\n\x1b[2J")
        file, = self.state.glob("*.json")
        history = json.loads(file.read_text())
        history["latest"]["folders"][0]["parts"][0]["bytes"] = -1
        file.write_text(json.dumps(history))
        self.cli("diff", status=1)
        file.write_text("{")
        self.cli("snapshot", status=1)
        self.assertEqual(file.read_text(), "{")


if __name__ == "__main__":
    unittest.main()
