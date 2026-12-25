"""End-to-end tests with isolated roots, home and Trash."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_cli import BINARY, MIB
from terminal_session import Terminal


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "workspace"
        self.root.mkdir()
        self.trash = self.home / ".Trash"
        self.trash.mkdir()
        self.state = self.home / "state"
        self.env = dict(os.environ, DRIFT_ROOT=str(self.root), DRIFT_STATE_DIR=str(self.state),
                        HOME=str(self.home), TERM="xterm", NO_COLOR="1")

    def cli(self, *args, status=0):
        result = subprocess.run([BINARY, *args], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, status, result)
        return result.stdout if result.stdout else result.stderr

    def make(self, name, mb=0):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("wb") as out:
            out.truncate(mb * MIB)
        return file

    def inventory(self, *args, status=0):
        return json.loads(self.cli("discover", "--json", *args, status=status))

    def project(self):
        self.target = "app/node_modules"
        file = self.make("app/node_modules/pkg/file", 1)
        manifest = {"name": "app", "dependencies": {"pkg": "1.0.0"}}
        package = {"version": "1.0.0", "resolved": "https://registry.npmjs.org/pkg/-/pkg-1.0.0.tgz",
                   "integrity": "sha512-" + "A" * 86 + "=="}
        self.make("app/node_modules/pkg/package.json").write_text(json.dumps({"name": "pkg", "version": "1.0.0"}))
        self.make("app/package.json").write_text(json.dumps(manifest))
        lock = {"name": "app", "lockfileVersion": 3, "packages": {"": manifest, "node_modules/pkg": package}}
        self.lock = self.make("app/package-lock.json")
        self.lock.write_text(json.dumps(lock))
        del lock["packages"][""]
        self.record = self.make("app/node_modules/.package-lock.json")
        self.record.write_text(json.dumps(lock))
        self.make("app/.gitignore").write_text("node_modules/\n")
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "app"], check=True, env=self.env)
        self.inventory()
        return file

    def preview(self):
        return json.loads(self.cli("clean", self.target, "--json"))

    def test_preview_is_bound_to_visible_selection_and_rechecked(self):
        file = self.project()
        self.make("other/.venv/pyvenv.cfg", 1)
        self.inventory()
        self.inventory()
        plan = self.preview()
        self.assertTrue(plan["eligible"])
        # This fixture orders sparse dependencies by logical length.
        screen = Terminal(self, self.env, BINARY, "storage", "--logical")
        self.assertIn("› Node.js dependencies", screen(until="Recoverable space unknown"))
        self.assertIn("› Node.js dependencies", screen(b"a"))
        self.assertIn("› Node.js dependencies", screen(b"a"))
        self.assertIn(plan["reason"], screen(b"p"))
        self.assertNotIn("Permanent deletion", screen(b"\r"))
        self.assertIn("› Python environment", screen(b"j"))
        blocked = screen(b"p")
        self.assertIn("other/.venv", blocked)
        self.assertIn("Blocked", blocked)
        self.assertNotIn("Permanent deletion", blocked)
        screen(b"\r")
        screen(b"k")
        self.assertIn("Permanent deletion", screen(b"p"))
        self.record.unlink()
        stale = screen(b"p")
        self.assertIn("Blocked", stale)
        self.assertNotIn("Permanent deletion", stale)
        screen(b"q")
        self.assertTrue(file.exists())
        self.assertFalse(list(self.trash.iterdir()))

    def test_a_file_that_another_program_holds_blocks_its_folder(self):
        file = self.project()
        self.assertTrue(self.preview()["eligible"])
        with file.open("rb"):
            self.assertFalse(self.preview()["eligible"])
        self.assertTrue(file.exists())

if __name__ == "__main__":
    unittest.main()
