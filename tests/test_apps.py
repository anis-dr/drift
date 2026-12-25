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
