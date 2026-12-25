"""What Clean and every older command must leave alone, compared file by file
before and after a confirmed run on a disposable home. Drift sees the real
processes of this account, so the positive cases name programs that no test
machine has running."""
import ctypes
import json
import plistlib
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from edges import Edges, hurried, library, rule
from machine import Machine, Session
from test_cli import BINARY

LIMA = "Library/Caches/lima/download/by-url-sha256"
BOX = "Library/Containers"
SUPPORT = "Library/Application Support"
VLC = "Library/Caches/org.videolan.vlc/part.cache"


class Guards(unittest.TestCase):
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

    def eligible(self, status=0):
        return {row["relative"] for row in self.json("clean", status=status)["entries"] if row["eligible"]}

    def rules(self, **saved):
        path = self.home / ".config/drift/rules.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.write_text(json.dumps(saved))
        return path

    def journal(self):
        return json.loads((self.home / "state/activity.json").read_text())

    def container(self, folder, owner):
        path = self.home / BOX / folder / ".com.apple.containermanagerd.metadata.plist"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps({"MCMMetadataIdentifier": owner}))

    def clean(self, status=0):
        view = Session(self, hurried(self.env), BINARY, "clean")
        view.choose()
        self.assertEqual(view.finish(), status, view.text)
        return view

    def program(self, name, source=b"#include <unistd.h>\nint main(int count, char **words){sleep(count > 1 ? 0 : 60); return words == 0;}"):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
        subprocess.run(["/usr/bin/clang", *(["-isysroot", str(sdk)] if sdk.exists() else []), "-x", "c", "-", "-o", path], input=source, check=True)
        return path

    def spawn(self, *argv, **options):
        child = subprocess.Popen(argv, **options)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        time.sleep(.5)
        return child

    def test_a_confirmed_run_removes_listed_caches_and_nothing_else(self):
        for app in ("com.microsoft.Word", "com.microsoft.Excel", "com.microsoft.Powerpoint", "com.example.notes"):
            self.container(app, app)
            self.mac.file(f"{BOX}/{app}/Data/tmp/Unsaved Document.docx")
            self.mac.file(f"{BOX}/{app}/Data/Library/Caches/{app}/Unsaved Document.docx")
        for name in ("Cookies", "Local Storage/leveldb/000003.log", "Default/Local Storage/leveldb/1.ldb", "Default/IndexedDB/x/1"):
            self.mac.file(f"{SUPPORT}/Steam/htmlcache/{name}")
            self.mac.file(f"{SUPPORT}/minecraft/webcache2/Default/{name}")
        for name in ("Postman/Local Storage/leveldb/1.log", "Postman/Cookies", "Code/User/settings.json", "Code/Backups/x", "Google/Chrome/Default/History",
                     "Google/Chrome/Default/Service Worker/CacheStorage/x", "Spotify/PersistentCache/Storage/song.file", "Unknown App/Cache/data_0", "Unknown App/Local Storage/x"):
            self.mac.file(f"{SUPPORT}/{name}")
        for name in ("Library/Caches/com.apple.example/data", "Library/Caches/com.spotify.client/Data/song", "Library/Logs/com.apple.example/run.log",
                     "Library/Saved Application State/com.example.savedState/windows.plist", "Library/HTTPStorages/com.example/httpstorages.sqlite",
                     "Library/Group Containers/group.com.example/Library/Caches/x/data", "Documents/thesis.docx", "Movies/film.mov",
                     "machine/Library/Caches/shared.tmp"):
            self.mac.file(name, days=400)
        listed = [f"{LIMA}/image/data", f"{SUPPORT}/Steam/htmlcache/Cache/Cache_Data/data_0", f"{SUPPORT}/Postman/Cache/Cache_Data/f_000001",
                  f"{SUPPORT}/minecraft/webcache2/Default/Code Cache/js/index", f"{BOX}/com.microsoft.Word/Data/Library/Caches/com.microsoft.Word/fsCachedData/8F14E45F-CEEA-467F-A8E6-C3D2C1B0A999"]
        kept = self.mac.everything()
        for name in listed:
            self.mac.file(name, 5000)
        self.clean()
        after = self.mac.everything()
        self.assertEqual({name: row for name, row in after.items() if name in kept}, kept)
        self.assertEqual([name for name in listed if (self.home / name).exists()], [])
        # Only folders that held a listed cache may be left over.
        self.assertTrue(all((self.home / name).is_dir() for name in set(after) - set(kept)))
        self.assertEqual({row["state"] for row in self.journal()}, {"deleted"})
        self.assertEqual(sum(row["completed_entries"] for row in self.journal()), len(listed))

    def test_rules_that_cannot_be_used_stop_every_command(self):
        self.mac.file(f"{LIMA}/one/data")
        self.mac.file(VLC, days=120)
        self.mac.file("Downloads/film.mov")
        (self.home / "Applications").mkdir()
        phrase = f"DELETE {time.time_ns()} {'0' * 64}"
        path = self.rules(excluded=["job:lima-download-cache", "user-app-cache"])
        saved, before = path.read_bytes(), self.mac.everything()
        commands = [("clean",), ("clean", "--json"), ("clean", "--dry-run"), ("clean", "--exclusions"), ("clean", "--exclusions", "--json"), ("purge", "--json"), ("review", "--json"),
                    ("optimize",), ("optimize", "--json"), ("optimize", "--dry-run"), ("uninstall", "--json"), ("apps", "--json"), ("settings",), ("settings", "--json"),
                    ("settings", "--add", "Downloads"), ("settings", "--remove", "Downloads"), ("protect", "Downloads"), ("protect", "--list"), ("junk", "--json"), ("--json",)]
        for args in commands:
            with self.subTest(args=args):
                run = self.run_drift(*args)
                self.assertEqual(run.returncode, 1, run)
                self.assertIn('"user-app-cache"', run.stderr)
        for name, kind in ((f"{LIMA}/one", "cache"), (VLC, "junk"), ("Downloads/film.mov", "personal")):
            for args in (("--json",), ("--apply", "--json", "--confirm", phrase)):
                with self.subTest(name=name, args=args):
                    run = self.run_drift("clean", name, "--kind", kind, *args)
                    self.assertNotEqual(run.returncode, 0, run)
                    self.assertIn("user-app-cache", run.stdout + run.stderr)
                    self.assertNotIn('"eligible":true', run.stdout)
        for args in (("clean",), ("clean", "--exclusions"), ()):
            view = Session(self, self.env, BINARY, *args)
            self.assertEqual(view.finish(), 1, view.text)
            self.assertIn('"user-app-cache"', view.text)
        self.assertEqual((path.read_bytes(), self.mac.everything()), (saved, before))
        self.assertFalse((self.home / "state").exists())

    def test_a_tool_inside_an_interpreter_counts_as_running(self):
        composer, pods = ".composer/cache/repo", "Library/Caches/CocoaPods/Pods"
        self.mac.file(f"{composer}/data")
        self.mac.file(f"{pods}/data")
        self.mac.file(".npm/_cacache/index-v5/ab/data")
        scripts = [self.home / "tools" / name for name in ("composer.phar", "npm-cli.js")]
        for script in scripts:
            script.parent.mkdir(exist_ok=True)
            script.write_text("import time\ntime.sleep(60)\n")
        # npm itself may be running on this Mac already.
        self.assertEqual(self.eligible() - {".npm/_cacache/index-v5"}, {composer, pods})
        children = [self.spawn(sys.executable, script) for script in scripts]
        self.assertEqual(self.eligible(), {pods})
        for child in children:
            child.kill()
            child.wait()
        # A script that was read and closed still belongs to its process.
        inner = self.home / pods / "run.py"
        inner.write_text(scripts[0].read_text())
        self.mac.age(inner, 40)
        self.spawn(sys.executable, inner)
        self.assertEqual(self.eligible() - {".npm/_cacache/index-v5"}, {composer})

    def test_a_program_that_was_replaced_while_running_is_still_known(self):
        """An update replaces the file, a removal takes it away. The last step
        leaves one process that nobody can identify, so for a moment every
        other Drift on this account is unsure as well."""
        target = f"{SUPPORT}/BrowserOS/GrShaderCache/data_0"
        self.mac.file(target)
        self.assertEqual(self.eligible(), {target})

        def started(name, *start, gone=False, **options):
            path = self.program(name)
            # macOS checks a new program after its first start and ends one
            # whose file is gone by then. Let that finish first.
            subprocess.run([path, "0"], check=True)
            child = self.spawn(*(start or (path,)), **options)
            copy = path.with_name("copy")
            copy.write_bytes(path.read_bytes())
            copy.replace(path)
            if gone:
                path.unlink()
            return child

        for gone in (False, True):
            child = started("bin/BrowserOS", gone=gone)
            self.assertIsNone(child.poll())
            self.assertEqual(self.eligible(), set())
            child.kill()
            child.wait()
        # Started by a relative name: any owner may be that process.
        child = started("bin/thing", "./thing", gone=True, cwd=self.home / "bin")
        self.assertIsNone(child.poll())
        report = self.json("clean", status=2)
        self.assertFalse(report["complete"])
        self.assertEqual([(row["eligible"], row["reason"]) for row in report["entries"]], [(False, "could not check running apps")])

    def test_processes_that_come_and_go_do_not_hide_the_others(self):
        self.mac.file(f"{LIMA}/one/data")
        churn = [self.spawn("/bin/sh", "-c", "while :; do /usr/bin/true; /bin/sh -c 'exec /bin/ls / >/dev/null'; done") for _ in range(3)]
        for _ in range(12):
            self.assertEqual(self.eligible(), {f"{LIMA}/one"})
        self.assertTrue(all(child.poll() is None for child in churn))

    def test_a_process_that_macos_describes_late_is_waited_for(self):
        """launchd was seen to start a service that refused for 367 ms."""
        self.mac.file(f"{LIMA}/one/data")
        child = self.spawn(self.program("bin/service"))
        env = self.env
        self.env = Edges(self, env, rule("inspect", child.pid, 0, "starting", 700)).env
        self.assertEqual(self.eligible(), {f"{LIMA}/one"})
        # One that never answers is not waited for again and again.
        self.env = Edges(self, env, rule("inspect", child.pid, 0, "starting")).env
        began = time.monotonic()
        report = self.json("clean", status=2)
        self.assertLess(time.monotonic() - began, 8)
        self.assertEqual([(row["eligible"], row["reason"]) for row in report["entries"]], [(False, "could not check running apps")])


if __name__ == "__main__":
    unittest.main()
