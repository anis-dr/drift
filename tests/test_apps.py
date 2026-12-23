"""Read-only app inspection against disposable bundle and Library fixtures."""

import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import time
import unittest

from terminal_session import Terminal
from test_cli import BINARY


class Apps(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "sample"
        self.root.mkdir()
        self.state = self.root / "Applications/state"
        self.env = dict(os.environ, HOME=str(self.home), DRIFT_ROOT=str(self.root),
                        DRIFT_STATE_DIR=str(self.state), TERM="xterm", NO_COLOR="1")

    def cli(self, *args, status=0):
        result = subprocess.run([BINARY, "apps", *args], env=self.env, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result)
        return result.stdout

    def bundle(self, path="Applications/Example.app", identifier="org.drift.Example", version="1.2"):
        app = self.root / path
        contents = app / "Contents"
        contents.mkdir(parents=True)
        info = {"CFBundleIdentifier": identifier, "CFBundleVersion": "7"}
        if version:
            info["CFBundleShortVersionString"] = version
        (contents / "Info.plist").write_bytes(plistlib.dumps(
            info, fmt=plistlib.FMT_BINARY if version else plistlib.FMT_XML))
        return app

    def store(self, path, old=False):
        directory = self.root / "Library" / path
        directory.mkdir(parents=True)
        data = directory / "data"
        data.write_bytes(b"content")
        if old:
            then = time.time() - 120 * 86400
            for item in (data, directory):
                os.utime(item, (then, then))
        return directory

    def test_review_only_plan_and_sensitive_storage(self):
        bundle = self.bundle()
        self.bundle("Applications/Example.app/Contents/Helpers/Nested.app")
        cache = self.store("Caches/org.drift.example")
        os.link(cache / "data", cache / "alias")
        self.store("Logs/Example")
        self.store("Containers/org.drift.Example")
        self.store("Application Support/org.drift.example")
        self.store("Group Containers/org.drift.example")
        prefs = self.root / "Library/Preferences/org.drift.Example.plist"
        prefs.parent.mkdir()
        prefs.write_bytes(b"settings")
        report = json.loads(self.cli("--json"))
        self.assertTrue(report["complete"] and report["review_only"])
        self.assertIsNone(report["recoverable_bytes"])
        app, = report["apps"]
        self.assertEqual(app["version"], "1.2")
        self.assertEqual(app["logical_bytes"], sum(p.stat().st_size for p in bundle.rglob("Info.plist")))
        self.assertEqual(app["uninstall_plan"], [str(bundle), str(cache)])
        stores = {x["category"]: x for x in report["storage"]}
        self.assertEqual(len(stores), 6)
        self.assertEqual(stores["Caches"]["logical_bytes"], 7)
        self.assertEqual(stores["Logs"]["evidence"], "Name match only")
        self.assertEqual(stores["Group Containers"]["exclusion"], "Shared container")
        for category, row in stores.items():
            self.assertEqual(row["owners"], [str(bundle)])
            self.assertEqual(bool(row["exclusion"]), category != "Caches")
        self.assertIn("Uninstall plan · review only", self.cli())
        self.cli("--apply", status=1)
        self.assertTrue(bundle.is_dir())
        self.assertEqual(prefs.read_bytes(), b"settings")
        self.assertFalse(self.state.exists())

    def test_versions_and_ambiguous_owners(self):
        first = self.bundle()
        second = self.bundle("Applications/Tools/Example 2.app", "ORG.DRIFT.EXAMPLE", "")
        self.store("Caches/org.drift.example")
        report = json.loads(self.cli("--json"))
        self.assertEqual({a["version"] for a in report["apps"]}, {"1.2", "7"})
        for app in report["apps"]:
            self.assertEqual(app["copies"], 2)
            self.assertEqual(app["uninstall_plan"], [app["path"]])
        store, = report["storage"]
        self.assertEqual(set(store["owners"]), {str(first), str(second)})
        self.assertIn("Shared", store["exclusion"])
        self.assertIn("Other copy", self.cli())

    def test_old_unmatched_storage_and_partial_suppression(self):
        self.bundle()
        old = self.store("Application Support/org.drift.fixture-uninstalled", old=True)
        self.store("Caches/org.drift.fresh")
        self.store("Caches/com.apple.drift-fixture", old=True)
        self.store("Containers/group.drift.shared", old=True)
        self.store("Group Containers/org.drift.unmatched", old=True)
        self.store("Logs/org.bad.id with spaces", old=True)
        report = json.loads(self.cli("--json"))
        self.assertEqual([s["path"] for s in report["storage"] if s["possible_leftover"]], [str(old)])
        self.assertIn("Possible leftover", self.cli())
        plist = self.root / "Applications/Invalid.app/Contents/Info.plist"
        plist.parent.mkdir(parents=True)
        plist.symlink_to(self.root / "Applications/Example.app/Contents/Info.plist")
        partial = json.loads(self.cli("--json", status=2))
        self.assertFalse(partial["complete"])
        self.assertIn("Invalid.app", partial["skipped"][0])
        self.assertFalse(any(x["possible_leftover"] for x in partial["storage"]))
        app, = partial["apps"]
        self.assertFalse(app["uninstall_plan"])
        self.assertIn("plans and leftover hints withheld", self.cli(status=2))

    def test_scope_state_cloud_and_symlinks(self):
        app = self.bundle()
        self.bundle("Applications/state/Private.app")
        self.bundle("Library/CloudStorage/Applications/Remote.app")
        self.bundle("Library/Mobile Documents/Remote.app")
        outside = self.bundle("../Outside.app")
        (self.root / "Applications/Alias.app").symlink_to(outside)
        (app / "Contents/alias").symlink_to(outside)
        report = json.loads(self.cli("--json"))
        self.assertEqual([a["path"] for a in report["apps"]], [str(app)])
        self.assertEqual(report["apps"][0]["logical_bytes"], (app / "Contents/Info.plist").stat().st_size)
        self.cli("--root", self.state, status=1)
        self.cli("--root", self.root / "Library/CloudStorage", status=1)
        self.cli("--root", self.root / "Applications/Alias.app", status=1)
        (app / "Contents/.remote.icloud").touch()
        partial = json.loads(self.cli("--json", status=2))
        self.assertFalse(partial["apps"][0]["complete"])
        self.assertIn(".remote.icloud", partial["skipped"][0])

    def test_untrusted_metadata_and_partial_terminal(self):
        self.bundle()
        invalid = self.bundle("Applications/Not an app.app") / "Contents/Info.plist"
        invalid.write_bytes(plistlib.dumps({"CFBundlePackageType": "BNDL", "CFBundleIdentifier": "org.demo.lib"}))
        linked = self.root / "Applications/Linked.app/Contents"
        linked.mkdir(parents=True)
        source = self.home / "linked.plist"
        source.write_bytes(plistlib.dumps({"CFBundleIdentifier": "org.demo.linked"}))
        os.link(source, linked / "Info.plist")
        self.bundle("Applications/Bad ID.app", "org.bad.id with spaces")
        self.bundle("Applications/Dropbox/Hidden.app")
        partial = json.loads(self.cli("--json", status=2))
        self.assertEqual(len(partial["apps"]), 1)
        self.assertEqual(len(partial["skipped"]), 4)
        self.assertFalse(partial["apps"][0]["uninstall_plan"])
        view = Terminal(self, self.env, BINARY, "apps")
        self.assertIn("Partial", view())
        self.assertIn("Skipped", view(b"s"))
        view(b"q")

    def test_terminal_drill_down_filter_and_leftovers(self):
        self.bundle("Applications/Ex\x1bample.app")
        self.store("Caches/org.drift.Example")
        self.store("Logs/org.drift.fixture-uninstalled", old=True)
        self.assertNotIn("\x1b", self.cli())
        view = Terminal(self, self.env, BINARY, "apps")
        self.assertIn("› Ex?ample", view())
        self.assertIn("Uninstall plan · review only", view(b"/example\r\r"))
        self.assertIn("› Ex?ample", view(b"\x7f"))
        self.assertIn("Caches/org.drift.Example", view(b"\t"))
        self.assertIn("Possible leftovers", view(b"l"))
        self.assertIn("No scanned or registered app", view(b"\r"))
        self.assertIn("review", view.resize(48, 16).lower())
        view(b"q")
        self.assertFalse(self.state.exists())
