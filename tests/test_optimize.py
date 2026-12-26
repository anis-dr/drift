"""Optimize against stand-in system programs. Nothing here can reach the host's settings."""
import errno
import json
import os
import re
import signal
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing

from machine import Machine, Session
from pool import mine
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
        self.assertEqual(ready, {"finder-cache", "dns-cache", "ds-store", "legacy-overrides"})
        for name in ("app-state", "databases"):
            self.assertEqual((tasks[name]["state"], tasks[name]["work"]), ("Skipped", []))
            self.assertIn("left in place", tasks[name]["note"])
        self.assertIn("History.db", str(tasks["databases"]["detail"]))
        self.assertEqual((tasks["quarantine"]["state"], tasks["quarantine"]["work"]), ("Skipped", []))
        self.assertEqual(tasks["preferences"]["state"], "Attention")
        self.assertIn("com.example.broken.plist", str(tasks["preferences"]["detail"]))
        self.assertIn("/nowhere/tool", str(tasks["launch-agents"]["detail"]))
        self.assertEqual(tasks["periodic"]["state"], "Unavailable")
        view = self.open("--dry-run")
        self.assertEqual(view.finish(), 0)
        self.assertIn("Would apply 4 optimizations", view.text)
        self.assertEqual(view.states, ["working", "done"])
        piped = subprocess.run([BINARY, "optimize"], env=self.env, text=True, capture_output=True, timeout=30)
        self.assertIn("no changes made", piped.stdout)
        self.assertNotIn("\x1b", piped.stdout)
        self.assertEqual(self.writes(), [])
        self.assertTrue(states.exists() and damaged.exists())
        self.assertFalse((self.home / "state").exists())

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
        (self.home / "defaults/-g.NSAppSleepDisabled").write_text("1\n")
        self.mac.tool("usr/sbin/scutil", 'echo "* (Connected)  Office VPN"')
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 2)
        self.assertIn("Skipped, changed since the check", view.text)
        self.assertIn("Skipped, a VPN is connected", view.text)
        self.assertEqual({self.journal()[f"Optimize · {name}"]["state"] for name in ("Legacy Overrides", "Network Cache Refresh")}, {"skipped"})
        self.assertFalse(any("flushcache" in call or call.startswith("defaults delete") for call in self.mac.calls()))

    def test_evidence_lost_after_review_is_reported_as_unknown(self):
        view = self.open()
        view.expect(ASK)
        self.mac.tool("usr/sbin/scutil", "exit 1")
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 2)
        self.assertIn("could not rule out an active VPN", view.text)
        self.assertIn("Some checks could not finish.", view.text)
        self.assertFalse(any("flushcache" in call for call in self.mac.calls()))

    def test_a_refused_or_forgotten_change_is_a_failure(self):
        self.mac.tool("usr/bin/qlmanage", "exit 1")
        # Accepts the write and keeps nothing.
        self.mac.tool("usr/bin/defaults", '[ "$1" = write ] && exit 0\necho "$3 does not exist"\nexit 1')
        # Ends without an answer, as after a time limit.
        self.mac.tool("usr/bin/dscacheutil", '[ "$1" = -q ] && echo "ip_address: 192.0.2.1" && exit 0\nexit 1')
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 1)
        self.assertEqual(view.states[-1], "error")
        self.assertIn("Incomplete, step 1 of 2 failed and may have changed something", view.text)
        self.assertIn("Incomplete, macOS did not keep the change", view.text)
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
        self.assertEqual({name for name, task in tasks.items() if task["state"] == "Ready"}, {"dns-cache"})

    def test_rules_added_while_waiting_stop_each_task(self):
        self.seed()
        view = self.open()
        view.expect(ASK)
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b"\r").expect("Password:")
        path = self.home / ".config/drift/rules.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        # One rule by name and one in another case.
        path.write_text(json.dumps({"protected": [], "locations": [], "excluded": ["task:legacy-overrides", "path:library/preferences/COM.apple.desktopservices.plist"]}))
        os.write(view.fd, b"ok\r")
        self.assertEqual(view.finish(), 2)
        self.assertFalse(any(call.startswith("defaults write") or call.startswith("defaults delete") for call in self.mac.calls()))
        self.assertEqual({name.split(" · ")[1]: row["state"] for name, row in self.journal().items()},
                         {"Finder Cache Refresh": "requested", "Network Cache Refresh": "requested",
                          "Prevent Finder .DS_Store": "skipped", "Legacy Overrides": "skipped"})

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

    def test_a_job_and_a_task_with_similar_names_stay_apart(self):
        rules = self.home / ".config/drift/rules.json"
        rules.parent.mkdir(parents=True)
        os.chmod(self.home, 0o600 | 0o100)
        (self.home / "Library").mkdir(mode=0o500)
        self.addCleanup(os.chmod, self.home / "Library", 0o700)
        # Neither names a folder, so neither stops the repair of the home folder.
        rules.write_text(json.dumps({"excluded": ["job:npm-cache", "job:vlc-cache", "task:databases"]}))
        saved = json.loads(subprocess.run([BINARY, "clean", "--exclusions", "--json"], env=self.env, text=True, capture_output=True, check=True).stdout)
        self.assertEqual(saved, ["job:npm-cache", "job:vlc-cache", "task:databases"])
        tasks = self.report()
        self.assertEqual(tasks["databases"]["note"], "excluded by you")
        self.assertIn(tasks["permissions"]["state"], ("Ready", "Skipped"))

    def test_rules_that_break_during_a_run_stop_the_rest(self):
        self.seed()
        (self.home / "defaults/-g.NSAppSleepDisabled").write_text("1\n")
        rules = self.home / ".config/drift/rules.json"
        rules.parent.mkdir(parents=True)
        broken = json.dumps({"excluded": ["legacy-overrides"]})
        # The first change that Drift makes to the overrides breaks the rules.
        tool = self.mac.root / "usr/bin/defaults"
        self.mac.tool("usr/bin/defaults", tool.read_text().split("\n", 2)[2].replace(' delete) rm "$file";;', f""" delete) rm "$file"; echo '{broken}' > "{rules}";;"""))
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 1, view.text)
        self.assertIn("stopped after 1 of 2 steps, 1 saved exclusion is not valid", view.text)
        self.assertEqual(sum(call.startswith("defaults delete") for call in self.mac.calls()), 1)
        self.assertEqual(self.journal()["Optimize \u00b7 Legacy Overrides"]["state"], "partial")
        self.assertEqual(rules.read_text().strip(), broken)
        # Rules that are already broken leave nothing to start with.
        calls = len(self.writes())
        run = subprocess.run([BINARY, "optimize", "--json"], env=self.env, text=True, capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout), (1, ""), run)
        self.assertIn('"legacy-overrides"', run.stderr)
        rules.unlink()
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b"\r").expect("Password:")
        rules.write_text(broken)
        os.write(view.fd, b"ok\r")
        self.assertEqual(view.finish(), 2, view.text)
        self.assertIn("Nothing was changed", view.text)
        self.assertEqual([call for call in self.writes()[calls:] if not call.startswith("sudo")], [])

    def test_a_lock_or_a_record_that_fails_stops_the_rest(self):
        """Four tasks with an intent and a result each. What ran is reported,
        also when its receipt stays behind."""
        from edges import Edges, rule
        names = ("Finder Cache Refresh", "Network Cache Refresh", "Prevent Finder .DS_Store", "Legacy Overrides")
        ends = ("requested", "requested", "applied", "applied")
        cases = [("Could not save", rule("replace", "activity.json", number, "refuse", errno.ENOSPC), number // 2, number % 2 == 0) for number in range(1, 9)]
        cases += [("Could not lock", rule("lock", name, number, "refuse", errno.ENOLCK), number - 1, False) for name in ("activity.lock", "operations.lock") for number in (1, 4)]
        for said, how, ran, behind in mine(cases):
            with self.subTest(how=how):
                self.setUp()
                self.seed()
                (self.home / "defaults/-g.NSAppSleepDisabled").write_text("1\n")
                edges = Edges(self, self.env, how)
                view = Session(self, edges.env, BINARY, "optimize")
                view.expect(ASK, b"yes\r").expect("skip: ", b"\r").expect("Password:", b"ok\r")
                self.assertEqual((view.finish(), edges.applied()), (1, ["refuse"]), view.text)
                end = " ".join(view.text.split("=" * 70)[1].split())
                self.assertIn("Optimization stopped", end)
                self.assertRegex(end, rf"{said} {re.escape(str(self.home))}/\S+: (No space left on device|No locks available)\.")
                self.assertEqual("Receipts may show an earlier state." in end, behind, end)
                self.assertIn(f"Applied {max(0, ran - 2)} ", end)
                self.assertEqual(f"Requested {min(ran, 2)}," in end, ran > 0, end)
                # What the receipts say is one step behind, and never ahead.
                states = list(ends[:ran])
                if behind:
                    states[-1] = "unknown"
                journal = self.journal() if (self.home / "state/activity.json").exists() else {}
                self.assertEqual([journal[f"Optimize \u00b7 {name}"]["state"] for name in names[:len(journal)]], states)
                ran_tools = " ".join(self.writes())
                self.assertEqual(["qlmanage" in ran_tools, "dscacheutil -flush" in ran_tools, "defaults write" in ran_tools, "defaults delete" in ran_tools],
                                 [number < ran for number in range(4)], ran_tools)

    def test_uncertain_or_unsafe_state_is_never_ready(self):
        self.seed()
        self.mac.tool("sbin/route", 'echo "  interface: utun4"')
        tasks = self.report()
        self.assertEqual({tasks[name]["state"] for name in ("dns-cache", "network-stack")}, {"Skipped"})
        self.mac.tool("usr/sbin/scutil", "exit 1")
        tasks = self.report(2)
        self.assertEqual(tasks["dns-cache"]["state"], "Unknown")
        self.assertIn("could not rule out", tasks["dns-cache"]["note"])
        self.mac.maintenance()
        # defaults failed for a reason of its own, so nothing says "not set".
        self.mac.tool("usr/bin/defaults", 'echo "Could not read domain" >&2; exit 1')
        tasks = self.report(2)
        self.assertEqual({tasks[name]["state"] for name in ("ds-store", "legacy-overrides")}, {"Unknown"})
        (self.home / ".sqliterc").write_text(f".shell touch {self.home}/ran\n")
        self.report(2)
        self.assertFalse((self.home / "ran").exists())

    def test_folders_that_cannot_be_read_are_never_healthy(self):
        self.seed()
        folders = {"Library/Preferences": "preferences", "Library/Saved Application State": "app-state", "Library/Safari": "databases",
                   "Library/Mail": "databases", "Library/LaunchAgents": "launch-agents", "Library/Application Support/com.apple.sharedfilelist": "shared-lists"}
        for folder, task in folders.items():
            path = self.home / folder
            path.mkdir(parents=True, exist_ok=True)
            path.chmod(0)
            self.addCleanup(path.chmod, 0o700)
            row = self.report(2)[task]
            path.chmod(0o700)
            self.assertTrue(row["partial"], (folder, row))
            self.assertNotEqual(row["state"], "Unchanged")
            self.assertIn("read", row["note"])
        # One damaged header is not a compact database.
        self.history.write_bytes(b"not a database" * 100)
        self.assertEqual(self.report(2)["databases"]["state"], "Unknown")


if __name__ == "__main__":
    unittest.main()
