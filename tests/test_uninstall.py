"""Exercise Uninstall with disposable apps. Never answer a deletion challenge."""

import json
import os
from pathlib import Path
import plistlib
import unittest

from terminal_session import Terminal
from test_cli import BINARY
import test_storage


class Uninstall(unittest.TestCase):
    make = test_storage.Storage.make
    cli = test_storage.Storage.cli

    def setUp(self):
        test_storage.Storage.setUp(self)
        self.root = self.home
        self.env["DRIFT_ROOT"] = str(self.home)
        self.command = ["uninstall", "--root", str(self.home)]

    def bundle(self, name="Paint", identifier="org.driftfixture.Paint"):
        base = f"Applications/{name}.app/Contents"
        binary = self.make(f"{base}/MacOS/{name}")
        binary.write_bytes(Path("/bin/sleep").read_bytes())
        binary.chmod(0o755)
        self.make(f"{base}/Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundlePackageType="APPL", CFBundleIdentifier=identifier,
            CFBundleExecutable=name, CFBundleVersion="1")))
        return binary.parent.parent.parent

    def cache(self):
        cache = "Library/Caches/org.driftfixture.Paint"
        self.make(cache + "/CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n")
        self.make(cache + "/blob.cache").write_bytes(b"cache")
        return self.root / cache

    def test_read_only_exact_cache_and_ambiguous_owner(self):
        app, cache = self.bundle(), self.cache()
        for path in ["Library/Caches/Paint", "Library/Caches/org.unrelated.app",
                     "Library/Application Support/org.driftfixture.Paint"]:
            self.make(path + "/keep")
        report = json.loads(self.cli(*self.command, "--json"))
        self.assertTrue(report["complete"] and report["read_only"])
        self.assertEqual([r["path"] for r in report["entries"]], [str(app), str(cache)])
        self.assertEqual([r["kind"] for r in report["entries"]], ["app", "app-data"])
        for row in report["entries"]:
            self.assertTrue(row["eligible"] and row["checked"] and row["reason"], row)
            self.assertGreater(row["logical_bytes"], 0)
            self.assertNotIn("members", row)
            self.assertNotIn("confirmation", row)
        self.assertIn("Exclusive app cache", self.cli(*self.command))
        self.bundle("Copy")
        rows = json.loads(self.cli(*self.command, "--json"))["entries"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["kind"] == "app" and not r["eligible"] for r in rows))
        self.assertFalse(self.state.exists())

    def test_search_mark_review_and_cancel(self):
        app, cache = self.bundle(), self.cache()
        view = Terminal(self, self.env, BINARY)
        view(until="Q Quit")
        screen = view(b"2", until=("0/2 selected", "Self-contained application"))
        self.assertIn("Select Apps to Remove", screen)
        view(b"\r", until="Space selects")
        screen = view(b"\x1b[B ", until=("1/2 selected", "Exclusive app cache"))
        self.assertRegex(screen, r"Marked +Cache · Paint")
        screen = view(b"/Applications/\r", until="Self-contained application")
        self.assertNotIn("Cache · Paint", screen)
        self.assertIn("1/2 selected", screen)
        view(b" ", until="2/2 selected")
        view(b"\r", until="Final review")
        view(b"\x1b", until="2/2 selected")
        view(b"\x1b", until="Discard marks and leave")
        view(b"\r", until="2/2 selected")
        view(b"v", until="Final review")
        prompt = view(b"j\r", until="to confirm")
        self.assertIn("irreversible", prompt)
        self.assertLess(prompt.index("Library/Caches/"), prompt.index("Applications/Paint.app"))
        view(b"\r", until="Cancelled")
        view(b"\r", until="0/2 selected")
        view(b"q", until="Q Quit")
        view(b"q")
        self.assertTrue((app / "Contents/Info.plist").exists())
        self.assertEqual((cache / "blob.cache").read_bytes(), b"cache")
        self.assertFalse(self.state.exists())

    def test_a_failed_lock_or_record_ends_with_an_error(self):
        import errno
        import re
        from edges import Edges, rule
        for how, said, gone in ((rule("lock", "activity.lock", 1, "refuse", errno.ENOLCK), "Could not lock", False),
                                (rule("replace", "activity.json", 1, "refuse", errno.ENOSPC), "Could not save", False),
                                (rule("lock", "operations.lock", 1, "refuse", errno.ENOLCK), "The rest was not started", False),
                                (rule("replace", "activity.json", 6, "refuse", errno.ENOSPC), "Receipts may show an earlier state", True)):
            with self.subTest(how=how):
                self.setUp()
                app, cache = self.bundle(), self.cache()
                edges = Edges(self, {key: value for key, value in self.env.items()}, how)
                library = edges.env.pop("DYLD_INSERT_LIBRARIES")
                view = Terminal(self, edges.env, "/bin/sh", "-c", f'DYLD_INSERT_LIBRARIES={library} "$@"; echo "[exit $?]"; exec /bin/cat >/dev/null', "sh", BINARY, *self.command)
                view(until=("0/2 selected", "Self-contained application"))
                view(b"\x1b[B ", until=("1/2 selected", "Exclusive app cache"))
                view(b"v", until="Final review")
                prompt = view(b"j\r", until="to confirm")
                page = view(re.search(r"DELETE \d+", prompt)[0].encode() + b"\r", until="Enter back")
                self.assertIn(said, " ".join(page.split()))
                self.assertNotIn("Cancelled", page)
                end = view(b"q", until=("[exit " if "Not started" in page else "Remaining groups were not attempted"))
                if "[exit " not in end:
                    end = view(b"q", until="[exit ")
                self.assertIn("[exit 1]", end)
                self.assertEqual((edges.applied(), cache.exists(), app.exists()), (["refuse"], not gone, True))

    def test_sort_page_and_mark_beyond_initial_checks(self):
        for i in range(8):
            app = self.bundle(f"Editor{i}", f"org.driftfixture.Editor{i}")
            if i < 7:
                (app / "Contents/extra").write_bytes(b"unsupported")
            os.utime(app, (1700000000 + i, 1700000000 + i))
        view = Terminal(self, self.env, BINARY, *self.command, cols=74, rows=14)
        view(until="0/8 selected")
        self.assertIn("Not checked", view(b"S", until="Applications/Editor7.app"))
        view(b"O", until="Applications/Editor0.app")
        view(b"l", until="Applications/Editor3.app")
        view(b"h", until="Applications/Editor0.app")
        view(b"/Editor7\r ", until="1/8 selected")
        self.assertIn("Self-contained application", view(b"i", until="org.driftfixture.Editor7"))
        view(b"\r", until="1/8 selected")
        view(b"Q", until="Discard marks and leave")
        view(b"\r", until="1/8 selected")
        view(b" ", until="0/8 selected")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_untagged_cache_and_empty_search_cannot_mark(self):
        self.bundle()
        self.make("Library/Caches/org.driftfixture.Paint/data.cache")
        view = Terminal(self, self.env, BINARY, *self.command, cols=40, rows=13)
        view(until="0/2 selected")
        screen = view(b"/Caches\r ", until="Missing cache tag")
        self.assertIn("Blocked", screen)
        self.assertIn("0/2 selected", screen)
        view(b"/xyz", until="No matches")
        self.assertIn("0/2 selected", view(b"\r \r", until="Space selects"))
        view(b"/\x1b", until="Self-contained")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_partial_scan_blocks_selection(self):
        self.bundle()
        self.make("Applications/Broken.app/Contents/Info.plist")
        report = json.loads(self.cli(*self.command, "--json", status=2))
        self.assertFalse(report["complete"])
        self.assertFalse(report["entries"][0]["eligible"])
        view = Terminal(self, self.env, BINARY, *self.command)
        self.assertIn("Blocked", view(until="Partial scan"))
        self.assertIn("0/1 selected", view(b" \r", until="Space selects"))
        view(b"i", until="Broken.app")
        view(b"\r", until="Partial scan")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_default_catalog_and_explicit_scope(self):
        # Substitute only the two platform roots. No host apps are inspected.
        import shutil
        import subprocess

        source = Path(__file__).resolve().parents[1]
        package = self.home / "package"
        shutil.copytree(source / "src", package / "src")
        for filename in ("package.lock", "package.blood"):
            shutil.copyfile(source / filename, package / filename)
        scan = package / "src/apps/scan.blood"
        body = scan.read_text()
        shared = self.home.parent / (self.home.name + "-catalog")
        shared.mkdir()
        self.addCleanup(shutil.rmtree, shared)
        for name, folder in [("Shared", "/Applications"), ("System", "/System/Applications")]:
            placeholder = f'selected.push("{folder}")'
            self.assertEqual(body.count(placeholder), 1)
            body = body.replace(placeholder, f'selected.push("{shared}{folder}")')
            app = self.bundle(name, "org.example." + name)
            dest = Path(str(shared) + folder)
            dest.mkdir(parents=True)
            app.rename(dest / app.name)
        scan.write_text(body)
        subprocess.run(["blood", "pkg", "fetch"], cwd=package, check=True, timeout=90)
        subprocess.run(["blood", "build"], cwd=package, check=True, timeout=150)
        binary = package / "drift"
        local = self.bundle()
        self.env.pop("DRIFT_ROOT")

        def report(*args, status=0):
            run = subprocess.run([binary, "uninstall", "--json", *args], env=self.env, capture_output=True,
                                 text=True, timeout=30)
            self.assertEqual(run.returncode, status, run)
            return json.loads(run.stdout)

        rows = report()["entries"]
        self.assertEqual([r["kind"] for r in rows], ["app", "shared-app", "system-app"])
        self.assertTrue(rows[0]["eligible"])
        for row in rows[1:]:
            self.assertTrue(row["checked"])
            self.assertFalse(row["eligible"])
            self.assertEqual(row["relative"], "")
            self.assertIn("review only", row["reason"])
        view = Terminal(self, self.env, binary)
        view(until="Q Quit")
        screen = view(b"2", until="0/3 selected")
        self.assertIn("Shared ·", screen)
        self.assertIn("System ·", screen)
        self.assertIn("0/3 selected", view(b"j ", until="Shared application"))
        view(b"j ", until="System application")
        view(b"q", until="Q Quit")
        view(b"q")
        (shared / "Applications/Broken.app").mkdir()
        self.assertFalse(any(r["eligible"] for r in report(status=2)["entries"]))
        self.assertEqual([r["path"] for r in report("--root", self.home)["entries"]], [str(local)])
        self.cli("settings", "--add", self.home)
        self.assertEqual([r["path"] for r in report()["entries"]], [str(local)])
        self.assertTrue(local.exists())

    def test_unchecked_app_cannot_inherit_search_identity(self):
        for i in range(7):
            app = self.bundle(f"Editor{i}", f"org.example.Editor{i}")
            if i < 6:
                (app / "Contents/extra").write_text("unsupported")
        for change in ("replace", "metadata"):
            view = Terminal(self, self.env, BINARY, *self.command)
            view(until="0/7 selected")
            screen = view(b"/org.example.Editor6\r", until="Applications/Editor6.app")
            self.assertIn("Check", screen)
            if change == "replace":
                app.rename(self.home / "previous")
                self.bundle("Editor6", "org.example.Changed")
            else:
                plist = app / "Contents/Info.plist"
                info = plistlib.loads(plist.read_bytes())
                info["CFBundleIdentifier"] = "org.example.Changed"
                plist.write_bytes(plistlib.dumps(info))
            screen = view(b" ", until="Changed since scan")
            self.assertIn("0/7 selected", screen)
            view(b"q")
            if change == "replace":
                app.rename(self.home / "new")
                (self.home / "previous").rename(app)
        self.assertFalse(self.state.exists())
