"""One location under every name that macOS accepts for it, where a person
chooses it in a terminal. tests/native/kept_places_tests.blood asks the same of
every rule and kind."""
import json
import os
import time
import unicodedata
import unittest

import test_guards
from machine import Session
from test_cli import BINARY

LIMA = test_guards.LIMA
VLC = "Library/Caches/org.videolan.vlc"
SAVED = f"{VLC}/test-\u00c9t\u00e9.cache"
SPELLINGS = [f"{VLC}/test-\u00c9t\u00e9.cache", f"{VLC}/test-\u00e9t\u00e9.cache", f"{VLC}/TEST-\u00e9T\u00c9.cache",
             unicodedata.normalize("NFD", f"{VLC}/test-\u00c9t\u00e9.cache"), unicodedata.normalize("NFD", f"library/caches/ORG.videolan.vlc/test-\u00e9t\u00e9.cache")]


class Places(unittest.TestCase):
    setUp = test_guards.Guards.setUp
    run_drift = test_guards.Guards.run_drift
    json = test_guards.Guards.json
    eligible = test_guards.Guards.eligible
    rules = test_guards.Guards.rules
    clean = test_guards.Guards.clean
    journal = test_guards.Guards.journal

    def pick(self, search):
        """Save one exclusion with the list that Clean opens."""
        view = Session(self, self.env, BINARY, "clean")
        view.choose("Customize cleanup").expect("Enter save", b"/" + search.encode() + b"\r")
        time.sleep(.4)
        os.write(view.fd, b" ")
        view.expect("\u25cf")
        os.write(view.fd, b"\r")
        view.expect("New review").choose("Cancel")
        self.assertEqual(view.finish(), 0)

    def refused(self, name, reason=None):
        """No kind offers this name, and none accepts an answer for it."""
        for kind in ("cache", "junk"):
            preview = self.json("clean", name, "--kind", kind, status=None)
            self.assertEqual((preview["eligible"], preview["confirmation"]), (False, None), (name, kind, preview))
            if reason:
                self.assertIn(reason, preview["reason"].lower(), (name, kind))
            run = self.run_drift("clean", name, "--kind", kind, "--apply", "--json", "--confirm", f"DELETE {time.time_ns()} {'0' * 64}")
            self.assertEqual((run.returncode, json.loads(run.stdout)["accepted"]), (1, False), run)

    def json(self, *args, status=0):
        run = self.run_drift(*args, "--json")
        if status is not None:
            self.assertEqual(run.returncode, status, run)
        return json.loads(run.stdout)

    def test_a_picked_file_stays_under_every_spelling(self):
        picked = self.mac.file(SAVED, days=160)
        self.mac.file(f"{VLC}/other.cache", days=160)
        self.pick("test-")
        self.assertEqual(self.json("clean", "--exclusions"), [f"path:{SAVED}"])
        self.assertEqual(self.eligible(), {f"{VLC}/other.cache"})
        inode, body = picked.stat().st_ino, picked.read_bytes()
        for number, name in enumerate((SPELLINGS[1], SPELLINGS[3], SPELLINGS[2], SPELLINGS[0])):
            path = self.home / name
            picked.rename(path)
            # The volume agrees that every one of them is this file.
            self.assertEqual({(self.home / other).stat().st_ino for other in SPELLINGS}, {inode})
            for other in SPELLINGS:
                self.refused(other)
            # The name that is on disk meets the rule itself, not only the
            # check for its spelling.
            self.refused(name, "excluded by you")
            control = self.mac.file(f"{VLC}/control-{number}.cache", days=160)
            self.assertIn(f"{VLC}/{control.name}", self.eligible())
            self.assertFalse(any("test-" in row.lower() for row in self.eligible()))
            self.clean()
            self.assertFalse(control.exists())
            self.assertEqual((path.stat().st_ino, path.read_bytes()), (inode, body))
            picked = path
        # Another file that takes the name is covered as well.
        picked.unlink()
        for name in SPELLINGS[:4]:
            new = self.mac.file(name, days=160)
            self.assertEqual(self.eligible(), set())
            self.refused(name, "excluded by you")
            new.unlink()

    def test_a_late_exclusion_counts_under_another_spelling(self):
        picked = self.mac.file(SAVED, days=160)
        control = self.mac.file(f"{LIMA}/one/data")
        view = Session(self, self.env, BINARY, "clean")
        view.ask()
        self.rules(excluded=[f"path:{SPELLINGS[4]}"])
        view.choose()
        self.assertEqual(view.finish(), 2)
        self.assertIn("excluded by you", view.text)
        self.assertEqual((picked.exists(), control.exists()), (True, False))
        self.assertEqual({row["state"] for row in self.journal()}, {"kept", "deleted"})
        name = f"{LIMA}/\u00c9t\u00e9"
        self.mac.file(f"{name}/data")
        self.rules(excluded=[])
        phrase = self.json("clean", name, "--kind", "cache")["confirmation"]
        self.rules(excluded=[f"path:{unicodedata.normalize('NFD', name.lower())}"])
        self.assertEqual(self.run_drift("clean", name, "--kind", "cache", "--apply", "--json", "--confirm", phrase).returncode, 1)
        self.assertTrue((self.home / name / "data").exists())


if __name__ == "__main__":
    unittest.main()
