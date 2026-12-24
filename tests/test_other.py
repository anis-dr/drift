"""Caches and logs of apps that no job names, on a disposable Mac."""
import json
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path

from machine import Machine, Session
from test_cli import BINARY

CACHES, LOGS, SUPPORT = "Library/Caches", "Library/Logs", "Library/Application Support"
NEW = "com.example.New"
MANUAL = "holds files that need a manual review"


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
        view = Session(self, self.env, BINARY, "clean", **size)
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
        apps = {"Web": [web], "Dump": [dump], "Mixed": [web, dump]}
        # More than twelve, so that some are only named in the grouped line.
        apps.update({f"Small{number:02}": [web, dump] for number in range(14)})
        for app, names in apps.items():
            for name in names:
                self.mac.file(f"{SUPPORT}/{app}/{name}", 4096 if app.startswith("Small") else 90000)
                self.mac.file(f"{SUPPORT}/{app}/state.json")
        for cols in (48, 100):
            # The short list has every name behind the scope.
            text = " ".join(self.clean(choice="Cancel", cols=cols).text.split())
            for scope, outside in (("web caches only: ", "Dump"), ("crash reports only: ", "Web")):
                named = text.split(scope)[1].split(" \u2713 ")[0].split(" \u27a4 ")[0].split(", ")
                self.assertEqual(sorted(named), sorted(name for name in apps if name != outside))
            view = Session(self, self.env, BINARY, "clean", "--dry-run", cols=cols)
            self.assertEqual(view.finish(), 0)
            shown = view.text.split("Other app web caches", 1)[1].split("Review yourself")[0]
            caches, reports = shown.split("Other app crash reports")
            for text, scope, inside, outside in ((caches, "web caches only", "Web", "Dump"), (reports, "crash reports only", "Dump", "Web")):
                rows = [line for line in text.splitlines() if "~/" in line]
                self.assertEqual(len(rows), 12, text)
                self.assertTrue(all(f"\u00b7 {scope} \u00b7" in line for line in rows), rows)
                self.assertIn(f"and 4 smaller \u00b7 {scope}:", text)
                self.assertTrue(all(name in text for name in apps if name != outside), text)
                self.assertNotIn(f"/{outside} ", text)
                self.assertIn(f"/{inside} ", text)
        # The picker has one row for an app and says all that it keeps.
        for app, scope in (("Web", "web caches"), ("Dump", "crash reports"), ("Mixed", "web caches + crash reports")):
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

    def test_named_jobs_reserve_their_folders(self):
        # The same app under another name of its folder is still the named one.
        for name in (f"{CACHES}/LIMA/other/data", f"{CACHES}/lima/other/data", f"{LOGS}/vlc/notes.txt", f"{SUPPORT}/slack/CachedData/x/data", f"{SUPPORT}/slack/Code Cache/js/index"):
            self.mac.file(name)
        self.mac.file(f"{LOGS}/VLC/young.log", days=10)
        (self.home / SUPPORT / "linked").mkdir()
        self.assertEqual(self.eligible(), set())
        self.assertNotIn(f"{CACHES}/LIMA", self.rows())
        # What the disk calls it decides, also through a link.
        shutil.rmtree(self.home / SUPPORT / "slack")
        self.mac.file(f"{SUPPORT}/RealSlack/Code Cache/js/index")
        (self.home / SUPPORT / "Slack").symlink_to("RealSlack")
        rows = self.rows()
        self.assertFalse(any(row["eligible"] for row in rows.values()), rows)
        self.assertEqual(rows[f"{SUPPORT}/RealSlack/Code Cache/js"]["reason"], "protected")

    def test_exclusions_reach_unknown_apps(self):
        cache, log, web = f"{CACHES}/Caf\u00e9", f"{LOGS}/New App", f"{SUPPORT}/New App/Code Cache/js"
        part, video = f"{SUPPORT}/New App/Partitions/p/GraphiteDawnCache/data_0", f"{CACHES}/org.videolan.vlc/part.cache"
        known = f"{CACHES}/com.bohemiancoding.sketch3.extra"
        for name in (f"{cache}/data", f"{log}/data", f"{web}/index", part, video, f"{known}/data"):
            self.mac.file(name)
        everything = {cache, log, web, part, video, known}
        self.assertEqual({unicodedata.normalize("NFC", name) for name in self.eligible()}, everything)
        for rule, stay in [("job:other-app-caches", {cache, known}), ("job:other-app-logs", {log}), ("job:other-app-web-caches", {web, part}),
                           ("job:vlc-cache", {video}), ("job:sketch-cache", {known}), (f"path:{CACHES}/CAFE\u0301", {cache}), (f"path:{SUPPORT}/new app", {web, part}),
                           (f"path:{CACHES}", {cache, known, video}), ("path:Library", everything)]:
            with self.subTest(rule=rule):
                self.rules(rule)
                self.assertEqual({unicodedata.normalize("NFC", name) for name in self.eligible()}, everything - stay)
                exact = self.json("clean", f"{known}", "--kind", "cache")
                self.assertEqual(exact["eligible"], known not in stay, exact)

    def test_private_or_installed_content_keeps_the_whole_app(self):
        names = ("Preferences", "Profile 1/Secure Preferences", "Cookies", "Report.docx", "a/song.m4a", "sessions/one", "auth.json", "accounts/x", "a/model.gguf", "models/x", "Downloads/x", "outbox/1", "store.realm", "pyvenv.cfg",
                 "Drafts/x", "node_modules/x/index.js", ".git/HEAD", "Local Storage/leveldb/1.log")
        for number, name in enumerate(names):
            self.mac.file(f"{CACHES}/app{number}/data")
            self.mac.file(f"{CACHES}/app{number}/{name}")
        self.mac.file(f"{CACHES}/tool/bin/run").chmod(0o755)
        self.mac.file(f"{SUPPORT}/New App/Code Cache/js/index")
        self.mac.file(f"{SUPPORT}/New App/Code Cache/Letter to Sam")
        self.mac.file(f"{CACHES}/plain/session.js")
        rows = self.rows()
        self.assertEqual([name for number, name in enumerate(names) if rows[f"{CACHES}/app{number}"]["eligible"]], [])
        self.assertEqual({name for name, row in rows.items() if row["eligible"]}, {f"{CACHES}/plain", f"{SUPPORT}/New App/Code Cache/js"})
        self.assertEqual({row["reason"] for row in rows.values() if not row["eligible"]}, {MANUAL})
        self.assertEqual(len(rows), len(names) + 4)
        self.mac.file(f"{CACHES}/com.apple.Notes/data")
        self.assertIn(f"skipped {len(names) + 2} items: ", text := self.run_drift("clean", "--dry-run").stdout)
        self.assertIn(f"{MANUAL} ({len(names) + 1})", text)
        self.assertIn("protected (1)", text)
        before = self.mac.everything()
        self.clean()
        after = self.mac.everything()
        self.assertEqual({name.split("/")[2] for name in before if name.startswith(CACHES + "/") and name not in after}, {"plain"})

    def test_databases_of_unknown_apps_stay(self):
        stores = ("customers.db", "drafts.sqlite", "records.sqlite3", "keychain.sqlite", "settings.sqlite", "offline.db", "Customers.DB-wal", "records.sqlite3-shm", "x.sqlite-journal",
                  "Events.storedata", "box.realm", "000005.ldb", "MANIFEST-000001", "customercache.db", "data.duckdb")
        apps = {}
        for number, name in enumerate(stores):
            for root in (CACHES, LOGS):
                app = f"{root}/com.test.MyTool{number}"
                # Beside a reply cache and ordinary files, at any depth.
                for beside in ("Cache.db", "Cache.db-shm", "Cache.db-wal", "blob.bin", "run.log"):
                    self.mac.file(f"{app}/{beside}")
                apps[f"{app}/{'inner/' if number % 2 else ''}{name}"] = app
            app = f"{SUPPORT}/com.test.MyTool{number}"
            self.mac.file(f"{app}/Code Cache/js/index")
            for folder in ("CachedData", "Code Cache", "Partitions/one/GPUCache", "Partitions/one/CachedData"):
                apps[f"{app}/{folder}/{name}"] = f"{app}/{folder}/{name}"
            apps[f"{app}/CachedData/0123abcd/{name}"] = f"{app}/CachedData/0123abcd"
        for name in stores:
            apps[f"{CACHES}/{name}"] = f"{CACHES}/{name}"
            apps[f"{LOGS}/{name}"] = f"{LOGS}/{name}"
        for name in apps:
            self.mac.file(name, days=120)
        good = {f"{CACHES}/com.test.Good", f"{LOGS}/com.test.Good", f"{CACHES}/Cache.db"} | {f"{SUPPORT}/com.test.MyTool{number}/Code Cache/js" for number in range(len(stores))}
        for root in (CACHES, LOGS):
            for name in ("Cache.db", "Cache.db-shm", "Cache.db-wal", "inner/image_cache.sqlite", "inner/thumbnails.db", "blob", "run.log"):
                self.mac.file(f"{root}/com.test.Good/{name}", days=120)
        self.mac.file(f"{CACHES}/Cache.db", days=120)
        rows = self.rows()
        self.assertEqual({name for name, row in rows.items() if row["eligible"]}, good)
        for name in sorted(set(apps.values())):
            self.assertIn(rows[name]["reason"], (MANUAL, "protected"), name)
        for name in (f"{CACHES}/com.test.MyTool0", f"{LOGS}/com.test.MyTool1", f"{SUPPORT}/com.test.MyTool2/CachedData/records.sqlite3", f"{CACHES}/customers.db"):
            preview = self.json("clean", name, "--kind", "cache")
            self.assertFalse(preview["eligible"] or preview["confirmation"], preview)
        self.clean()
        self.assertEqual([name for name in apps if not (self.home / name).exists()], [])
        self.assertEqual([name for name in good if (self.home / name).exists()], [])

    def test_folders_that_cannot_be_read_are_unknown(self):
        self.mac.file(f"{CACHES}/{NEW}/data")
        shut = self.mac.file(f"{CACHES}/shut/inner/data").parent
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o700)
        rows = self.rows(status=2)
        self.assertTrue(rows[f"{CACHES}/shut"]["unknown"] and not rows[f"{CACHES}/shut"]["eligible"])
        view = self.clean(status=2)
        self.assertIn("Some locations could not be checked", view.text)
        shut.chmod(0o700)
        self.assertTrue((shut / "data").exists())
        self.assertFalse((self.home / CACHES / NEW).exists())

    def test_guarded_folders_of_macos_are_not_opened(self):
        # macOS refuses to list several of these without Full Disk Access.
        for name in ("com.apple.TCC", "AddressBook", "Knowledge", "Slack"):
            folder = self.mac.file(f"{SUPPORT}/{name}/Code Cache/js/index").parents[2]
            folder.chmod(0)
            self.addCleanup(folder.chmod, 0o700)
        self.mac.file(f"{SUPPORT}/New App/Code Cache/js/index")
        report = self.json("clean", status=2)
        # Only the named job of Slack says that it could not look.
        self.assertEqual({row["job"] for row in report["entries"] if row["unknown"]}, {"slack-cache"})
        (self.home / SUPPORT / "Slack").chmod(0o700)
        rows = self.rows()
        self.assertEqual({name for name in rows if "Slack" not in name}, {f"{SUPPORT}/New App/Code Cache/js"})

    def test_links_never_lead_anywhere_else(self):
        self.mac.file("Documents/precious/data")
        (self.home / CACHES).mkdir(parents=True)
        (self.home / CACHES / "link").symlink_to(self.home / "Documents")
        inner = self.mac.file(f"{CACHES}/{NEW}/data").parent
        (inner / "away").symlink_to(self.home / "Documents/precious")
        self.mac.age(inner / "away", 40)
        self.clean()
        self.assertFalse(inner.exists())
        self.assertTrue((self.home / "Documents/precious/data").exists() and (self.home / CACHES / "link").is_symlink())
        # A log folder that was moved elsewhere is not looked at.
        self.mac.file("Elsewhere/New App/data")
        (self.home / LOGS).symlink_to(self.home / "Elsewhere")
        self.assertEqual(self.eligible(), set())

    def test_deno_keeps_its_folder_wherever_it_is(self):
        root = self.mac.file(f"{CACHES}/moved/gen/data").parent.parent
        other = self.mac.file(f"{CACHES}/{NEW}/data")
        (self.home / "alias").symlink_to(root)
        for value in (root, root / "gen", root / "later", self.home / "alias", str(root).replace("moved", "MOVED")):
            with self.subTest(value=str(value)):
                self.env["DENO_DIR"] = str(value)
                self.assertEqual(self.eligible(), {f"{CACHES}/{NEW}"})
        # A relative value could be any folder, so nothing unknown may go.
        self.mac.file(f"{CACHES}/org.videolan.vlc/part.cache")
        for value in ("moved", "~/deno"):
            with self.subTest(value=value):
                self.env["DENO_DIR"] = value
                self.assertEqual(self.eligible(status=2), {f"{CACHES}/org.videolan.vlc/part.cache"})
        self.assertTrue(other.exists())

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

    def test_recent_files_wait(self):
        self.mac.file(f"{CACHES}/{NEW}/old")
        self.mac.file(f"{CACHES}/{NEW}/new", days=0)
        self.assertEqual({row["reason"] for row in self.rows().values()}, {"recently used"})

    def test_exact_path_and_older_kinds(self):
        path = f"{CACHES}/{NEW}"
        data = self.mac.file(f"{path}/data")
        self.mac.file(f"{CACHES}/com.apple.Notes/data")
        self.assertIn("Blocked", self.run_drift("clean", f"{CACHES}/com.apple.Notes", "--kind", "cache").stdout)
        self.assertIn("not a supported cache location", self.run_drift("clean", f"{path}/data", "--kind", "cache").stdout)
        self.assertIn("Blocked", self.run_drift("clean", f"{path}/data", "--kind", "junk").stdout)
        self.assertIn("Blocked", self.run_drift("clean", f"{path}/data", "--kind", "personal").stdout)
        preview = self.json("clean", path, "--kind", "cache")
        self.assertEqual((preview["eligible"], preview["job"]), (True, "other-app-caches"))
        run = self.run_drift("clean", path, "--kind", "cache", "--apply", "--confirm", preview["confirmation"] + "0", "--json")
        self.assertTrue(run.returncode != 0 and data.exists(), run)
        run = self.run_drift("clean", path, "--kind", "cache", "--apply", "--confirm", preview["confirmation"], "--json")
        self.assertEqual((run.returncode, (self.home / path).exists()), (0, False), run)


if __name__ == "__main__":
    unittest.main()
