"""Optimize against stand-in system programs. Nothing here can reach the host's settings."""
import json
import os
import signal
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing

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
        self.assertEqual(ready, {"finder-cache", "app-state", "dns-cache", "databases", "ds-store", "legacy-overrides"})
        self.assertEqual((tasks["quarantine"]["state"], tasks["quarantine"]["work"]), ("Skipped", []))
        self.assertEqual(tasks["preferences"]["state"], "Attention")
        self.assertIn("com.example.broken.plist", str(tasks["preferences"]["detail"]))
        self.assertIn("/nowhere/tool", str(tasks["launch-agents"]["detail"]))
        self.assertEqual(tasks["periodic"]["state"], "Unavailable")
        view = self.open("--dry-run")
        self.assertEqual(view.finish(), 0)
        self.assertIn("Would apply 6 optimizations", view.text)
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
        self.assertIn("Applied 4 optimizations", view.text)
        self.assertEqual(view.states, ["working", "blocked:kind=permission", "working", "blocked:kind=permission",
                                       "blocked:kind=auth", "working", "done"])
        self.assertIn("Requested 2, macOS does not report the result", view.text)
        self.assertFalse(states.exists())
        self.assertLess(self.history.stat().st_size, size)
        with closing(sqlite3.connect(self.history)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM h").fetchone(), (800,))
        with closing(sqlite3.connect(self.quarantine)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM LSQuarantineEvent").fetchone(), (2,))
        self.assertEqual(self.mac.calls("sudo")[-1], "sudo -k")
        rows = self.journal()
        self.assertEqual(len(rows), 6)
        self.assertEqual({row["state"] for row in rows.values()}, {"applied", "deleted", "requested"})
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
        self.assertEqual(view.finish(), 2)
        self.assertIn("no administrator access", view.text)
        self.assertIn("Applied 1 optimization\n", view.text)
        self.assertEqual(self.journal()["Optimize · Network Cache Refresh"]["state"], "skipped")
        self.assertFalse(any("flushcache" in call or "sudo -v" == call for call in self.writes()))

    def test_change_after_review_is_skipped(self):
        self.seed()
        view = self.open()
        view.expect(ASK)
        with closing(sqlite3.connect(self.history)) as db, db:
            db.execute("DELETE FROM h WHERE rowid % 2 = 0")
        size = self.history.stat().st_size
        self.mac.tool("usr/sbin/scutil", 'echo "* (Connected)  Office VPN"')
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 2)
        self.assertIn("Skipped, changed since the check", view.text)
        self.assertIn("Skipped, a VPN is connected", view.text)
        self.assertEqual(self.history.stat().st_size, size)
        self.assertEqual({self.journal()[f"Optimize · {name}"]["state"] for name in ("Database Optimization", "Network Cache Refresh")}, {"skipped"})
        self.assertFalse(any("flushcache" in call for call in self.writes()))

    def test_a_refused_or_forgotten_change_is_a_failure(self):
        self.mac.tool("usr/bin/qlmanage", "exit 1")
        # Accepts the write and keeps nothing.
        self.mac.tool("usr/bin/defaults", '[ "$1" = write ] && exit 0\nexit 1')
        # Ends without an answer, as after a time limit.
        self.mac.tool("usr/bin/dscacheutil", '[ "$1" = -q ] && echo "ip_address: 192.0.2.1" && exit 0\nexit 1')
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 1)
        self.assertEqual(view.states[-1], "error")
        self.assertIn("Failed, step 1 of 2 failed and may have changed something", view.text)
        self.assertIn("Failed, macOS did not keep the change", view.text)
        self.assertNotIn("refreshed", view.text)
        self.assertIn("Nothing was changed" if "Applied 0" not in view.text else "Applied 0", view.text)
        self.assertEqual({row["state"] for row in self.journal().values()}, {"partial"})

    def test_rules_cover_every_file_a_task_may_change(self):
        self.seed()
        (self.home / "Library/Caches").mkdir(parents=True, exist_ok=True)
        os.chmod(self.home, 0o600 | 0o100)
        os.chmod(self.home / "Library", 0o500)
        self.addCleanup(os.chmod, self.home / "Library", 0o700)
        self.assertEqual(self.report()["permissions"]["state"], "Ready")
        os.chmod(self.home / "Library", 0o700)
        for folder in ("Library/Preferences", "Library/Safari"):
            subprocess.run([BINARY, "protect", self.home / folder], env=self.env, check=True, capture_output=True)
        (self.home / "cache-folder/com.apple.QuickLook.thumbnailcache").mkdir(parents=True)
        subprocess.run([BINARY, "protect", self.home / "cache-folder"], env=self.env, check=True, capture_output=True)
        os.chmod(self.home / "Library", 0o500)
        tasks = self.report()
        os.chmod(self.home / "Library", 0o700)
        self.assertEqual({name: tasks[name]["note"] for name in ("ds-store", "legacy-overrides", "finder-cache", "permissions")},
                         {"ds-store": "protected", "legacy-overrides": "protected", "finder-cache": "protected", "permissions": "protected"})
        self.assertEqual(tasks["databases"]["note"], "1 protected or excluded")
        self.assertEqual({name for name, task in tasks.items() if task["state"] == "Ready"}, {"app-state", "dns-cache"})

    def test_rules_added_while_waiting_stop_each_task(self):
        states = self.seed()
        size = self.history.stat().st_size
        view = self.open()
        view.expect(ASK)
        subprocess.run([BINARY, "protect", self.history.parent], env=self.env, check=True, capture_output=True)
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b"\r").expect("Password:")
        path = self.home / ".config/drift/rules.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "excluded": ["app-state", "legacy-overrides", "Library/Preferences/com.apple.desktopservices.plist"]}))
        os.write(view.fd, b"ok\r")
        self.assertEqual(view.finish(), 2)
        self.assertTrue(states.exists())
        self.assertEqual(self.history.stat().st_size, size)
        self.assertFalse(any(call.startswith("defaults write") or call.startswith("defaults delete") for call in self.mac.calls()))
        self.assertEqual({name.split(" · ")[1]: row["state"] for name, row in self.journal().items()},
                         {"Finder Cache Refresh": "requested", "Network Cache Refresh": "requested", "App State Cleanup": "skipped",
                          "Database Optimization": "skipped", "Prevent Finder .DS_Store": "skipped", "Legacy Overrides": "skipped"})

    def test_a_half_removed_window_state_is_a_failure(self):
        states = self.seed()
        for name in ("kept", "zlast"):
            self.mac.file(states.relative_to(self.home) / name, 9000, 60)
        subprocess.run(["/bin/chmod", "+a", "everyone deny delete", states / "zlast"], check=True)
        self.addCleanup(subprocess.run, ["/bin/chmod", "-N", states / "zlast"])
        self.mac.age(states, 60)
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b" ")
        self.assertEqual(view.finish(), 1)
        self.assertEqual([path.name for path in states.iterdir()], ["zlast"])
        self.assertEqual(self.journal()["App caches · saved-app-states"]["state"], "partial")
        self.assertIn("Failed, Removed 0 window states", view.text)
        self.assertIn("1 partly", view.text)
        self.assertNotIn("changed since the check", view.text)

    def test_network_repair_and_unlisted_deletions_are_left_to_the_user(self):
        self.seed()
        self.mac.tool("usr/bin/dscacheutil", '[ "$1" = -q ] && exit 0\nexit 0')
        self.mac.tool("usr/sbin/periodic", "exit 0")
        tasks = self.report()
        self.assertEqual((tasks["network-stack"]["state"], tasks["network-stack"]["work"]), ("Attention", []))
        self.assertEqual((tasks["periodic"]["state"], tasks["periodic"]["work"]), ("Skipped", []))
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 0)
        self.assertFalse(any("flush" in call and "route" in call or call.startswith(("arp", "periodic")) for call in self.mac.calls()))
        with closing(sqlite3.connect(self.quarantine)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM LSQuarantineEvent").fetchone(), (2,))

    def test_a_task_can_be_excluded_by_name(self):
        view = Session(self, self.env, BINARY, "clean", "--exclusions")
        view.expect("Enter save", b"/Finder Cache\r").expect("Finder Cache Refresh")
        os.write(view.fd, b" ")
        view.expect("●")
        os.write(view.fd, b"\r")
        self.assertEqual(view.finish(), 0)
        self.assertEqual(self.report()["finder-cache"]["note"], "excluded by you")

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
