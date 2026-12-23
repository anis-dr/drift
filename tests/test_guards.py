"""What Clean and every older command must leave alone, compared file by file
before and after a confirmed run on a disposable home. Drift sees the real
processes of this account, so the positive cases name programs that no test
machine has running."""
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from machine import Machine, Session
from test_cli import BINARY

ASK = "to cancel: "
LIMA = "Library/Caches/lima/download/by-url-sha256"
BOX = "Library/Containers"
SUPPORT = "Library/Application Support"
VLC = "Library/Caches/org.videolan.vlc/part.cache"
CHROME = "Library/Caches/Google/Chrome/Default/Cache/Cache_Data/f_000001"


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
        view = Session(self, self.env, BINARY, "clean")
        view.expect(ASK, b"yes\r")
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

    def test_private_content_refuses_the_whole_location(self):
        for number, name in enumerate(("Report.docx", "a/b/Cookies", "Local Storage/x", "a/song.m4a", "key4.db", "deep/.git/HEAD", "Drafts/one", "Budget.xlsx", "mail.emlx")):
            self.mac.file(f"{LIMA}/item{number}/data")
            self.mac.file(f"{LIMA}/item{number}/{name}")
        # An engine folder may hold only names that the engine writes.
        self.mac.file(f"{SUPPORT}/Postman/Cache/Cache_Data/Letter to Sam")
        report = self.json("clean")
        self.assertFalse(any(row["eligible"] for row in report["entries"]))
        self.assertEqual({row["reason"] for row in report["entries"]}, {"holds files that need a manual review"})

    def test_a_container_belongs_to_the_app_that_macos_recorded(self):
        data = f"{BOX}/com.microsoft.Word/Data/Library/Caches/com.microsoft.Word/fsCachedData/0123456789abcdef"
        self.mac.file(data)
        self.assertEqual(self.eligible(status=2), set())
        self.container("com.microsoft.Word", "com.spotify.client")
        self.assertEqual(self.eligible(), set())
        self.assertIn("belongs to another app", self.run_drift("clean", data, "--kind", "cache").stdout)
        self.container("com.microsoft.Word", "com.microsoft.Word")
        self.assertEqual(self.eligible(), {data})
        # Containers named by a UUID say nothing, so they are never listed.
        name = "8F14E45F-CEEA-467F-A8E6-C3D2C1B0A999"
        self.container(name, "com.spotify.client")
        self.mac.file(f"{BOX}/{name}/Data/Library/Caches/com.spotify.client/fsCachedData/0123456789abcdef")
        self.assertEqual(self.eligible(), {data})

    def test_older_kinds_obey_the_same_exclusions_and_age(self):
        """--kind junk once ignored saved exclusions and removed both files."""
        files = {name: self.mac.file(name, days=120) for name in (VLC, CHROME)}
        phrases = {}
        for name in files:
            preview = self.json("clean", name, "--kind", "junk")
            if not preview["eligible"]:
                # Chrome may be open on this Mac. The exclusion decides first.
                self.assertEqual((name, preview["reason"]), (CHROME, "Kept by Clean: app is running"))
            phrases[name] = preview["confirmation"] or f"DELETE {time.time_ns()} {'0' * 64}"
        for excluded in (["vlc-cache", "chrome-cache", VLC, CHROME], ["job:vlc-cache", "job:chrome-cache"], [f"path:{VLC}", f"path:{CHROME}"],
                         ["user-app-cache"], [f"path:{VLC.upper()}", "path:library/caches/google"]):
            self.rules(excluded=excluded)
            before = self.mac.everything()
            for name in files:
                # Clean lists the folder of a Chrome entry, not the entry.
                for kind, reason in (("junk", "Excluded by you"), ("cache", "excluded by you" if name == VLC else "not a supported cache location")):
                    preview = self.json("clean", name, "--kind", kind)
                    self.assertEqual((preview["eligible"], preview["confirmation"], preview["reason"]), (False, None, reason), excluded)
                    run = self.run_drift("clean", name, "--kind", kind, "--apply", "--json", "--confirm", phrases[name])
                    self.assertEqual((run.returncode, json.loads(run.stdout)["accepted"]), (1, False))
            self.assertEqual(self.mac.everything(), before)
        self.assertFalse((self.home / "state").exists())
        self.rules(excluded=[])
        self.mac.age(files[VLC], 0)
        self.assertIn("recently used", self.json("clean", VLC, "--kind", "junk")["reason"])
        self.mac.age(files[VLC], 120)
        preview = self.json("clean", VLC, "--kind", "junk")
        self.assertEqual(self.run_drift("clean", VLC, "--kind", "junk", "--apply", "--json", "--confirm", preview["confirmation"]).returncode, 0)
        self.assertEqual([name for name, path in files.items() if path.exists()], [CHROME])

    def test_every_kind_obeys_a_saved_location(self):
        self.mac.file("Downloads/film.mov")
        self.mac.file(f"{LIMA}/one/data")
        self.assertTrue(self.json("clean", "Downloads/film.mov", "--kind", "personal")["eligible"])
        self.rules(excluded=["path:downloads", f"path:{LIMA}/one/data"])
        self.assertEqual(self.json("clean", "Downloads/film.mov", "--kind", "personal")["reason"], "Excluded by you")
        self.assertEqual(self.eligible(), set())

    def test_settings_that_cannot_be_read_stop_everything(self):
        self.mac.file(f"{LIMA}/one/data")
        path = self.rules(excluded=[])
        before = self.mac.everything()
        for damage in ("dangling", "text", "folder"):
            path.unlink(missing_ok=True)
            if damage == "dangling":
                path.symlink_to(self.home / "nowhere")
            elif damage == "text":
                path.write_text("{")
            else:
                path.mkdir()
            for args in (("clean", "--json"), ("clean",), ("clean", f"{LIMA}/one", "--kind", "cache", "--json")):
                run = self.run_drift(*args)
                self.assertNotEqual(run.returncode, 0, (damage, run))
                self.assertNotIn('"eligible":true', run.stdout)
        self.assertEqual(self.mac.everything(), before)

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


if __name__ == "__main__":
    unittest.main()
