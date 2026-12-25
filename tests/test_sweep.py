"""Clean on a disposable Mac: streaming review, one consent, live checks and receipts."""
import json
import os
import signal
import stat
import subprocess
import tempfile
import time
import unittest

from machine import READY, Machine, Session
from pool import mine
from test_cli import BINARY

# One listed job whose program is not running on a test machine.
CACHE = "Library/Caches/lima/download/by-url-sha256"
JOB = "Lima download cache"


class Sweep(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.home = self.mac.home
        self.state = self.home / "state"
        self.env = self.mac.environment()
        self.reports = self.mac.root / "Library/Logs/DiagnosticReports"

    def cli(self, *args, status=0):
        run = subprocess.run([BINARY, *args], env=self.env, text=True, capture_output=True, timeout=30, cwd=self.home)
        if status is not None:
            self.assertEqual(run.returncode, status, run)
        return run.stdout

    def open(self, *args, **size):
        return Session(self, self.env, BINARY, *(args or ("clean",)), **size)

    def journal(self):
        return json.loads((self.state / "activity.json").read_text())

    def evidence(self, view):
        """What a failed run needs to show why it ended as it did."""
        return "\n".join((view.text, json.dumps(self.journal(), indent=1), *self.mac.calls()))

    def caches(self):
        return [self.mac.file(f"{CACHE}/{name}/data", 20000) for name in ("one", "two")]

    def test_review_consent_and_honest_summary(self):
        kept = [self.mac.file("Documents/only-copy.txt"), self.mac.file("Downloads/setup.dmg"),
                self.mac.file("Library/Application Support/Google/Chrome/Default/Cookies"),
                self.mac.file("Library/Caches/com.apple.example/data", days=400), self.mac.file(f"{CACHE}/busy/now", days=0)]
        caches = self.caches()
        view = self.open()
        view.expect("Clean Your Mac").expect("Free space:").expect("Protections:")
        view.expect("Virtualization").expect(JOB).choose()
        self.assertEqual(view.finish(), 0)
        for path in caches:
            self.assertFalse(path.exists() or path.parent.exists())
        for path in kept:
            self.assertTrue(path.exists())
        self.assertIn("Cleanup complete", view.text)
        self.assertRegex(view.text, r"Removed: [\d.]+KB · 2 items")
        self.assertRegex(view.text, r"Free space: [\d.]+[GT]B \([+-][\d.]+[KMG]?B measured\)")
        self.assertEqual(view.states, ["working", "blocked:kind=permission", "working", "done"])
        row, = self.journal()
        self.assertEqual((row["category"], row["state"], row["reviewed_entries"], row["completed_entries"]), ("cache", "deleted", 2, 2))
        # The result stays on the main screen.
        self.assertNotIn(b"?1049", view.raw)

    def test_every_refusal_changes_nothing(self):
        paths = self.caches()
        for reply in mine((b"\x1b", b"q", b"\x04", b"yes\rq", b"yes\x1b", b"\r\r\x04")):
            view = self.open()
            view.ask().send(reply)
            self.assertEqual(view.finish(), 0)
            self.assertIn("Nothing was removed", view.text)
            self.assertEqual(view.states[-1], "idle")
        for number in mine((signal.SIGINT, signal.SIGTERM, signal.SIGHUP)):
            view = self.open()
            view.ask().signal(number)
            self.assertEqual(view.finish(), 128 + number)
            self.assertEqual(view.states[-1], "idle")
        view = self.open()
        view.choose("Cancel")
        self.assertEqual(view.finish(), 0)
        # The terminal goes away while the question is open.
        view = self.open()
        view.ask()
        os.close(view.fd)
        view.fd = None
        end = time.monotonic() + 10
        while not (ended := os.waitpid(view.pid, os.WNOHANG))[0] and time.monotonic() < end:
            time.sleep(.02)
        self.assertEqual(ended[0], view.pid)
        view.code = 0
        for path in paths:
            self.assertTrue(path.exists())
        self.assertFalse(self.state.exists())

    def test_plain_output_and_json_never_change_or_escape(self):
        paths = self.caches()
        self.mac.file("machine/Library/Logs/DiagnosticReports/app.ips", 4000)
        plain, dry = self.cli("clean"), self.cli("clean", "--dry-run")
        for text in (plain, dry):
            self.assertIn(JOB, text)
            self.assertIn("no changes made", text)
            self.assertNotIn("\x1b", text)
        raw = self.cli("clean", "--json")
        self.assertNotIn("\x1b", raw)
        report = json.loads(raw)
        self.assertTrue(report["read_only"] and report["complete"])
        self.assertEqual({row["relative"] for row in report["entries"] if row["eligible"]},
                         {f"{CACHE}/one", f"{CACHE}/two", str(self.reports / "app.ips")})
        self.assertEqual([row["job"] for row in report["entries"] if row["kind"] == "system"], ["system-crash-reports"])
        view = self.open("clean", "--dry-run")
        self.assertEqual(view.finish(), 0)
        self.assertEqual(view.states, ["working", "done"])
        for path in paths:
            self.assertTrue(path.exists())
        self.assertEqual(self.mac.calls("sudo"), [])
        self.assertFalse(self.state.exists())

    def test_links_and_clones_never_reach_other_data(self):
        precious = self.mac.file("Documents/precious.txt", 100)
        folder = self.home / CACHE / "links"
        folder.mkdir(parents=True)
        os.link(precious, folder / "hard")
        (folder / "soft").symlink_to(self.home / "Documents")
        self.mac.file("Documents/original", 70000)
        subprocess.run(["/bin/cp", "-c", self.home / "Documents/original", folder / "clone"], check=True)
        (self.home / CACHE / "elsewhere").symlink_to(self.home / "Documents")
        for path in (folder / "soft", folder / "clone", folder, self.home / CACHE / "elsewhere"):
            self.mac.age(path, 40)
        self.mac.age(precious, 40)
        before = {path.name: path.read_bytes() for path in (self.home / "Documents").iterdir()}
        view = self.open()
        view.choose()
        view.finish()
        self.assertFalse(folder.exists())
        self.assertEqual({path.name: path.read_bytes() for path in (self.home / "Documents").iterdir()}, before)

    def test_change_after_review_and_open_files_are_kept(self):
        changed, held = self.caches()
        view = self.open()
        view.ask()
        late = changed.with_name("late")
        late.write_text("arrived after the review")
        with held.open("rb"):
            view.choose()
            self.assertEqual(view.finish(), 2)
        self.assertTrue(changed.exists() and late.exists() and held.exists())
        self.assertIn("Kept: 2 items", view.text)
        row = self.journal()[-1]
        self.assertEqual((row["state"], row["completed_entries"], row["kept"], row["failed"]), ("kept", 0, 2, 0))

    def test_protection_added_while_the_question_is_open(self):
        first, second = self.caches()
        view = self.open()
        view.ask()
        self.cli("protect", first.parent)
        view.choose()
        self.assertEqual(view.finish(), 2)
        self.assertTrue(first.exists())
        self.assertFalse(second.exists())
        self.assertEqual(self.journal()[-1]["state"], "partial")

    def test_cancel_during_removal_stops_and_records(self):
        for number in range(12):
            for item in range(400):
                path = self.home / CACHE / f"many{number}/{item}"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"cache")
                self.mac.age(path, 40)
        view = self.open()
        view.choose()
        deadline = time.monotonic() + 10
        root = self.home / CACHE
        while sum(len(files) for _, _, files in os.walk(root)) == 4800 and time.monotonic() < deadline:
            pass
        view.signal(signal.SIGINT)
        self.assertEqual(view.finish(), 130)
        self.assertIn("Cleanup interrupted", view.text)
        self.assertEqual(view.states[-1], "idle")
        self.assertEqual(self.journal()[-1]["state"], "partial")
        self.assertRegex(view.text, r"Removed: .* items?(, \d+ partly)?")
        self.assertGreater(sum(len(files) for _, _, files in os.walk(root)), 0)
        self.assertEqual(list(root.rglob("Drift-review-*")), [])

    def test_administrator_prompt_only_after_consent(self):
        report = self.mac.file("machine/Library/Logs/DiagnosticReports/app.ips", 4000)
        fresh = self.mac.file("machine/Library/Logs/DiagnosticReports/new.ips", 4000, days=0)
        live = self.mac.file("machine/private/var/log/system.log", 4000)
        view = self.open()
        view.ask()
        self.assertEqual((view.choice, self.mac.calls("sudo")), ("Cancel", []))
        view.choose("Clean system files").expect("Password:", b"wrong\r")
        self.assertEqual(view.finish(), 2)
        self.assertIn("System files skipped: 1 item, no administrator access", view.text)
        self.assertIn("Nothing was removed", view.text)
        row, = self.journal()
        self.assertEqual((row["category"], row["state"], row["completed_entries"]), ("system", "skipped", 0))
        self.assertIn("no administrator access", row["reason"])
        self.assertTrue(report.exists())
        # A wrong password leaves the user's own files as the only scope.
        cache = self.caches()[0]
        view = self.open()
        view.choose("Include system files").expect("Password:", b"wrong\r")
        self.assertEqual(view.finish(), 2)
        self.assertRegex(view.text, r"Removed: .* \u00b7 2 items\nSystem files skipped: 1 item, no administrator access")
        self.assertNotIn("Kept:", view.text)
        self.assertTrue(report.exists())
        self.assertFalse(cache.exists())
        view = self.open()
        view.choose("Clean system files").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 0)
        # No second question stands before macOS asks.
        self.assertEqual(view.states, ["working", "blocked:kind=permission", "working", "blocked:kind=auth", "working", "done"])
        self.assertNotIn("skip", view.text)
        self.assertFalse(report.exists())
        self.assertEqual((self.journal()[-1]["state"], self.journal()[-1]["items"]), ("deleted", [str(report)]))
        self.assertTrue(fresh.exists() and live.exists())
        self.assertFalse((self.home / "granted").exists())
        self.assertEqual(self.mac.calls("sudo")[-1], "sudo -k")

    def test_exclusions_persist_and_apply_everywhere(self):
        first, second = self.caches()
        view = self.open()
        view.choose("Customize cleanup").expect("Enter save", b"/sha256/one\r")
        time.sleep(.3)
        os.write(view.fd, b" ")
        time.sleep(.3)
        os.write(view.fd, b"\r")
        view.expect("New review").expect("removes 1 item").choose()
        self.assertEqual(view.finish(), 0)
        self.assertTrue(first.exists())
        self.assertFalse(second.exists())
        saved = json.loads(self.cli("clean", "--exclusions", "--json"))
        self.assertEqual(saved, [f"path:{CACHE}/one"])
        self.assertFalse(any(row["eligible"] for row in json.loads(self.cli("clean", "--json"))["entries"]))
        preview = json.loads(self.cli("clean", f"{CACHE}/one", "--kind", "cache", "--json"))
        self.assertFalse(preview["eligible"])

    def test_exact_path_needs_its_current_phrase(self):
        first, second = self.caches()
        target = f"{CACHE}/one"
        args = ("clean", target, "--kind", "cache")
        preview = json.loads(self.cli(*args, "--json"))
        self.assertTrue(preview["eligible"])
        self.cli(*args, "--apply", "--json", "--confirm", "yes", status=1)
        self.cli("clean", f"{CACHE}/two", "--kind", "cache", "--apply", "--json", "--confirm", preview["confirmation"], status=1)
        for wrong in ("Documents", "Library/Caches", "../x", f"{CACHE}/one/data", "Library/Caches/com.example.unlisted"):
            self.assertFalse(json.loads(self.cli("clean", wrong, "--kind", "cache", "--json", status=None) or '{"eligible":false}')["eligible"])
        self.assertTrue(first.exists() and second.exists())
        self.cli(*args, "--apply", "--json", "--confirm", preview["confirmation"])
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())

    def test_launcher_runs_clean_and_narrow_terminals_stay_readable(self):
        self.caches()
        view = Session(self, self.env, BINARY, rows=24, cols=80)
        view.expect("Q Quit", b"\r").expect("Clean Your Mac").choose("Cancel")
        self.assertEqual(view.finish(), 0)
        narrow = self.open(rows=16, cols=44)
        narrow.choose("Cancel")
        self.assertEqual(narrow.finish(), 0)
        self.assertIn("=" * 44 + "\n", narrow.text)
        self.assertNotIn("=" * 45, narrow.text)

    # Every case below reproduces a defect in which one destructive path
    # skipped a rule that the others obeyed.

    def crash(self, name="app.ips", days=40):
        return self.mac.file(f"machine/Library/Logs/DiagnosticReports/{name}", 4000, days)

    def exclude(self, view, name):
        view.choose("Customize cleanup").expect("Enter save", b"/" + name.encode() + b"\r")
        time.sleep(.4)
        os.write(view.fd, b" ")
        view.expect("●")
        os.write(view.fd, b"\r")

    def rules(self, **change):
        path = self.home / ".config/drift/rules.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        saved = json.loads(path.read_text()) if path.exists() else {"protected": [], "locations": []}
        path.write_text(json.dumps({**saved, **change}))

    def granted(self, view):
        label = "Clean system files" if "Clean system files" in view.ask().text else "Include system files"
        return view.choose(label).expect("Password:", b"ok\r")

    def test_excluding_the_only_system_job_ends_the_run(self):
        report = self.crash()
        view = Session(self, self.env, BINARY)
        view.expect("Q Quit", b"\r").expect("needs administrator access").expect("System crash reports")
        self.exclude(view, "System crash reports")
        self.assertEqual(view.finish(), 0)
        self.assertIn("Nothing left to remove", view.text)
        self.assertEqual(json.loads(self.cli("clean", "--exclusions", "--json")), ["job:system-crash-reports"])
        self.assertNotIn("Permanently removes", view.text)
        self.assertTrue(report.exists())
        self.assertEqual(self.mac.calls("sudo"), [])
        self.assertFalse(self.state.exists())

    def test_excluding_a_system_job_keeps_the_rest_of_the_plan(self):
        report, other = self.crash(), self.mac.file("machine/private/var/log/old.gz", 4000)
        caches = self.caches()
        view = self.open()
        self.exclude(view, "System crash reports")
        view.expect("New review").expect("3 items")
        self.assertEqual(self.granted(view).finish(), 0)
        self.assertTrue(report.exists())
        self.assertFalse(other.exists() or any(path.exists() for path in caches))
        self.assertFalse(any("-inum" in call and "app.ips" in call for call in self.mac.calls("sudo")))
        self.assertEqual({row["original"] for row in self.journal()}, {"System · rotated-system-logs", "Virtualization · lima-download-cache"})

    def test_rules_changed_while_waiting_reach_system_files(self):
        report, log = self.crash(), self.mac.file("machine/private/var/log/old.gz", 4000)
        view = self.open()
        view.ask()
        self.cli("protect", self.reports)
        view.choose("Clean system files").expect("Password:")
        self.rules(excluded=["job:rotated-system-logs"])
        os.write(view.fd, b"ok\r")
        self.assertEqual(view.finish(), 2)
        self.assertTrue(report.exists() and log.exists())
        self.assertEqual({row["state"] for row in self.journal()}, {"kept"})
        self.assertIn("protected", view.text)
        self.assertIn("excluded by you", view.text)
        self.assertFalse(any("find" in call for call in self.mac.calls("sudo")))
        self.assertFalse(any(row["eligible"] for row in json.loads(self.cli("clean", "--json"))["entries"]))

    def test_rules_that_break_late_stop_the_rest(self):
        """Broken at the question, in the list of exclusions, and while the
        first job runs. Nothing after that moment may go."""
        caches = self.caches()
        path = self.home / ".config/drift/rules.json"
        view = self.open()
        view.ask()
        self.rules(excluded=["lima-download-cache"])
        saved = path.read_bytes()
        view.choose()
        self.assertEqual(view.finish(), 1, view.text)
        for text in ("Cleanup interrupted", "Removed: 0B", "Not started: 2 items", '1 saved exclusion is not valid: "lima-download-cache"', "The rest was not started."):
            self.assertIn(text, view.text)
        self.assertEqual({row["state"] for row in self.journal()}, {"not attempted"})
        path.unlink()
        view = self.open()
        view.ask()
        path.write_bytes(saved)
        view.choose("Customize cleanup")
        self.assertEqual(view.finish(), 1, view.text)
        self.assertIn('"lima-download-cache"', view.text)
        self.assertEqual(path.read_bytes(), saved)
        path.unlink()
        # System files go first. The stand-in for lsof runs under the lock. It
        # breaks the rules and says that the only file is open, so that job
        # ends without a removal.
        report = self.crash()
        before = {item: item.read_bytes() for item in (report, *caches)}
        self.mac.tool("usr/sbin/lsof", f'cp "{self.home}/broken" "{path}"\nprintf "p1\\nf3\\nn%s\\n" "{report}"')
        (self.home / "broken").write_bytes(saved)
        view = self.open()
        code = self.granted(view).finish()
        seen = self.evidence(view)
        self.assertEqual(path.read_bytes() if path.exists() else None, saved, f"the rules never broke\n{seen}")
        self.assertEqual({item: item.read_bytes() for item in before if item.exists()}, before, seen)
        self.assertEqual(len(self.mac.calls("lsof")), 1, seen)
        self.assertEqual(self.mac.calls("find"), [], seen)
        self.assertEqual(code, 1, seen)
        for text in ("Cleanup interrupted", "Removed: 0B", "Kept: 1 item ", "Not started: 2 items", '"lima-download-cache"', "The rest was not started."):
            self.assertIn(text, view.text)
        first, rest = self.journal()[-2:]
        self.assertEqual((first["state"], first["kept"], rest["state"], rest["reviewed_entries"]), ("kept", 1, "not attempted", 2), seen)
        self.assertEqual(first["reason"], f"{report}: in use", seen)
        self.assertIn('1 saved exclusion is not valid: "lima-download-cache"', rest["reason"])

    def test_rules_broken_by_a_removal_stop_the_rest(self):
        """The first job removes its file and breaks the rules on the way."""
        caches, report = self.caches(), self.crash()
        self.rules(excluded=["lima-download-cache"])
        path = self.home / ".config/drift/rules.json"
        saved = path.read_bytes()
        path.rename(self.home / "broken")
        self.mac.tool("usr/bin/find", f'cp "{self.home}/broken" "{path}"\nexec /usr/bin/find "$@"')
        view = self.open()
        code = self.granted(view).finish()
        seen = self.evidence(view)
        self.assertEqual(path.read_bytes() if path.exists() else None, saved, f"the rules never broke\n{seen}")
        self.assertTrue(all(item.exists() for item in caches), seen)
        self.assertEqual(code, 1, seen)
        self.assertFalse(report.exists(), seen)
        for text in ("Cleanup interrupted", "1 item", "Not started: 2 items", "The rest was not started."):
            self.assertIn(text, view.text)
        self.assertEqual([row["state"] for row in self.journal()][-2:], ["deleted", "not attempted"], seen)

    def test_system_files_are_bound_to_their_reviewed_identity(self):
        names = ["renamed.ips", "touched.ips", "replaced.ips", "linked.ips", "missing.ips", "held.ips", "odd[1]*?.ips", "plain.ips"]
        path = {name: self.crash(name) for name in names}
        bystander = self.crash("odd1xy.txt")
        view = self.open()
        view.ask()
        path["renamed.ips"].rename(self.reports / "other.ips")
        self.mac.age(path["touched.ips"], 50)
        path["replaced.ips"].unlink()
        self.crash("replaced.ips")
        os.link(path["linked.ips"], self.home / "second-name")
        path["missing.ips"].unlink()
        with path["held.ips"].open("rb"):
            self.assertEqual(self.granted(view).finish(), 2)
        self.assertEqual({item.name for item in self.reports.iterdir()},
                         {"other.ips", "touched.ips", "replaced.ips", "linked.ips", "held.ips", bystander.name})
        self.assertRegex(view.text, r"Removed: .* · 2 items")
        self.assertIn("Kept: 6 items", view.text)
        row = self.journal()[-1]
        self.assertEqual((row["state"], row["completed_entries"], row["reviewed_entries"]), ("partial", 2, 8))

    def test_only_a_confirmed_system_removal_is_counted(self):
        report = self.crash()
        find = self.mac.root / "usr/bin/find"
        # Prints the name like the real tool after a failed unlink.
        self.mac.tool("usr/bin/find", f'echo "find: -delete: unlink({report}): Operation not permitted" >&2; echo "{report}"')
        view = self.open()
        self.assertEqual(self.granted(view).finish(), 1)
        self.assertEqual(view.states[-1], "error")
        self.assertIn("Refused: 1 item", view.text)
        self.assertNotIn("Kept:", view.text)
        self.assertIn("macOS refused to remove it", view.text)
        self.assertEqual(self.journal()[-1]["state"], "failed")
        # Removes the file and ends before it could say so.
        self.mac.tool("usr/bin/find", f'rm "{report}"; kill -9 $$')
        caches = self.caches()
        view = self.open()
        self.assertEqual(self.granted(view).finish(), 1)
        self.assertEqual(view.states[-1], "error")
        self.assertIn("could not be confirmed", view.text)
        self.assertRegex(view.text, r"Removed: .* · 0 items")
        self.assertIn("Not started: 2 items", view.text)
        self.assertEqual([row["state"] for row in self.journal()[-2:]], ["unknown", "not attempted"])
        self.assertTrue(all(path.exists() for path in caches))
        self.assertTrue(find.exists())

    def test_incomplete_checks_are_never_called_clean(self):
        self.assertIn("Already clean", self.cli("clean", "--dry-run"))
        self.crash()
        self.reports.chmod(0)
        self.addCleanup(self.reports.chmod, 0o755)
        text = self.cli("clean", "--dry-run", status=2)
        self.assertIn("no permission", text)
        self.assertIn("Check incomplete", text)
        self.assertNotIn("Already clean", text)
        report = json.loads(self.cli("clean", "--json", status=2))
        self.assertFalse(report["complete"])
        self.assertEqual(report["skipped"], [str(self.reports)])
        self.reports.chmod(0o755)
        for number in range(501):
            self.crash(f"{number}.ips")
        report = json.loads(self.cli("clean", "--json", status=2))
        self.assertFalse(report["complete"])
        self.assertEqual(sum(row["eligible"] for row in report["entries"]), 500)
        self.assertIn("more files than one run reviews", self.cli("clean", "--dry-run", status=2))

    def test_personal_app_data_is_never_a_target(self):
        for path in ("HTTPStorages/com.example.app.binarycookies", "HTTPStorages/com.example.app/httpstorages.sqlite",
                     "WebKit/com.example.app/WebsiteData/LocalStorage/store.db", "Caches/com.spotify.client/Data/song", "Caches/com.spotify.client/other",
                     *(f"Group Containers/{name}/Library/Caches/item/data" for name in
                       ("2BUA8C4S2C.com.1password", "W5364U7YZB.group.io.tailscale.ipn.macos", "group.com.docker", "group.com.apple.notes", "group.com.example.app"))):
            self.mac.file(f"Library/{path}", 9000, 400)
        self.assertEqual([row for row in json.loads(self.cli("clean", "--json"))["entries"] if row["eligible"]], [])

    def test_a_file_opened_after_removal_began_is_kept(self):
        paths = [self.mac.file(f"{CACHE}/app{number:02}/{item}", 100) for number in range(60) for item in range(40)]
        view = self.open()
        view.choose()
        deadline = time.monotonic() + 10
        while all(path.exists() for path in paths[::40]) and time.monotonic() < deadline:
            pass
        alive = [path for path in paths if path.exists() and path.name == "39"]
        with alive[-1].open("rb") as held:
            self.assertEqual(view.finish(), 2)
            self.assertTrue(alive[-1].exists())
            self.assertEqual(len(held.read()), 100)
        self.assertIn("in use", view.text)
        self.assertEqual(self.journal()[-1]["state"], "partial")

    def test_locked_and_half_removed_folders_are_reported(self):
        locked = self.mac.file(f"{CACHE}/locked/b", 9000)
        beside = self.mac.file(f"{CACHE}/locked/a", 9000)
        os.chflags(locked, stat.UF_IMMUTABLE)
        self.addCleanup(lambda: locked.exists() and os.chflags(locked, 0))
        self.assertFalse(any(row["eligible"] for row in json.loads(self.cli("clean", "--json"))["entries"]))
        self.assertTrue(beside.exists())
        # An access rule is invisible to the review, so its unlink fails late.
        first, last = (self.mac.file(f"{CACHE}/rule/{name}", 9000) for name in ("a", "b"))
        subprocess.run(["/bin/chmod", "+a", "everyone deny delete", last], check=True)
        self.addCleanup(subprocess.run, ["/bin/chmod", "-N", last])
        view = self.open()
        view.choose()
        self.assertEqual(view.finish(), 2)
        self.assertTrue(last.exists())
        self.assertFalse(first.exists())
        self.assertRegex(view.text, r"Removed: .* · 0 items, 1 partly")
        self.assertNotIn("Kept:", view.text)
        self.assertEqual(self.journal()[-1]["state"], "partial")

    def test_a_process_without_descriptors_does_not_block_the_check(self):
        self.caches()
        child = subprocess.Popen(["/usr/bin/python3", "-c", "import os,time\nos.closerange(0,256)\ntime.sleep(30)"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        time.sleep(.5)
        self.assertEqual(sum(row["eligible"] for row in json.loads(self.cli("clean", "--json"))["entries"]), 2)


if __name__ == "__main__":
    unittest.main()
