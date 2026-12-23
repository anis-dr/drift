"""Only disposable macOS fixtures. No mounted images, user apps or live cloud access."""
import json
import os
from pathlib import Path
import plistlib
import pty
import re
import select
import subprocess
import time
import unittest
import zipfile

from terminal_session import Terminal
import test_storage
from test_cli import BINARY


class Permanent(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory

    def preview(self, path, kind, *extra):
        return json.loads(self.cli("clean", path, "--kind", kind, *extra, "--json"))

    def confirm(self, path, kind, *extra, during=None, answer=None, interrupt=None):
        master, slave = pty.openpty()
        self.addCleanup(os.close, slave)
        self.addCleanup(os.close, master)
        with subprocess.Popen([BINARY, "clean", path, "--kind", kind, *extra, "--apply"],
                              env=self.env, stdin=slave, stdout=slave, stderr=slave) as proc:
            try:
                review = b""
                while b"to cancel" not in review:
                    self.assertTrue(select.select([master], [], [], 8)[0], review[-1000:])
                    review += os.read(master, 4096)
                phrase = re.search(rb"Type (DELETE \d+)", review)[1]
                self.assertIn(b"irreversible", review)
                self.assertIn(os.fsencode(self.root / path), review)
                if during:
                    during()
                os.write(master, (phrase if answer is None else answer) + b"\n")
                if interrupt:
                    interrupt(proc)
                return proc.wait(timeout=20)
            finally:
                if proc.poll() is None:
                    proc.kill()

    def archive(self, name="Downloads/App.zip"):
        path = self.make(name)
        with zipfile.ZipFile(path, "w") as output:
            output.writestr("Test.app/Contents/Info.plist", "installer fixture")
        return path

    def test_installer_evidence_and_noninteractive_refusals(self):
        self.archive()
        for name in ("Downloads/plain.zip", "Downloads/plain.dmg", "Downloads/plain.pkg",
                     "Downloads/plain.iso", "Downloads/fake.pkg/sub.zip"):
            self.make(name).write_bytes(b"not an installer")
            self.assertFalse(self.preview(name, "installer")["eligible"])
        path = "Downloads/App.zip"
        self.assertTrue(self.preview(path, "installer")["eligible"])
        self.cli("clean", path, "--kind", "installer", "--apply", status=1)
        self.cli("clean", path, "--kind", "installer", "--apply", "--json", status=1)
        self.assertEqual(self.confirm(path, "installer", answer=b""), 1)
        self.assertFalse((self.state / "activity.json").exists())
        self.assertEqual(self.confirm(path, "installer"), 0)
        self.assertFalse((self.root / path).exists())
        self.assertFalse(list(self.trash.iterdir()))
        row, = json.loads(self.cli("receipts", "--json"))
        self.assertEqual((row["action"], row["state"]), ("delete", "deleted"))
        for key in ("before_available_bytes", "after_available_bytes"):
            self.assertGreater(row[key], 0)

    def test_real_flat_package_without_installing(self):
        folder = self.root / "Desktop"
        folder.mkdir()
        payload = self.home / "payload"
        payload.mkdir()
        (payload / "sample").write_text("fixture")
        target = folder / "Test.pkg"
        subprocess.run(["/usr/bin/pkgbuild", "--root", payload, "--identifier", "org.driftfixture.sample",
                        "--version", "1", target], check=True, env=self.env, capture_output=True)
        plan = self.preview("Desktop/Test.pkg", "installer")
        self.assertTrue(plan["eligible"], plan)
        with target.open("rb"):
            self.assertFalse(self.preview("Desktop/Test.pkg", "installer")["eligible"])
        self.assertEqual(self.confirm("Desktop/Test.pkg", "installer"), 0)

    def test_local_download_guard_and_replacement(self):
        path = "Downloads/notes.txt"
        file = self.make(path)
        file.write_text("only copy")
        self.cli("clean", ".Trash/Downloads/book.txt", "--kind", "personal", "--json", status=1)
        for name in ("Downloads/Docker.raw", "Dropbox/Downloads/book.txt", "Downloads/keys.pem",
                     "Downloads/Archive.photoslibrary/book.pdf", "Downloads/.gnupg/a.txt", "Downloads/b.backup/a.txt"):
            self.make(name).write_text("do not touch")
            self.assertFalse(self.preview(name, "personal")["eligible"])
        safe = self.home / "safe"
        safe.write_text("unreviewed")
        def replace():
            file.rename(self.home / "before")
            file.symlink_to(safe)
        self.assertEqual(self.confirm(path, "personal", during=replace), 1)
        self.assertEqual(safe.read_text(), "unreviewed")
        self.assertTrue(file.is_symlink())
        file.unlink()
        os.link(safe, file)
        self.assertFalse(self.preview(path, "personal")["eligible"])

    def test_app_cache_logs_and_temp(self):
        self.root = self.home
        self.env["DRIFT_ROOT"] = str(self.home)
        for name, days in (("Library/Caches/org.videolan.vlc/a.cache", 1), ("Library/Logs/VLC/run.log", 31)):
            file = self.make(name)
            file.write_text("fixture")
            fresh = self.preview(name, "junk")
            self.assertFalse(fresh["eligible"])
            self.assertIn("recently used", fresh["reason"])
            then = time.time() - 86400 * days
            os.utime(file, (then, then))
            plan = self.preview(name, "junk")
            self.assertTrue(plan["eligible"], plan)
            self.assertEqual(self.confirm(name, "junk"), 0)
        for name in ("Library/Logs/Other/run.log", "Library/Caches/org.videolan.vlc/tmp/a.tmp"):
            os.utime(self.make(name), (0, 0))
            self.assertFalse(self.preview(name, "junk")["eligible"])

    def test_duplicate_requires_unchanged_survivor(self):
        path, other = "Downloads/one.txt", "Downloads/two.txt"
        file = self.make(path)
        keeper = self.make(other)
        for item in (file, keeper):
            item.write_bytes(b"equal contents")
        args = (path, "duplicate", "--keep", other)
        plan = self.preview(*args)
        self.assertTrue(plan["eligible"], plan)
        self.assertEqual(self.confirm(*args, during=lambda: keeper.write_bytes(b"equal contents")), 1)
        self.assertTrue(file.exists())
        self.assertEqual(self.confirm(*args), 0)
        self.assertFalse(file.exists())
        self.assertEqual(keeper.read_bytes(), b"equal contents")

    def test_application_and_exclusive_cache(self):
        self.root = self.home
        self.env["DRIFT_ROOT"] = str(self.home)
        app = "Applications/Paint.app"
        contents = self.home / app / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        binary = contents / "MacOS/Paint"
        binary.write_bytes(Path("/bin/sleep").read_bytes())
        binary.chmod(0o755)
        info = contents / "Info.plist"
        info.write_bytes(plistlib.dumps(dict(CFBundlePackageType="APPL", CFBundleIdentifier="org.driftfixture.Paint",
                                             CFBundleExecutable="Paint", CFBundleVersion="1")))
        cache = "Library/Caches/org.driftfixture.Paint"
        self.make(cache + "/CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n")
        self.make(cache + "/blob.cache").write_bytes(b"cache")
        for path, kind in [(app, "app"), (cache, "app-data")]:
            plan = self.preview(path, kind)
            self.assertTrue(plan["eligible"], plan)
        self.assertEqual(self.confirm(cache, "app-data", during=lambda: info.touch()), 1)
        sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
        compile_args = ["-isysroot", str(sdk)] if sdk.exists() else []
        subprocess.run(["/usr/bin/clang", *compile_args, "-x", "c", "-", "-o", binary],
                       input=b"#include <unistd.h>\nint main(void){sleep(30);}", check=True, env=self.env)
        with subprocess.Popen([binary], env=self.env) as running:
            try:
                self.assertFalse(self.preview(app, "app")["eligible"])
                self.assertFalse(self.preview(cache, "app-data")["eligible"])
            finally:
                running.terminate()
        self.assertEqual(self.confirm(cache, "app-data"), 0)
        self.assertTrue(info.exists())
        self.assertEqual(self.confirm(app, "app"), 0)
        self.assertFalse((self.home / app).exists())

    def test_failed_intent_does_not_delete(self):
        path = "Downloads/a.txt"
        self.make(path).write_text("keep")
        def obstruct():
            (self.state / "activity.json").mkdir(parents=True)
        self.assertEqual(self.confirm(path, "personal", during=obstruct), 1)
        self.assertEqual((self.root / path).read_text(), "keep")

    def cache(self):
        path = "app/.pytest_cache"
        self.make(path + "/CACHEDIR.TAG").write_text("tag")
        self.make("app/.gitignore").write_text(".pytest_cache/\n")
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "app"], check=True, env=self.env)
        for n in range(120):
            self.make(path + f"/file{n}").write_text("fixture")
        self.inventory()
        return path

    def test_a_file_opened_during_removal_stops_the_rest(self):
        path = self.cache()
        held = []
        def interrupt(proc):
            deadline = time.monotonic() + 15
            while (self.root / path / "file0").exists():
                self.assertLess(time.monotonic(), deadline)
            held.append((self.root / path / "file99").open("rb"))
        self.addCleanup(lambda: [stream.close() for stream in held])
        self.assertEqual(self.confirm(path, "project", interrupt=interrupt), 2)
        self.assertEqual(held[0].read(), b"fixture")
        self.assertTrue((self.root / path / "file99").exists())
        row, = json.loads(self.cli("receipts", "--json"))
        self.assertEqual(row["state"], "partial")
        self.assertIn("in use", row["reason"])
        self.assertLess(0, row["completed_entries"])
        self.assertLess(row["completed_entries"], row["reviewed_entries"])

    def test_interruption_never_resumes(self):
        path = self.cache()
        def interrupt(proc):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if not (self.root / path / "file0").exists():
                    proc.kill()
                    return
                time.sleep(.001)
            self.fail("No completed member")
        self.assertLess(self.confirm(path, "project", interrupt=interrupt), 0)
        remaining = sorted((self.root / path).iterdir())
        self.assertTrue(remaining)
        row, = json.loads(self.cli("receipts", "--json"))
        self.assertEqual(row["state"], "unknown")
        self.cli("review", "--json")
        self.assertEqual(sorted((self.root / path).iterdir()), remaining)

    def test_late_arrival_yields_partial(self):
        path = self.cache()
        late = self.root / path / "new"
        def add(proc):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if not (self.root / path / "file0").exists():
                    late.write_text("unreviewed")
                    return
                time.sleep(.001)
            self.fail("No completed member")
        self.assertEqual(self.confirm(path, "project", interrupt=add), 2)
        self.assertEqual(late.read_text(), "unreviewed")
        row, = json.loads(self.cli("receipts", "--json"))
        self.assertEqual(row["state"], "partial")
        self.assertGreater(row["completed_entries"], 0)

    def test_mixed_guided_review_and_deselect(self):
        self.archive()
        self.make("Downloads/note.txt").write_text("note")
        view = Terminal(self, self.env, BINARY, rows=26)
        view(until="➤ 1. Clean")
        view(b"m", until="› Storage")
        page = view(b"j\r", until="v review")
        self.assertIn("0 selected", page)
        self.assertIn("Installers", page)
        page = view(b"\r", until="Space mark")
        self.assertIn("App.zip", page)
        self.assertIn("Ready", page)
        view(b" ", until="1 selected")
        view(b" ", until="0 selected")
        view(b" ", until="1 selected")
        view(b"\t", until="note.txt")
        view(b" ", until="2 selected")
        view(b"v", until="Deselect")
        view(b"G\r", until="1 selected")
        view(b"q", until="v review")
        view(b" ", until="2 selected")
        view(b"v", until="Deselect")
        back = view(b"\x1b", until="v review")
        self.assertIn("2 selected", back)
        self.assertIn("Marked", back)
        view(b"v", until="Final review")
        review = view(b"j\r", until="to confirm")
        for name in ("App.zip", "note.txt"):
            self.assertIn(name, review)
        phrase = re.search(r"Type (DELETE \d+)", review)[1]
        view(phrase.encode() + b"\r", until="includes other activity")
        view(b"q", until="Analyze")
        view(b"q")
        self.assertEqual(list((self.root / "Downloads").iterdir()), [])


    def test_saved_locations_share_review_without_sharing_eligibility(self):
        other = self.home / "other"
        a = self.make("Downloads/a.txt")
        b = other / "Downloads/b.txt"
        b.parent.mkdir(parents=True)
        for f in (a, b):
            f.write_text("fixture")
        self.env.pop("DRIFT_ROOT")
        for root in (self.root, other):
            self.cli("settings", "--add", root)
        view = Terminal(self, self.env, BINARY, "review", rows=42)
        view(until="Choose a location")
        view(b"\r", until="Switch location")
        view(b"\r", until="Space mark")
        view(b" ", until="1 selected")
        view(b"l", until="Choose a location")
        view(b"j\r", until="Switch location")
        view(b"\r", until="Space mark")
        view(b" ", until="2 selected")
        view(b"v", until="Final review")
        review = view(b"j\r", until="to confirm")
        self.assertIn("a.txt", review)
        self.assertIn("b.txt", review)
        self.cli("protect", other)
        phrase = re.search(r"Type (DELETE \d+)", review)[1]
        view(phrase.encode() + b"\r", until="skipped")
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())
        view(b"q")

    def test_sensitive_descendants_and_nested_protection(self):
        path = self.cache()
        for child in ("Docker.qcow2", ".gnupg/pubring", "Keychains/key", "com.docker.docker/Data/vms/image"):
            self.make(path + "/" + child)
            self.assertFalse(self.preview(path, "project")["eligible"])
            child_root = self.root / path / child.split("/")[0]
            child_root.rename(self.home / child_root.name)
        self.inventory()
        self.assertEqual(self.confirm(path, "project", during=lambda: self.cli("protect", self.root / path)), 1)
        self.assertTrue((self.root / path / "file1").is_file())


    def test_udif_requires_positive_unattached_evidence(self):
        import ctypes

        raw = self.home / "blank.dmg"
        target = self.home / "compressed.dmg"
        for args in (["create", "-size", "1m", "-layout", "NONE", raw],
                     ["convert", raw, "-format", "UDZO", "-o", target]):
            subprocess.run(["/usr/bin/hdiutil", *args], check=True, capture_output=True, env=self.env)
        library = self.home / "format.dylib"
        sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
        compile_args = ["-isysroot", str(sdk)] if sdk.exists() else []
        source = Path(__file__).resolve().parents[1] / "src/platform/installer.m"
        subprocess.run(["/usr/bin/clang", *compile_args, "-dynamiclib", "-framework", "Foundation",
                        source, "-lz", "-o", library], check=True, env=self.env)
        inspect = ctypes.CDLL(str(library)).drift_installer
        inspect.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint64, ctypes.c_uint64,
                            ctypes.c_uint64, ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t]

        def check(file, evidence):
            st = file.stat()
            path = os.fsencode(file)
            data = plistlib.dumps(evidence)
            return inspect(path, len(path), st.st_dev, st.st_ino, st.st_size, 1, data, len(data))

        self.assertEqual(check(target, {"images": []}), 1)
        self.assertEqual(check(target, {"images": [{"image-path": str(target)}]}), 0)
        self.assertEqual(check(target, {}), 0)
        self.assertEqual(check(raw, {"images": []}), 0)


    def test_switched_location_loads_its_project_inventory(self):
        other = self.home / "second"
        other.mkdir()
        self.env.pop("DRIFT_ROOT")
        for folder in (self.root, other):
            self.cli("settings", "--add", folder)
        project = other / "repo"
        cache = project / ".pytest_cache"
        cache.mkdir(parents=True)
        (cache / "CACHEDIR.TAG").write_text("tag")
        (project / ".gitignore").write_text(".pytest_cache/\n")
        subprocess.run(["/usr/bin/git", "init", "-q", project], check=True, env=self.env)
        self.cli("scan", "--json")
        view = Terminal(self, self.env, BINARY, "review", rows=40)
        view(until="Choose a location")
        view(b"\r", until="Switch location")
        view(b"l", until="Choose a location")
        view(b"j\r", until="Switch location")
        view(b"\r", until="Space mark")
        view(b" ", until="1 selected")
        view(b"v", until="Final review")
        prompt = view(b"j\r", until="to confirm")
        self.assertIn("repo/.pytest_cache", prompt)
        view(b"\r", until="Cancelled")
        view(b"q", until="0 selected")
        view(b"q")
        self.assertTrue(cache.exists())

    def test_interrupted_group_marks_unattempted_paths(self):
        path = self.cache()
        other = "second/.pytest_cache"
        self.make(other + "/CACHEDIR.TAG").write_text("tag")
        self.make("second/.gitignore").write_text(".pytest_cache/\n")
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "second"], check=True, env=self.env)
        self.inventory()
        view = Terminal(self, self.env, BINARY, "purge")
        view(until="Project artifacts")
        view(b" j ", until="2 selected")
        prompt = view(b"v", until="to confirm")
        phrase = re.search(r"Type (DELETE \d+)", prompt)[1]
        pid = int(subprocess.check_output([*view.tmux, "display-message", "-p", "#{pane_pid}"]))
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        deadline = time.monotonic() + 12
        while (self.root / path / "file0").exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.001)
        os.kill(pid, 9)
        rows = json.loads(self.cli("receipts", "--json"))
        self.assertEqual([row["state"] for row in rows], ["unknown", "not attempted"])
        self.assertTrue((self.root / other / "CACHEDIR.TAG").is_file())
