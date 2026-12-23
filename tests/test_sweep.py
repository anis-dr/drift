"""Clean on a disposable Mac: streaming review, one consent, live checks and receipts."""
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest

from machine import Machine, Session
from test_cli import BINARY

ASK = "to cancel: "


class Sweep(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.home = self.mac.home
        self.state = self.home / "state"
        self.env = self.mac.environment()

    def cli(self, *args, status=0):
        run = subprocess.run([BINARY, *args], env=self.env, text=True, capture_output=True, timeout=30, cwd=self.home)
        if status is not None:
            self.assertEqual(run.returncode, status, run)
        return run.stdout

    def open(self, *args, **size):
        return Session(self, self.env, BINARY, *(args or ("clean",)), **size)

    def journal(self):
        return json.loads((self.state / "activity.json").read_text())

    def caches(self):
        return [self.mac.file(f"Library/Caches/com.example.{name}/data", 20000) for name in ("one", "two")]

    def test_review_consent_and_honest_summary(self):
        kept = [self.mac.file("Documents/only-copy.txt"), self.mac.file("Downloads/setup.dmg"),
                self.mac.file("Library/Application Support/Google/Chrome/Default/Cookies"),
                self.mac.file("Library/Caches/com.example.busy/now", days=0)]
        caches = self.caches()
        view = self.open()
        view.expect("Clean Your Mac").expect("Free space:").expect("Protections:")
        view.expect("User essentials").expect("User app cache").expect(ASK, b"yes\r")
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
        for reply in (b"\r", b"y\r", b"YES\r", b"\x1b", b"yes \r"):
            view = self.open()
            view.expect(ASK, reply)
            self.assertEqual(view.finish(), 0)
            self.assertIn("Nothing was removed", view.text)
            self.assertEqual(view.states[-1], "idle")
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            view = self.open()
            view.expect(ASK).signal(number)
            self.assertEqual(view.finish(), 128 + number)
            self.assertEqual(view.states[-1], "idle")
        # A reply that was typed before the question was drawn is dropped.
        view = self.open()
        view.expect("Clean Your Mac", b"yes\r")
        view.expect(ASK, b"\r")
        self.assertEqual(view.finish(), 0)
        for path in paths:
            self.assertTrue(path.exists())
        self.assertFalse(self.state.exists())

    def test_plain_output_and_json_never_change_or_escape(self):
        paths = self.caches()
        self.mac.file("machine/Library/Logs/DiagnosticReports/app.ips", 4000)
        plain, dry = self.cli("clean"), self.cli("clean", "--dry-run")
        for text in (plain, dry):
            self.assertIn("User app cache", text)
            self.assertIn("no changes made", text)
            self.assertNotIn("\x1b", text)
        raw = self.cli("clean", "--json")
        self.assertNotIn("\x1b", raw)
        report = json.loads(raw)
        self.assertTrue(report["read_only"] and report["complete"])
        self.assertEqual({row["relative"] for row in report["entries"] if row["eligible"]},
                         {"Library/Caches/com.example.one", "Library/Caches/com.example.two"})
        self.assertEqual([len(group["files"]) for group in report["system"]], [1, 0, 0])
        view = self.open("clean", "--dry-run")
        self.assertEqual(view.finish(), 0)
        self.assertEqual(view.states, ["working", "done"])
        for path in paths:
            self.assertTrue(path.exists())
        self.assertEqual(self.mac.calls("sudo"), [])
        self.assertFalse(self.state.exists())

    def test_links_and_clones_never_reach_other_data(self):
        precious = self.mac.file("Documents/precious.txt", 100)
        folder = self.home / "Library/Caches/com.example.links"
        folder.mkdir(parents=True)
        os.link(precious, folder / "hard")
        (folder / "soft").symlink_to(self.home / "Documents")
        self.mac.file("Documents/original", 70000)
        subprocess.run(["/bin/cp", "-c", self.home / "Documents/original", folder / "clone"], check=True)
        (self.home / "Library/Caches/com.example.elsewhere").symlink_to(self.home / "Documents")
        for path in (folder / "soft", folder / "clone", folder, self.home / "Library/Caches/com.example.elsewhere"):
            self.mac.age(path, 40)
        self.mac.age(precious, 40)
        before = {path.name: path.read_bytes() for path in (self.home / "Documents").iterdir()}
        view = self.open()
        view.expect(ASK, b"yes\r")
        view.finish()
        self.assertFalse(folder.exists())
        self.assertEqual({path.name: path.read_bytes() for path in (self.home / "Documents").iterdir()}, before)

    def test_change_after_review_and_open_files_are_kept(self):
        changed, held = self.caches()
        view = self.open()
        view.expect(ASK)
        late = changed.with_name("late")
        late.write_text("arrived after the review")
        with held.open("rb"):
            os.write(view.fd, b"yes\r")
            self.assertEqual(view.finish(), 2)
        self.assertTrue(changed.exists() and late.exists() and held.exists())
        self.assertIn("Kept: 2 items", view.text)
        self.assertEqual(self.journal()[-1]["state"], "failed")
        self.assertEqual(self.journal()[-1]["completed_entries"], 0)

    def test_protection_added_while_the_question_is_open(self):
        first, second = self.caches()
        view = self.open()
        view.expect(ASK)
        self.cli("protect", first.parent)
        os.write(view.fd, b"yes\r")
        self.assertEqual(view.finish(), 2)
        self.assertTrue(first.exists())
        self.assertFalse(second.exists())
        self.assertEqual(self.journal()[-1]["state"], "partial")

    def test_cancel_during_removal_stops_and_records(self):
        for number in range(12):
            for item in range(400):
                path = self.home / f"Library/Caches/com.example.many{number}/{item}"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"cache")
                self.mac.age(path, 40)
        view = self.open()
        view.expect(ASK, b"yes\r")
        deadline = time.monotonic() + 10
        root = self.home / "Library/Caches"
        while sum(len(files) for _, _, files in os.walk(root)) == 4800 and time.monotonic() < deadline:
            pass
        view.signal(signal.SIGINT)
        self.assertEqual(view.finish(), 130)
        self.assertIn("Cleanup interrupted", view.text)
        self.assertEqual(view.states[-1], "idle")
        self.assertEqual(self.journal()[-1]["state"], "partial")
        self.assertGreater(sum(len(files) for _, _, files in os.walk(root)), 0)
        self.assertEqual(list(root.rglob("Drift-review-*")), [])

    def test_administrator_prompt_only_after_consent(self):
        report = self.mac.file("machine/Library/Logs/DiagnosticReports/app.ips", 4000)
        fresh = self.mac.file("machine/Library/Logs/DiagnosticReports/new.ips", 4000, days=0)
        live = self.mac.file("machine/private/var/log/system.log", 4000)
        view = self.open()
        view.expect(ASK)
        self.assertEqual(self.mac.calls("sudo"), [])
        os.write(view.fd, b"yes\r")
        view.expect("skip: ", b" ")
        self.assertEqual(view.finish(), 0)
        self.assertIn("no administrator access", view.text)
        self.assertTrue(report.exists())
        # A wrong password leaves the user's own files as the only scope.
        cache = self.caches()[0]
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b"\r").expect("Password:", b"wrong\r")
        self.assertEqual(view.finish(), 0)
        self.assertTrue(report.exists())
        self.assertFalse(cache.exists())
        view = self.open()
        view.expect(ASK, b"yes\r").expect("skip: ", b"\r").expect("Password:", b"ok\r")
        self.assertEqual(view.finish(), 0)
        self.assertEqual(view.states, ["working", "blocked:kind=permission", "working", "blocked:kind=permission",
                                       "blocked:kind=auth", "working", "done"])
        self.assertFalse(report.exists())
        self.assertTrue(fresh.exists() and live.exists())
        self.assertFalse((self.home / "granted").exists())
        self.assertEqual(self.mac.calls("sudo")[-1], "sudo -k")

    def test_exclusions_persist_and_apply_everywhere(self):
        first, second = self.caches()
        view = self.open()
        view.expect(ASK, b"e\r").expect("com.example.one").expect("Enter save", b"/com.example.one\r")
        time.sleep(.3)
        os.write(view.fd, b" ")
        time.sleep(.3)
        os.write(view.fd, b"\r")
        view.expect("remove 1 item", b"").expect(ASK, b"yes\r")
        self.assertEqual(view.finish(), 0)
        self.assertTrue(first.exists())
        self.assertFalse(second.exists())
        saved = json.loads(self.cli("clean", "--exclusions", "--json"))
        self.assertEqual(saved, ["Library/Caches/com.example.one"])
        self.assertFalse(any(row["eligible"] for row in json.loads(self.cli("clean", "--json"))["entries"]))
        preview = json.loads(self.cli("clean", saved[0], "--kind", "cache", "--json"))
        self.assertFalse(preview["eligible"])

    def test_exact_path_needs_its_current_phrase(self):
        first, second = self.caches()
        target = "Library/Caches/com.example.one"
        args = ("clean", target, "--kind", "cache")
        preview = json.loads(self.cli(*args, "--json"))
        self.assertTrue(preview["eligible"])
        self.cli(*args, "--apply", "--json", "--confirm", "yes", status=1)
        self.cli("clean", "Library/Caches/com.example.two", "--kind", "cache", "--apply", "--json", "--confirm", preview["confirmation"], status=1)
        for wrong in ("Documents", "Library/Caches", "../x", "Library/Caches/com.example.one/data"):
            self.assertFalse(json.loads(self.cli("clean", wrong, "--kind", "cache", "--json", status=None) or '{"eligible":false}')["eligible"])
        self.assertTrue(first.exists() and second.exists())
        self.cli(*args, "--apply", "--json", "--confirm", preview["confirmation"])
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())

    def test_launcher_runs_clean_and_narrow_terminals_stay_readable(self):
        self.caches()
        view = Session(self, self.env, BINARY, rows=24, cols=80)
        view.expect("Q Quit", b"\r").expect("Clean Your Mac").expect(ASK, b"\r")
        self.assertEqual(view.finish(), 0)
        narrow = self.open(rows=16, cols=44)
        narrow.expect(ASK, b"\r")
        self.assertEqual(narrow.finish(), 0)
        self.assertIn("=" * 44 + "\n", narrow.text)
        self.assertNotIn("=" * 45, narrow.text)


if __name__ == "__main__":
    unittest.main()
