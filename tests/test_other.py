"""Caches and logs of apps that no job names, on a disposable Mac."""
import json
import plistlib
import re
import subprocess
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path

from edges import hurried
from machine import Machine, Session
from test_cli import BINARY, SIMULATED

CACHES, LOGS, SUPPORT = "Library/Caches", "Library/Logs", "Library/Application Support"
NEW = "com.example.New"


class Other(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.home = self.mac.home
        self.env = self.mac.environment()

    def run_drift(self, *args):
        return subprocess.run([BINARY, *args], env=self.env, text=True, capture_output=True, timeout=30, cwd=self.home)

    def json(self, *args, status=0):
        run = self.run_drift(*args, "--json")
        self.assertEqual(run.returncode, status, run)
        return json.loads(run.stdout)

    def rows(self, status=0):
        return {row["relative"]: row for row in self.json("clean", status=status)["entries"]}

    def eligible(self, status=0):
        return {name for name, row in self.rows(status).items() if row["eligible"]}

    def rules(self, *excluded):
        path = self.home / ".config/drift/rules.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"excluded": excluded}))

    def clean(self, status=0, choice="Clean now", **size):
        view = Session(self, hurried(self.env), BINARY, "clean", **size)
        view.choose(choice)
        self.assertEqual(view.finish(), status, view.text)
        return view

    def program(self, name):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
        subprocess.run(["/usr/bin/clang", *(["-isysroot", str(sdk)] if sdk.exists() else []), "-x", "c", "-", "-o", path],
                       input=b"#include <unistd.h>\nint main(void){sleep(60); return 0;}", check=True)
        return path

    def spawn(self, *argv, **options):
        child = subprocess.Popen(argv, **options)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        time.sleep(.5)
        return child

    def test_unknown_apps_are_cleaned_and_nothing_else(self):
        taken = [f"{CACHES}/{NEW}/a/data", f"{CACHES}/{NEW}/Cache.db", f"{CACHES}/Caf\u00e9 \u65e5\u672c/x", f"{CACHES}/com.example.tauri.app/WebKit/NetworkCache/Version 17/salt",
                 f"{CACHES}/single.bin", f"{LOGS}/New App/run.log", f"{LOGS}/new.log", f"{SUPPORT}/New App/Code Cache/js/index", f"{SUPPORT}/New App/Cache/Cache_Data/data_0",
                 f"{SUPPORT}/New App/CachedData/0123abcd/main.bin", f"{SUPPORT}/New App/Partitions/one/GPUCache/data_0", f"{SUPPORT}/New App/Partitions/one/Cache/Cache_Data/f_00001a",
                 f"{SUPPORT}/New App/Crashpad/completed/a.dmp", f"{SUPPORT}/Postman/Partitions/one/Cache/Cache_Data/data_1", f"{SUPPORT}/Postman/Partitions/one/Code Cache/js/index"]
        for name in taken:
            self.mac.file(name, 5000)
        folders = [NEW, "com.apple.Notes", "org.cups.PrintingPrefs", "com.1password.vault", "com.spotify.client", "JetBrains", "com.docker.docker", "ollama", "ms-playwright", "deno",
                   "Yarn", "typescript", "com.example.keychain", "com.microsoft.OneDrive", "Google", "Codex", "drift"]
        kept = [f"{CACHES}/{name}/data" for name in folders[1:]] + [f"{LOGS}/{name}/data" for name in ("com.apple.Notes", "JetBrains", "com.openai.codex")]
        kept += [f"{SUPPORT}/New App/{name}" for name in ("state.json", "Cookies", "Local Storage/leveldb/1.log", "IndexedDB/x/1", "Session Storage/1.log", "Service Worker/CacheStorage/x",
                 "Partitions/one/Cookies", "Partitions/one/Local Storage/leveldb/1.log", "Crashpad/pending/b.dmp", "Crashpad/completed/notes.txt")]
        # Without an engine beside it, a folder called Cache is anything.
        kept += [f"{SUPPORT}/Plain App/Cache/data_0", f"{SUPPORT}/Plain App/CachedData/x", f"{SUPPORT}/Plain App/Partitions/one/Cache/data_0"]
        kept += ["Library/Containers/com.example.New/Data/Library/Caches/x/data", "Library/Containers/com.example.New/Data/tmp/draft", "Library/Group Containers/group.example/Library/Caches/x",
                 "Library/Preferences/com.example.New.plist", "Library/Saved Application State/com.example.New.savedState/x", "Library/HTTPStorages/com.example.New/x",
                 "Library/WebKit/com.example.New/WebsiteData/x", ".cache/new/data", ".npm/_npx/0a1b/node_modules/x/data", "Documents/only-copy.txt", f"{CACHES}/.hidden/data", "tmp/new/data"]
        for name in kept:
            self.mac.file(name, days=400)
        before = self.mac.everything()
        view = self.clean()
        after = self.mac.everything()
        gone = set(before) - set(after)
        self.assertEqual([name for name in taken if (self.home / name).exists()], [])
        self.assertEqual([name for name in kept if after.get(name) != before[name]], [])
        self.assertEqual([name for name in gone if not any(t == name or t.startswith(name + "/") for t in taken)], [])
        # The folder of an app in the support folder always stays.
        self.assertTrue((self.home / SUPPORT / "New App/Code Cache").is_dir())
        for text in ("Other apps", "Other app caches", "Other app logs", "Other app web caches", "Other app crash reports", NEW, "web caches only: ", "crash reports only: New App", "7 locations of apps without a rule"):
            self.assertIn(text, view.text)
        journal = json.loads((self.home / "state/activity.json").read_text())
        self.assertEqual({row["state"] for row in journal}, {"deleted"})
        self.assertLessEqual({"Other apps \u00b7 other-app-caches", "Other apps \u00b7 other-app-logs", "Other apps \u00b7 other-app-web-caches", "Other apps \u00b7 other-app-crash-reports"}, {row["original"] for row in journal})

    def test_every_app_is_named_before_the_question(self):
        names = [f"com.example.app{number:02}" for number in range(40)]
        for number, name in enumerate(names):
            self.mac.file(f"{CACHES}/{name}/data", 200000 - number * 4096)
        for cols in (40, 100):
            view = self.clean(choice="Cancel", cols=cols)
            listing = view.text.split("Other app caches", 1)[1].split("Clean now")[0]
            self.assertEqual([name for name in names if name not in listing], [])
            self.assertEqual([line for line in listing.splitlines() if "com.example" in line and len(line) > cols], [])
        dry = self.run_drift("clean", "--dry-run").stdout
        self.assertEqual([name for name in names if name not in dry], [])
        self.assertTrue(all((self.home / CACHES / name / "data").exists() for name in names))

    def test_the_preview_says_what_it_takes_from_a_support_folder(self):
        web, dump = "Code Cache/js/index", "Crashpad/completed/a.dmp"
        # Plain words may be in the path of a program that runs on this Mac.
        apps = {"Qxweb": [web], "Qxdump": [dump], "Qxmix": [web, dump]}
        # More than twelve, so that some are only named in the grouped line.
        apps.update({f"Small{number:02}": [web, dump] for number in range(14)})
        for app, names in apps.items():
            for name in names:
                self.mac.file(f"{SUPPORT}/{app}/{name}", 4096 if app.startswith("Small") else 90000)
                self.mac.file(f"{SUPPORT}/{app}/state.json")
        for cols in (48, 100):
            # The short list has every name behind the scope.
            text = " ".join(self.clean(choice="Cancel", cols=cols).text.split())
            for scope, outside in (("web caches only: ", "Qxdump"), ("crash reports only: ", "Qxweb")):
                named = text.split(scope)[1].split(" \u2713 ")[0].split(" \u27a4 ")[0].split(", ")
                self.assertEqual(sorted(named), sorted(name for name in apps if name != outside))
            view = Session(self, self.env, BINARY, "clean", "--dry-run", cols=cols)
            self.assertEqual(view.finish(), 0)
            shown = view.text.split("Other app web caches", 1)[1].split("Review yourself")[0]
            caches, reports = shown.split("Other app crash reports")
            for text, scope, inside, outside in ((caches, "web caches only", "Qxweb", "Qxdump"), (reports, "crash reports only", "Qxdump", "Qxweb")):
                rows = [line for line in text.splitlines() if "~/" in line]
                self.assertEqual(len(rows), 12, text)
                self.assertTrue(all(f"\u00b7 {scope} \u00b7" in line for line in rows), rows)
                self.assertIn(f"and 4 smaller \u00b7 {scope}:", text)
                self.assertTrue(all(name in text for name in apps if name != outside), text)
                self.assertNotIn(f"/{outside} ", text)
                self.assertIn(f"/{inside} ", text)
        # The picker has one row for an app and says all that it keeps.
        for app, scope in (("Qxweb", "web caches"), ("Qxdump", "crash reports"), ("Qxmix", "web caches + crash reports")):
            view = Session(self, self.env, BINARY, "clean")
            view.choose("Customize cleanup").expect("Exclusions", f"/{app}\r".encode()).expect(f"\u00b7 {scope}", b"q")
            view.choose("Cancel")
            view.finish()
            self.assertRegex(view.text, rf"/{app} +\d+KB \u00b7 {re.escape(scope)}(?! \+)")
        self.rules("job:other-app-crash-reports")
        self.assertEqual({name.rsplit("/", 1)[0] for name in self.eligible() if "Crashpad" in name}, set())
        self.rules("job:other-app-web-caches")
        self.assertEqual(self.eligible(), {f"{SUPPORT}/{app}/{dump}" for app, names in apps.items() if dump in names})
        self.rules()
        self.clean()
        left = [name for name, names in apps.items() if any((self.home / SUPPORT / name / item).exists() for item in names)]
        self.assertEqual(left, [])
        self.assertTrue(all((self.home / SUPPORT / name / "state.json").exists() for name in apps))

    def test_exclusion_picker_keeps_one_app(self):
        first = [self.mac.file(f"{SUPPORT}/New App/{name}", 50000) for name in ("Code Cache/js/index", "GPUCache/data_0", "Crashpad/completed/a.dmp")]
        second = self.mac.file(f"{CACHES}/{NEW}/data")
        view = Session(self, self.env, BINARY, "clean")
        view.choose("Customize cleanup").expect("Exclusions", b"/New App\r").expect("New App", b" ").expect("\u25cf", b"\r")
        view.choose()
        self.assertEqual(view.finish(), 0, view.text)
        self.assertTrue(all(path.exists() for path in first))
        self.assertFalse(second.exists())
        self.assertEqual(json.loads((self.home / ".config/drift/rules.json").read_text())["excluded"], [f"path:{SUPPORT}/New App"])

    def test_a_folder_that_cannot_be_read_ends_a_cleanup_as_partial(self):
        self.mac.file(f"{CACHES}/{NEW}/data")
        shut = self.mac.file(f"{CACHES}/shut/inner/data").parent
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o700)
        view = self.clean(status=2)
        self.assertIn("Some locations could not be checked", view.text)
        shut.chmod(0o700)
        self.assertTrue((shut / "data").exists())
        self.assertFalse((self.home / CACHES / NEW).exists())

    def test_an_app_that_could_be_running_is_left_alone(self):
        helper = self.program("Zebra Quill Helper")
        bundle = self.home / "Zorilla.app"
        inner = self.program("Zorilla.app/Contents/MacOS/anything")
        (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.Zorilla", "CFBundleExecutable": "anything"}))
        script = self.home / "lib/zebu/main.py"
        script.parent.mkdir(parents=True)
        script.write_text("import time; time.sleep(60)")
        accent = self.program("\u00c9t\u00e9 Tool")
        busy = ("Zebra Quill", "com.example.Zorilla", "com.example.Zorilla.ShipIt", "zorilla", "zebu", unicodedata.normalize("NFD", "\u00e9T\u00c9 tool"), "org.other.Zebu")
        for name in (*busy, "Zeb", "com.example.Zor", NEW, "Holder"):
            self.mac.file(f"{CACHES}/{name}/data")
        self.mac.file(f"{SUPPORT}/Holder/state/data")
        free = {f"{CACHES}/{name}" for name in ("Zeb", "com.example.Zor", NEW, "org.other.Zebu")}
        self.assertEqual(len(self.eligible()), len(busy) + 4)
        for argv in ([helper], [inner], [accent], ["/usr/bin/python3", script]):
            self.spawn(*map(str, argv))
        with (self.home / SUPPORT / "Holder/state/data").open():
            rows = self.rows()
        self.assertEqual({name for name, row in rows.items() if row["eligible"]}, free)
        self.assertEqual({row["reason"] for row in rows.values() if not row["eligible"]}, {"app is running"})

    def test_a_script_of_another_project_can_have_the_name_of_an_app(self):
        """A server that ran from a folder called mixed once kept the app Mixed of
        a test. Drift was right, and where no other program runs it cannot happen."""
        name = f"{CACHES}/Qxserver"
        self.mac.file(f"{name}/data")
        script = self.home / "other/qxserver/main.py"
        script.parent.mkdir(parents=True)
        script.write_text("import time; time.sleep(60)")
        self.assertEqual(self.eligible(), {name})
        self.spawn("/usr/bin/python3", str(script))
        self.assertEqual(self.eligible(), {name} if SIMULATED else set())

    def test_changes_after_the_review_are_seen(self):
        for name in ("grown", "opened", "ruled", "swapped", "plain"):
            self.mac.file(f"{CACHES}/{name}/data")
        view = Session(self, self.env, BINARY, "clean")
        view.ask()
        folder = self.home / CACHES
        (folder / "grown/late").write_text("arrived after the review")
        self.rules(f"path:{CACHES}/RULED")
        (folder / "swapped").rename(self.home / "real")
        (folder / "swapped").symlink_to(self.home / "real")
        with (folder / "opened/data").open("rb"):
            view.choose()
            self.assertEqual(view.finish(), 2, view.text)
        self.assertEqual({path.name for path in folder.iterdir()}, {"grown", "opened", "ruled", "swapped"})
        self.assertTrue(all((folder / name / "data").exists() for name in ("grown", "opened", "ruled", "swapped")))


if __name__ == "__main__":
    unittest.main()
