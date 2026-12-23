"""End-to-end tests with isolated roots, history, home and Trash."""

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

    def test_corrupt_observations_cannot_override_saved_history(self):
        self.make("worker.log", 12)
        self.inventory()
        file, = self.state.glob("storage-*.json")
        raw = json.loads(file.read_text())
        raw["latest"]["findings"][0]["observations"] = [1, 2, 3]
        file.write_text(json.dumps(raw))
        self.cli("storage", "--json", status=1)
        self.cli("discover", "--json", status=1)
        self.assertEqual(json.loads(file.read_text()), raw)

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
        self.assertEqual(sum(bool(f["context"]) for f in flagged), 5)
        self.assertEqual(sum(any("Repeated" in a for a in f["alerts"]) for f in flagged), 5)
        self.assertIn("creator unverified", self.cli("alerts"))
        self.cli("mute", self.root / ".mcp")
        muted = json.loads(self.cli("alerts", "--json"))["findings"]
        repeated = [row for row in muted if row["path"].startswith(".mcp/")]
        self.assertEqual(len(repeated), 5)
        for row in repeated:
            self.assertEqual(len(row["alerts"]), 1)
            self.assertIn("Repeated environment", row["alerts"][0])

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
        # Only the preceding complete scan became a baseline.
        self.assertEqual(item["delta_bytes"], 0)
        self.assertFalse(item["alerts"])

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
        self.assertIn("growth", log["alerts"][0])
        self.assertIn("Check trace retention", self.cli("alerts"))
        self.assertFalse(json.loads(self.cli("clean", cache["path"], "--json"))["eligible"])
        self.cli("clean", cache["path"], "--apply", status=1)
        self.assertTrue((self.root / cache["path"]).is_dir())

    def test_nested_attribution_in_both_scan_modes(self):
        self.cli("snapshot", "--classify")
        self.make("p/w/node_modules/dep/.venv/lib", 2)
        self.make("p/w/.venv/sub/node_modules/file", 1)
        self.cli("snapshot", "--classify")
        changes = json.loads(self.cli("diff", "--json"))["changes"]
        self.assertEqual([(c["path"], c["categories"][0]["category"], c["delta_bytes"]) for c in changes],
                         [("p/w/node_modules", "Node.js dependencies", 2*MIB),
                          ("p/w/.venv", "Python environment", MIB)])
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
        text = self.cli("alerts")
        for item in inventory["findings"]:
            self.assertEqual(item["alerts"], ["Burst · 5 new environments since baseline"])
        self.assertEqual(text.count("5 new environments"), 5)
        self.assertNotIn("5 new Python", text)
        self.assertNotIn("5 new Conda", text)

    def test_history_growth_recurrence_and_threshold_gaps(self):
        for value in (12, 25, 290, 40, 280, 270):
            self.make("server.log", value)
            result = self.inventory()
            if value == 290:
                self.assertIn("Sustained growth", str(result))
        row, = result["findings"]
        self.assertIn("Recurrence", str(row["alerts"]))
        self.assertIn("Churn", str(row["alerts"]))
        self.assertIn("rotation", row["diagnosis"]["prevention"])
        earlier = json.loads(self.cli("storage", "--since", "5", "--json"))
        self.assertEqual(earlier["net_logical_bytes"], 258 * MIB)
        self.assertEqual(earlier["findings"][0]["delta_bytes"], 258 * MIB)
        self.make("server.log", 1)
        self.assertEqual(self.inventory()["unlisted"], ["server.log"])
        self.make("server.log", 20)
        row, = self.inventory()["findings"]
        self.assertIsNone(row["delta_bytes"])
        self.assertNotIn("Recurrence", str(row["alerts"]))
        for _ in range(6):
            self.inventory()
        self.assertEqual(len(json.loads(self.cli("history", "--json"))), 12)
        self.cli("storage", "--since", "12", status=1)

    def test_accumulation_duplicates_and_stale_artifacts(self):
        for i in range(3):
            self.make(f"backups/{i}/notes.zip", 102)
            self.make(f"tools/{i}/node_modules/test", 1)
            result = self.inventory()
        self.assertIn("Accumulation", str(result))
        self.assertIn("Possible duplicate", str(result))
        self.cli("mute", self.root / "backups")
        findings = json.loads(self.cli("alerts", "--json"))["findings"]
        duplicates = [f for f in findings if f["path"].startswith("backups/")]
        self.assertEqual(len(duplicates), 3)
        for row in duplicates:
            self.assertEqual(len(row["alerts"]), 1)
            self.assertIn("Possible duplicate", row["alerts"][0])
        old = time.time() - 100 * 86400
        path = self.root / "tools/0/node_modules"
        os.utime(path / "test", (old, old))
        os.utime(path, (old, old))
        self.assertIn("Possibly abandoned", str(self.inventory()))
        self.assertFalse(json.loads(self.cli("clean", "tools/0/node_modules", "--json"))["eligible"])

    def test_default_discovery_and_snapshot_roots_stay_separate(self):
        del self.env["DRIFT_ROOT"]
        trees = self.home / "Archive/Personal photos"
        trees.mkdir(parents=True)
        self.env["DRIFT_ROOT"] = str(trees)
        self.cli("snapshot")
        (trees / "project/branch").mkdir(parents=True)
        (trees / "project/branch/file").write_bytes(b"tree")
        self.make("unrelated", 1)
        self.cli("snapshot")
        result = json.loads(self.cli("diff", "--json"))
        self.assertEqual(result["root"], str(trees))
        self.assertEqual(result["logical_delta_bytes"], 4)
        self.assertEqual(self.cli("compare"), self.cli("diff"))
        del self.env["DRIFT_ROOT"]
        self.assertEqual(self.inventory()["root"], str(self.home))

    def test_home_watch_is_bounded_and_interruptible(self):
        del self.env["DRIFT_ROOT"]
        events = [json.loads(line) for line in self.cli("watch", "--json").splitlines()]
        self.assertEqual(len(events), 3)
        for event in events:
            self.assertEqual(event["root"], str(self.home))
            self.assertIn("disabled", event["attribution"])
        with subprocess.Popen([BINARY, "watch"], env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as proc:
            self.assertIn("foreground", proc.stderr.readline())
            proc.send_signal(signal.SIGINT)
            proc.communicate(timeout=3)
            self.assertIn(proc.returncode, (-signal.SIGINT, 130))
        self.assertFalse(self.state.exists())

    def test_foreground_watch_process_and_parent(self):
        file = self.make("writer.log")
        self.make("closed.log")
        with file.open("ab") as out, subprocess.Popen(
            [BINARY, "watch", "--processes", "--interval", "1", "--samples", "1", "--json"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        ) as proc:
            self.assertIn("foreground", proc.stderr.readline())
            out.write(b"event" * 1000)
            out.flush()
            os.fsync(out.fileno())
            raw, error = proc.communicate(timeout=20)
            self.assertEqual(proc.returncode, 0, error)
            event = json.loads(raw)
            self.assertEqual(event["net_logical_bytes"], 5000)
            row, = event["changes"]
            self.assertEqual(row["path"], "writer.log")
            self.assertEqual(row["logical_delta_bytes"], 5000)
            self.assertIn("inferred", event["attribution"])
            actor = next(a for a in row["possible_writers"] if a["pid"] == os.getpid())
            self.assertEqual(actor["parent_pid"], os.getppid())
            self.assertIn("process_write_bytes", actor)
        self.assertFalse(self.state.exists())

    def test_watch_without_process_visibility(self):
        with subprocess.Popen(
            [BINARY, "watch", "--interval", "1", "--samples", "1", "--json"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        ) as proc:
            self.assertIn("foreground", proc.stderr.readline())
            self.make("new", 1)
            event = json.loads(proc.communicate(timeout=5)[0])
            self.assertEqual(event["changes"][0]["possible_writers"], [])
            self.assertIn("disabled", event["attribution"])
        self.assertFalse(self.state.exists())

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
        self.assertIn("› Node.js dependencies", screen())
        self.assertIn("› Node.js dependencies", screen(b"a"))
        self.assertIn("› Node.js dependencies", screen(b"a"))
        self.assertIn(plan["reason"], screen(b"p"))
        self.assertNotIn("Permanent deletion", screen(b"\t"))
        self.assertIn("Scan history", screen(b"\t"))
        self.assertIn("› -2", screen(b"["))
        self.assertIn("› Node.js dependencies", screen(b"\t"))
        self.assertIn("Permanent deletion", screen(b"p"))
        self.assertNotIn("Permanent deletion", screen(b"]"))
        self.assertIn("Permanent deletion", screen(b"p"))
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

    def test_terminal_history_alerts_and_text_match_json(self):
        for n in [12, 28, 60]:
            self.make("logs/server.log", n)
            self.inventory()
        value = json.loads(self.cli("alerts", "--json", "--since", "2"))
        item, = value["findings"]
        self.assertEqual(item["delta_bytes"], 48 * MIB)
        self.assertIn(item["diagnosis"]["prevention"], self.cli("alerts"))
        screen = self.terminal("alerts")
        self.assertIn("+32 MiB", screen())
        self.assertIn("+48 MiB", screen(b"["))
        detail = screen(b"\r")
        self.assertIn(item["path"], detail)
        self.assertIn(item["alerts"][0], detail)
        self.assertIn(item["diagnosis"]["prevention"], detail)
        self.assertIn("Net logical change · +48 MiB", screen(b"\t"))
        screen(b"q")
        narrow = self.terminal(cols=40)
        self.assertIn("logs/server.log", narrow())
        self.assertIn("Prevention", narrow(b"\r"))
        narrow(b"q")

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
        self.assertEqual(json.loads(self.cli("clean", "history", "--json"))[-1]["state"], "deleted")
        self.assertTrue((self.root / "app/package.json").exists())


if __name__ == "__main__":
    unittest.main()
