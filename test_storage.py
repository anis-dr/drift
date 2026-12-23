"""End-to-end tests with isolated roots, history, home and Trash."""

import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import tempfile
import time
import unittest

from test_cli import BINARY, MIB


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

    def test_disjoint_store_and_large_file_sizes(self):
        self.make(".ollama/models/blobs/model", 1024)
        self.make("Library/Developer/Xcode/DerivedData/build", 256)
        self.make("Downloads/test.dmg", 150)
        self.make("Downloads/notes", 1)
        db = self.make("app/data.sqlite", 120)
        os.link(db, self.root / "link")
        (self.root / "loop").symlink_to(self.root)
        self.env["DRIFT_STATE_DIR"] = str(self.root / ".drift")
        inv = self.inventory()
        self.assertEqual(inv["logical_bytes"], (1024 + 256 + 150 + 1 + 120) * MIB)
        self.assertEqual(sum(f["logical_bytes"] for f in inv["findings"]), inv["logical_bytes"])
        items = {f["path"]: f["rule"] for f in inv["findings"]}
        self.assertEqual(items[".ollama/models"]["owner"], "AI models")
        self.assertEqual(items["app/data.sqlite"]["risk"], "Protected")
        self.assertEqual(items["Downloads/test.dmg"]["risk"], "Review")
        self.assertEqual(self.inventory()["logical_bytes"], inv["logical_bytes"])
        self.assertIn("Xcode DerivedData", self.cli("storage"))

    def test_repeated_environments_and_attribution_limits(self):
        self.inventory()
        for i in range(5):
            name = f".mcp/servers/env{i}"
            self.make(f"{name}/pyvenv.cfg")
            self.make(f"{name}/lib/site-packages/requests-2.dist-info/METADATA", 1)
        self.make("unrelated/.venv/pyvenv.cfg")
        self.inventory()
        flagged = json.loads(self.cli("alerts", "--json"))["findings"]
        self.assertEqual(len(flagged), 6)
        self.assertTrue(all("Burst" in f["alerts"][0] for f in flagged))
        self.assertEqual(sum(f["mcp_context"] for f in flagged), 5)
        self.assertEqual(sum(any("Repeated" in a for a in f["alerts"]) for f in flagged), 5)
        self.assertIn("creator unverified", self.cli("alerts"))

    @unittest.skipIf(os.getuid() == 0, "root bypasses permissions")
    def test_coverage_gap(self):
        folder = self.make("app/node_modules/pkg/data", 20).parent
        self.inventory()
        folder.chmod(0)
        try:
            inv = self.inventory(status=2)
            self.assertTrue(inv["skipped"])
            self.assertFalse(inv["findings"][0]["complete"])
            self.assertIsNone(inv["findings"][0]["delta_bytes"])
        finally:
            folder.chmod(0o700)
        item = self.inventory()["findings"][0]
        self.assertIsNone(item["delta_bytes"])
        self.assertFalse(item["alerts"])

    def project(self):
        self.target = "app/node_modules"
        file = self.make("app/node_modules/pkg/file", 1)
        self.make("app/package.json")
        self.make("app/pnpm-lock.yaml")
        self.make("app/.gitignore").write_text("node_modules/\n")
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "app"], check=True, env=self.env)
        self.inventory()
        return file

    def preview(self):
        return json.loads(self.cli("clean", self.target, "--json"))

    def test_blocked_cleanup(self):
        file = self.project()
        self.cli("clean", "../workspace/app/node_modules", "--apply", status=1)
        self.cli("clean", self.target, "--apply", status=1)
        with file.open("rb"):
            self.assertFalse(self.preview()["eligible"])
        subprocess.run(["/usr/bin/git", "-C", self.root / "app", "add", "-f", file],
                       check=True, env=self.env)
        self.assertFalse(self.preview()["eligible"])
        self.assertTrue(file.exists())
        self.assertFalse(list(self.trash.iterdir()))

    def confirm(self, answer=None, during=None):
        master, slave = pty.openpty()
        try:
            with subprocess.Popen([BINARY, "clean", self.target, "--apply"], stdin=slave,
                                  stdout=slave, stderr=slave, env=self.env) as proc:
                try:
                    data = b""
                    while b"to cancel" not in data:
                        self.assertTrue(select.select([master], [], [], 8)[0], data)
                        data += os.read(master, 8192)
                    phrase = re.search(rb"Type (TRASH \d+)", data).group(1)
                    if during:
                        during()
                    os.write(master, (phrase if answer is None else answer) + b"\n")
                    return proc.wait(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.kill()
        finally:
            os.close(master)
            os.close(slave)

    def test_confirm_or_cancel_and_revalidate(self):
        file = self.project()
        plan = self.preview()
        self.assertTrue(plan["eligible"], plan)
        self.assertEqual(self.confirm(b"no"), 1)
        self.assertTrue(file.exists())
        self.assertEqual(self.confirm(during=lambda: file.touch()), 1)
        self.assertTrue(file.exists())
        self.assertEqual(self.confirm(), 0)
        self.assertFalse(file.exists())
        self.assertTrue((Path(plan["destination"]) / "pkg/file").exists())
        self.assertTrue((self.root / "app/package.json").exists())


if __name__ == "__main__":
    unittest.main()
