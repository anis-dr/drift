"""Optimize on a real terminal, against stand-in system programs. Nothing here can
reach the host's settings. tests/native/optimize_tests.blood has the rules."""
import json
import os
import signal
import subprocess
import tempfile
import unittest

from machine import Machine, Session
from test_cli import BINARY

ASK = "to cancel: "


class Optimize(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.mac.maintenance()
        self.home = self.mac.home
        self.env = self.mac.environment()

    def report(self):
        run = subprocess.run([BINARY, "optimize", "--json"], env=self.env, text=True, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run)
        self.assertNotIn("\x1b", run.stdout)
        return {task["id"]: task for task in json.loads(run.stdout)["tasks"]}

    def open(self):
        return Session(self, self.env, BINARY, "optimize")

    def journal(self):
        return {row["original"]: row for row in json.loads((self.home / "state/activity.json").read_text())}

    def writes(self):
        return [call for call in self.mac.calls() if call.split()[0] in ("sudo", "qlmanage", "killall", "arp") or
                call.startswith(("defaults write", "defaults delete", "route -n flush", "mdutil -E", "dscacheutil -flush", "diskutil reset"))]

    def seed(self):
        path = self.home / "Library/Saved Application State/com.example.old.savedState"
        self.mac.file(path.relative_to(self.home) / "data", 9000, 60)
        self.mac.age(path, 60)
        (self.home / "defaults/com.apple.frameworks.diskimages.skip-verify").write_text("1\n")
        self.mac.database("Library/Preferences/com.apple.LaunchServices.QuarantineEventsV2",
                          "CREATE TABLE LSQuarantineEvent(a); INSERT INTO LSQuarantineEvent VALUES(1),(2);")
        self.mac.database("Library/Safari/History.db", """CREATE TABLE h(a);
            WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<4000) INSERT INTO h SELECT hex(randomblob(100)) FROM c;
            DELETE FROM h WHERE rowid % 5 > 0;""")

    def test_apply_verifies_records_and_withdraws_access(self):
        self.seed()
        before = self.mac.everything(("state", "calls.log", "granted", ".config", "defaults"))
        view = self.open()
        view.expect("Performance diagnosis").expect("Finder Cache Refresh").expect(ASK)
        self.assertEqual(self.writes(), [])
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 0)
        self.assertIn("Applied 2 optimizations", view.text)
        self.assertEqual(view.states, ["working", "blocked:kind=permission", "working", "blocked:kind=permission",
                                       "blocked:kind=auth", "working", "done"])
        self.assertIn("Requested 2, macOS does not report the result", view.text)
        self.assertEqual(self.mac.calls("sudo")[-1], "sudo -k")
        rows = self.journal()
        self.assertEqual({name.split(" · ")[1]: row["state"] for name, row in rows.items()},
                         {"Finder Cache Refresh": "requested", "Network Cache Refresh": "requested",
                          "Prevent Finder .DS_Store": "applied", "Legacy Overrides": "applied"})
        # Databases, window states and every other file are exactly as before.
        self.assertEqual(self.mac.everything(("state", "calls.log", "granted", ".config", "defaults")), before)
        self.assertFalse(any(call.startswith(("sqlite3", "rm")) for call in self.mac.calls()))
        again = {name for name, task in self.report().items() if task["state"] == "Ready"}
        self.assertEqual(again, {"finder-cache", "dns-cache"})

    def test_refusals_and_signals_change_nothing(self):
        # Only the word itself, typed on one line and ended by Return.
        for reply in (b"\r", b"y\r", b"\x1b", b"YES\r", b"yes \r", b"yes\x7f\r", b"yes\x04\r", b"yes\x1b[A------------------------------\r",
                      b"\x1byes-----------------------------\r", b"x" * 40 + b"yes\r", b"no\ryes\r", b"yes\x03\r"):
            view = self.open()
            view.expect(ASK, reply)
            # A reply that counts leads to the question about administrator access.
            self.assertEqual(view.first("Optimization cancelled", "skip: "), "Optimization cancelled", reply)
            self.assertEqual(view.finish(), 130 if 3 in reply else 0)
            self.assertEqual(view.states[-1], "idle")
        view = self.open()
        view.expect("Finder Cache Refresh").signal(signal.SIGTERM)
        self.assertEqual(view.finish(), 143)
        self.assertEqual(view.states[-1], "idle")
        self.assertEqual(self.writes(), [])
        self.assertFalse((self.home / "state").exists())

    def test_a_task_can_be_excluded_by_name(self):
        view = Session(self, self.env, BINARY, "clean", "--exclusions")
        view.expect("Enter save", b"/Finder Cache\r").expect("Finder Cache Refresh")
        os.write(view.fd, b" ")
        view.expect("●")
        os.write(view.fd, b"\r")
        self.assertEqual(view.finish(), 0)
        self.assertEqual(self.report()["finder-cache"]["note"], "excluded by you")


if __name__ == "__main__":
    unittest.main()
