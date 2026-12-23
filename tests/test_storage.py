"""End-to-end tests with isolated roots, home and Trash."""

import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import subprocess
import tempfile
import time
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

    def test_nested_caches_in_backups_remain_protected(self):
        self.target = "archive.backupbundle/project/.next/cache"
        self.make(self.target + "/output", 1)
        self.make("archive.backupbundle/project/package.json")
        self.make("archive.backupbundle/pyvenv.cfg")
        self.make("archive.backupbundle/project/.gitignore").write_text(".next/\n")
        project = self.root / "archive.backupbundle/project"
        subprocess.run(["/usr/bin/git", "init", "-q", project], check=True, env=self.env)
        found, = self.inventory()["findings"]
        self.assertEqual(found["path"], "archive.backupbundle")
        self.assertEqual(found["rule"]["risk"], "Protected")
        self.cli("clean", self.target, "--json", status=1)
        self.env["DRIFT_ROOT"] = str(project)
        self.target = ".next/cache"
        self.inventory()
        self.assertFalse(self.preview()["eligible"])

    def test_repeated_environments_and_attribution_limits(self):
        self.inventory()
        for i in range(5):
            name = f".mcp/servers/env{i}"
            self.make(f"{name}/pyvenv.cfg")
            self.make(f"{name}/lib/site-packages/requests-2.dist-info/METADATA", 1)
        self.make("unrelated/.venv/pyvenv.cfg")
        self.inventory()
        flagged = json.loads(self.cli("scan", "--json"))["findings"]
        self.assertEqual(len(flagged), 6)
        self.assertEqual(sum(bool(f["context"]) for f in flagged), 5)
        self.assertEqual(sum(any("Repeated" in a for a in f["notes"]) for f in flagged), 5)
        self.assertIn("creator unverified", self.cli("scan"))
        repeated = [row for row in flagged if row["path"].startswith(".mcp/")]
        self.assertEqual(len(repeated), 5)
        for row in repeated:
            self.assertEqual(len(row["notes"]), 1)
            self.assertIn("Repeated environment", row["notes"][0])

    @unittest.skipIf(os.getuid() == 0, "root bypasses permissions")
    def test_coverage_gap(self):
        folder = self.make("app/node_modules/pkg/data", 20).parent
        self.inventory()
        folder.chmod(0)
        try:
            inv = self.inventory(status=2)
            self.assertTrue(inv["skipped"])
            self.assertFalse(inv["findings"][0]["complete"])
        finally:
            folder.chmod(0o700)
        self.assertTrue(self.inventory()["findings"][0]["complete"])

    def test_detector_extension_and_independent_policy(self):
        rules = self.home / "tools.json"
        rules.write_text(json.dumps([
            {"owner": "Demo compiler", "target": "directory", "suffix": ".compiler/objects",
             "kind": "cache", "impact": "Check the compiler."},
            {"owner": "Demo events", "target": "file", "suffix": ".trace",
             "kind": "log", "impact": "Check trace retention."},
        ]))
        self.make("app/.compiler/objects/data", 160)
        self.make("app/worker.trace", 1)
        self.inventory("--detectors", rules)
        self.make("app/worker.trace", 16)
        current = self.inventory("--detectors", rules)
        cache, log = current["findings"]
        self.assertEqual(cache["rule"]["owner"], "Demo compiler")
        self.assertEqual(cache["logical_bytes"], 160 * MIB)
        self.assertTrue(log["rule"]["extension"])
        self.assertIn("Check trace retention", self.cli("scan"))
        self.assertFalse(json.loads(self.cli("clean", cache["path"], "--json"))["eligible"])
        self.cli("clean", cache["path"], "--apply", status=1)
        self.assertTrue((self.root / cache["path"]).is_dir())

    def test_nested_attribution(self):
        self.make("p/w/node_modules/dep/.venv/lib", 2)
        self.make("p/w/.venv/sub/node_modules/file", 1)
        items = self.inventory()["findings"]
        self.assertEqual([(i["rule"]["kind"], i["logical_bytes"]) for i in items],
                         [("Dependencies", 2 * MIB), ("Environment", MIB)])

    def test_mixed_environment_count_and_cli_parity(self):
        self.inventory()
        for i in range(3):
            self.make(f"py/{i}/pyvenv.cfg", 1)
        for i in range(2):
            self.make(f"conda/{i}/conda-meta/info", 1)
        inventory = self.inventory()
        self.assertEqual(len(inventory["findings"]), 5)
        text = self.cli("scan")
        for item in inventory["findings"]:
            self.assertIn(item["path"], text)


    def test_duplicates_and_stale_artifacts(self):
        for i in range(3):
            self.make(f"backups/{i}/notes.zip", 102)
            self.make(f"tools/{i}/node_modules/test", 1)
            result = self.inventory()
        self.assertIn("Possible duplicate", str(result))
        findings = json.loads(self.cli("scan", "--json"))["findings"]
        duplicates = [f for f in findings if f["path"].startswith("backups/")]
        self.assertEqual(len(duplicates), 3)
        for row in duplicates:
            self.assertEqual(len(row["notes"]), 1)
            self.assertIn("Possible duplicate", row["notes"][0])
        old = time.time() - 100 * 86400
        path = self.root / "tools/0/node_modules"
        os.utime(path / "test", (old, old))
        os.utime(path, (old, old))
        self.assertIn("Possibly abandoned", str(self.inventory()))
        self.assertFalse(json.loads(self.cli("clean", "tools/0/node_modules", "--json"))["eligible"])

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

    def test_existing_edits_and_inconsistent_install_records(self):
        file = self.project()
        installed = self.record.read_text()
        self.record.unlink()
        self.inventory()
        self.assertFalse(self.preview()["eligible"])
        self.record.write_text(installed.replace("1.0.0", "2.0.0"))
        self.inventory()
        self.assertFalse(self.preview()["eligible"])
        self.record.write_text(installed)
        file.write_text("manual edit")
        self.inventory()
        self.assertFalse(self.preview()["eligible"])
        os.utime(file, ns=(1, 1))
        self.inventory()
        self.assertFalse(self.preview()["eligible"])

    def test_no_cross_manager_or_python_cleanup(self):
        file = self.project()
        self.make("app/bun.lock")
        self.inventory()
        self.assertFalse(self.preview()["eligible"])
        self.record.unlink()
        self.lock.unlink()
        (self.root / "app/bun.lock").unlink()
        self.make("app/pnpm-lock.yaml")
        self.make("app/node_modules/.modules.yaml").write_text("packageManager: pnpm@10.0.0")
        file.write_text("manual edit")
        self.make("app/pyproject.toml")
        self.make("app/uv.lock")
        self.make("app/.venv/pyvenv.cfg")
        self.make("app/.venv/edited.py")
        self.make("app/.gitignore").write_text("node_modules/\n.venv/\n")
        items = {f["path"]: f["rule"] for f in self.inventory()["findings"]}
        for self.target in ["app/node_modules", "app/.venv"]:
            self.assertEqual(items[self.target]["risk"], "Review")
            self.assertFalse(self.preview()["eligible"])

    def terminal(self, command="storage", cols=108):
        return Terminal(self, self.env, BINARY, command, cols=cols)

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
                    phrase = re.search(rb"Type (DELETE \d+)", data).group(1)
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
        self.assertFalse(self.preview()["eligible"])
        self.record.write_text(self.record.read_text())
        self.inventory()
        self.assertEqual(self.confirm(during=lambda: self.lock.touch()), 1)
        self.assertTrue(file.exists())
        self.record.write_text(self.record.read_text())
        self.inventory()
        self.assertEqual(self.confirm(), 0)
        self.assertFalse(file.exists())
        self.assertEqual(list(self.trash.iterdir()), [])
        self.assertEqual(json.loads(self.cli("receipts", "--json"))[-1]["state"], "deleted")
        self.assertTrue((self.root / "app/package.json").exists())


if __name__ == "__main__":
    unittest.main()
