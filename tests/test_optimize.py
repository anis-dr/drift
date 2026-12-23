"""Optimize against stand-in system programs. Nothing here can reach the host's settings."""
import json
import os
import signal
import sqlite3
import subprocess
import tempfile
import unittest

from machine import Machine, Session
from test_cli import BINARY

ASK = "to cancel: "
AGENT = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>x</string><key>ProgramArguments</key><array><string>/nowhere/tool</string></array></dict></plist>"""


class Optimize(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.mac.maintenance()
        self.home = self.mac.home
        self.env = self.mac.environment()

    def report(self, status=0):
        run = subprocess.run([BINARY, "optimize", "--json"], env=self.env, text=True, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, status, run)
        self.assertNotIn("\x1b", run.stdout)
        return {task["id"]: task for task in json.loads(run.stdout)["tasks"]}

    def open(self, *args):
        return Session(self, self.env, BINARY, "optimize", *args)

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
        self.quarantine = self.mac.database("Library/Preferences/com.apple.LaunchServices.QuarantineEventsV2",
                                            "CREATE TABLE LSQuarantineEvent(a); INSERT INTO LSQuarantineEvent VALUES(1),(2);")
        self.history = self.mac.database("Library/Safari/History.db", """CREATE TABLE h(a);
            WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<4000) INSERT INTO h SELECT hex(randomblob(100)) FROM c;
            DELETE FROM h WHERE rowid % 5 > 0;""")
        return path

    def test_checks_report_without_changing(self):
        states = self.seed()
        damaged = self.mac.file("Library/Preferences/com.example.broken.plist", 60)
        agents = self.home / "Library/LaunchAgents"
        agents.mkdir()
        (agents / "gone.plist").write_text(AGENT)
        tasks = self.report()
        self.assertEqual(len(tasks), 18)
        ready = {name for name, task in tasks.items() if task["state"] == "Ready"}
        self.assertEqual(ready, {"finder-cache", "app-state", "dns-cache", "databases", "ds-store", "legacy-overrides", "quarantine"})
        self.assertEqual(tasks["preferences"]["state"], "Attention")
        self.assertIn("com.example.broken.plist", str(tasks["preferences"]["detail"]))
        self.assertIn("/nowhere/tool", str(tasks["launch-agents"]["detail"]))
        self.assertEqual(tasks["periodic"]["state"], "Unavailable")
        view = self.open("--dry-run")
        self.assertEqual(view.finish(), 0)
        self.assertIn("Would apply 7 optimizations", view.text)
        self.assertEqual(view.states, ["working", "done"])
        piped = subprocess.run([BINARY, "optimize"], env=self.env, text=True, capture_output=True, timeout=30)
        self.assertIn("no changes made", piped.stdout)
        self.assertNotIn("\x1b", piped.stdout)
        self.assertEqual(self.writes(), [])
        self.assertTrue(states.exists() and damaged.exists())
        self.assertFalse((self.home / "state").exists())

    def test_apply_verifies_records_and_withdraws_access(self):
        states = self.seed()
        size = self.history.stat().st_size
        view = self.open()
        view.expect("Performance diagnosis").expect("Finder Cache Refresh").expect(ASK)
        self.assertEqual(self.writes(), [])
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 0)
        self.assertIn("Applied 7 optimizations", view.text)
        self.assertEqual(view.states, ["working", "blocked:kind=permission", "working", "blocked:kind=permission",
                                       "blocked:kind=auth", "working", "done"])
        self.assertFalse(states.exists())
        self.assertLess(self.history.stat().st_size, size)
        with sqlite3.connect(self.history) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM h").fetchone(), (800,))
        with sqlite3.connect(self.quarantine) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM LSQuarantineEvent").fetchone(), (0,))
        self.assertEqual(self.mac.calls("sudo")[-1], "sudo -k")
        rows = self.journal()
        self.assertEqual(len(rows), 7)
        self.assertEqual({row["state"] for row in rows.values()}, {"applied", "deleted"})
        again = {name for name, task in self.report().items() if task["state"] == "Ready"}
        self.assertEqual(again, {"finder-cache", "dns-cache"})

    def test_refusals_and_signals_change_nothing(self):
        for reply in (b"\r", b"y\r", b"\x1b"):
            view = self.open()
            view.expect(ASK, reply)
            self.assertEqual(view.finish(), 0)
            self.assertEqual(view.states[-1], "idle")
        view = self.open()
        view.expect("Finder Cache Refresh").signal(signal.SIGTERM)
        self.assertEqual(view.finish(), 143)
        self.assertEqual(view.states[-1], "idle")
        self.assertEqual(self.writes(), [])
        self.assertFalse((self.home / "state").exists())

    def test_without_administrator_access_the_rest_still_runs(self):
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b" ")
        self.assertEqual(view.finish(), 0)
        self.assertIn("no administrator access", view.text)
        self.assertIn("Applied 2 optimizations", view.text)
        self.assertFalse(any("flushcache" in call or "sudo -v" == call for call in self.writes()))

    def test_change_after_review_is_skipped(self):
        self.seed()
        view = self.open()
        view.expect(ASK)
        with sqlite3.connect(self.quarantine) as db:
            db.execute("INSERT INTO LSQuarantineEvent VALUES(3)")
        self.mac.tool("usr/sbin/scutil", 'echo "* (Connected)  Office VPN"')
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 0)
        self.assertIn("Skipped, changed since the check", view.text)
        self.assertIn("Skipped, a VPN is connected", view.text)
        with sqlite3.connect(self.quarantine) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM LSQuarantineEvent").fetchone(), (3,))
        self.assertFalse(any("flushcache" in call for call in self.writes()))

    def test_a_refused_or_forgotten_change_is_a_failure(self):
        self.mac.tool("usr/bin/qlmanage", "exit 1")
        # Accepts the write and keeps nothing.
        self.mac.tool("usr/bin/defaults", '[ "$1" = write ] && exit 0\nexit 1')
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b" ")
        self.assertEqual(view.finish(), 1)
        self.assertEqual(view.states[-1], "error")
        self.assertIn("Failed, macOS refused step 1 of 2", view.text)
        self.assertIn("Failed, macOS did not keep the change", view.text)
        self.assertEqual({row["state"] for row in self.journal().values()}, {"failed", "partial"})

    def test_uncertain_or_unsafe_state_is_never_ready(self):
        self.seed()
        self.mac.tool("usr/bin/pgrep", '[ "$2" = Safari ]')
        self.mac.tool("sbin/route", 'echo "  interface: utun4"')
        tasks = self.report()
        self.assertEqual(tasks["databases"]["note"], "close Safari first")
        self.assertEqual({tasks[name]["state"] for name in ("databases", "dns-cache", "network-stack")}, {"Skipped"})
        self.mac.tool("usr/sbin/scutil", "exit 1")
        self.assertIn("could not rule out", self.report()["dns-cache"]["note"])
        self.mac.tool("usr/bin/pgrep", "exit 1")
        held = sqlite3.connect(self.history)
        self.addCleanup(held.close)
        held.execute("SELECT COUNT(*) FROM h").fetchone()
        self.assertEqual(self.report()["databases"]["note"], "1 in use")
        (self.home / ".sqliterc").write_text(f".shell touch {self.home}/ran\n")
        self.report()
        self.assertFalse((self.home / "ran").exists())


if __name__ == "__main__":
    unittest.main()
