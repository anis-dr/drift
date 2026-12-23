"""One location under every name that macOS accepts for it. Each case renames,
retypes or aliases real files in a disposable home, and compares the whole home
before and after a confirmed run that did remove its positive control."""
import json
import os
import subprocess
import time
import unicodedata
import unittest

import test_guards
from machine import Session
from test_cli import BINARY

ASK = test_guards.ASK
LIMA = test_guards.LIMA
VLC = "Library/Caches/org.videolan.vlc"
SAVED = f"{VLC}/test-\u00c9t\u00e9.cache"
SPELLINGS = [f"{VLC}/test-\u00c9t\u00e9.cache", f"{VLC}/test-\u00e9t\u00e9.cache", f"{VLC}/TEST-\u00e9T\u00c9.cache",
             unicodedata.normalize("NFD", f"{VLC}/test-\u00c9t\u00e9.cache"), unicodedata.normalize("NFD", f"library/caches/ORG.videolan.vlc/test-\u00e9t\u00e9.cache")]


class Places(unittest.TestCase):
    setUp = test_guards.Guards.setUp
    run_drift = test_guards.Guards.run_drift
    json = test_guards.Guards.json
    eligible = test_guards.Guards.eligible
    rules = test_guards.Guards.rules
    clean = test_guards.Guards.clean
    journal = test_guards.Guards.journal

    def pick(self, search):
        """Save one exclusion with the list that Clean opens for e."""
        view = Session(self, self.env, BINARY, "clean")
        view.expect(ASK, b"e\r").expect("Enter save", b"/" + search.encode() + b"\r")
        time.sleep(.4)
        os.write(view.fd, b" ")
        view.expect("\u25cf")
        os.write(view.fd, b"\r")
        view.expect(ASK, b"\r")
        self.assertEqual(view.finish(), 0)

    def refused(self, name, reason=None):
        """No kind offers this name, and none accepts an answer for it."""
        for kind in ("cache", "junk"):
            preview = self.json("clean", name, "--kind", kind, status=None)
            self.assertEqual((preview["eligible"], preview["confirmation"]), (False, None), (name, kind, preview))
            if reason:
                self.assertIn(reason, preview["reason"].lower(), (name, kind))
            run = self.run_drift("clean", name, "--kind", kind, "--apply", "--json", "--confirm", f"DELETE {time.time_ns()} {'0' * 64}")
            self.assertEqual((run.returncode, json.loads(run.stdout)["accepted"]), (1, False), run)

    def json(self, *args, status=0):
        run = self.run_drift(*args, "--json")
        if status is not None:
            self.assertEqual(run.returncode, status, run)
        return json.loads(run.stdout)

    def test_a_picked_file_stays_under_every_spelling(self):
        picked = self.mac.file(SAVED, days=160)
        self.mac.file(f"{VLC}/other.cache", days=160)
        self.pick("test-")
        self.assertEqual(self.json("clean", "--exclusions"), [f"path:{SAVED}"])
        self.assertEqual(self.eligible(), {f"{VLC}/other.cache"})
        inode, body = picked.stat().st_ino, picked.read_bytes()
        for number, name in enumerate((SPELLINGS[1], SPELLINGS[3], SPELLINGS[2], SPELLINGS[0])):
            path = self.home / name
            picked.rename(path)
            # The volume agrees that every one of them is this file.
            self.assertEqual({(self.home / other).stat().st_ino for other in SPELLINGS}, {inode})
            for other in SPELLINGS:
                self.refused(other)
            # The name that is on disk meets the rule itself, not only the
            # check for its spelling.
            self.refused(name, "excluded by you")
            control = self.mac.file(f"{VLC}/control-{number}.cache", days=160)
            self.assertIn(f"{VLC}/{control.name}", self.eligible())
            self.assertFalse(any("test-" in row.lower() for row in self.eligible()))
            self.clean()
            self.assertFalse(control.exists())
            self.assertEqual((path.stat().st_ino, path.read_bytes()), (inode, body))
            picked = path
        # Another file that takes the name is covered as well.
        picked.unlink()
        for name in SPELLINGS[:4]:
            new = self.mac.file(name, days=160)
            self.assertEqual(self.eligible(), set())
            self.refused(name, "excluded by you")
            new.unlink()

    def test_rules_reach_ancestors_descendants_and_aliases(self):
        folder = f"{LIMA}/\u00c9t\u00e9"
        inner = self.mac.file(f"{folder}/D\u00e9j\u00e0/data")
        other = f"{LIMA}/other"
        self.mac.file(f"{other}/data")
        (self.home / "shortcut").symlink_to(self.home / folder)
        (self.home / "loop").symlink_to("loop")
        kept = inner.read_bytes()
        nfd = unicodedata.normalize("NFD", folder)
        for rule in (f"path:{nfd}", f"path:{nfd}/de\u0301ja\u0300/DATA", f"path:{folder.upper()}/later/file", f"path:shortcut/d\u00e9j\u00c0", "path:SHORTCUT",
                     f"{nfd}/de\u0301ja\u0300", folder.lower()):
            self.rules(excluded=[rule])
            self.assertEqual(self.eligible(), {other}, rule)
            self.refused(folder, "excluded by you")
            self.refused(f"{folder}/D\u00e9j\u00e0/data")
        for rule in (f"path:{LIMA.upper()}", "path:library", "job:lima-download-cache", "lima-download-cache", "user-app-cache"):
            self.rules(excluded=[rule])
            self.assertEqual(self.eligible(), set(), rule)
            self.refused(folder, "excluded by you")
        # A longer name and a missing accent are other places.
        self.rules(excluded=[f"path:{folder}s", f"path:{LIMA}/Ete", "path:elsewhere"])
        self.assertEqual(self.eligible(), {folder, other})
        self.rules(excluded=[f"path:shortcut/d\u00e9j\u00c0"])
        self.clean()
        self.assertEqual(inner.read_bytes(), kept)
        self.assertFalse((self.home / other).exists())

    def test_an_exact_path_needs_the_stored_name(self):
        name = f"{LIMA}/\u00c9t\u00e9"
        path = self.mac.file(f"{name}/data")
        for other in (unicodedata.normalize("NFD", name), name.lower(), name.upper()):
            self.assertTrue((self.home / other).samefile(path.parent))
            self.refused(other)
        film = self.mac.file("Downloads/\u00c9t\u00e9.mov")
        for other in ("Downloads/\u00e9t\u00c9.mov", "Downloads/E\u0301te\u0301.mov", "downloads/\u00c9t\u00e9.mov"):
            self.assertIn("exact name", self.json("clean", other, "--kind", "personal")["reason"])
        self.assertTrue(self.json("clean", "Downloads/\u00c9t\u00e9.mov", "--kind", "personal")["eligible"])
        self.rules(excluded=["path:downloads/E\u0301te\u0301.MOV"])
        self.assertEqual(self.json("clean", "Downloads/\u00c9t\u00e9.mov", "--kind", "personal")["reason"], "Excluded by you")
        preview = self.json("clean", name, "--kind", "cache")
        self.assertEqual(self.run_drift("clean", name, "--kind", "cache", "--apply", "--json", "--confirm", preview["confirmation"]).returncode, 0)
        self.assertEqual((path.exists(), film.exists()), (False, True))

    def test_a_late_exclusion_counts_under_another_spelling(self):
        picked = self.mac.file(SAVED, days=160)
        control = self.mac.file(f"{LIMA}/one/data")
        view = Session(self, self.env, BINARY, "clean")
        view.expect(ASK)
        self.rules(excluded=[f"path:{SPELLINGS[4]}"])
        os.write(view.fd, b"yes\r")
        self.assertEqual(view.finish(), 2)
        self.assertIn("excluded by you", view.text)
        self.assertEqual((picked.exists(), control.exists()), (True, False))
        self.assertEqual({row["state"] for row in self.journal()}, {"kept", "deleted"})
        name = f"{LIMA}/\u00c9t\u00e9"
        self.mac.file(f"{name}/data")
        self.rules(excluded=[])
        phrase = self.json("clean", name, "--kind", "cache")["confirmation"]
        self.rules(excluded=[f"path:{unicodedata.normalize('NFD', name.lower())}"])
        self.assertEqual(self.run_drift("clean", name, "--kind", "cache", "--apply", "--json", "--confirm", phrase).returncode, 1)
        self.assertTrue((self.home / name / "data").exists())

    def test_protected_folders_and_state_under_another_name(self):
        name = f"{LIMA}/\u00c9t\u00e9"
        self.mac.file(f"{name}/inner/data")
        self.mac.file(f"{LIMA}/other/data")
        inner = self.home / name / "inner"
        for path, inode in ((unicodedata.normalize("NFD", str(inner)).replace("inner", "INNER"), 1), (str(self.home / "moved"), inner.stat().st_ino), (str(inner).lower(), 1)):
            self.rules(protected=[{"path": path, "device": inner.stat().st_dev, "inode": inode}])
            self.assertEqual(self.eligible(), {f"{LIMA}/other"}, path)
            self.refused(name)
        self.rules(protected=[])
        self.env["DRIFT_STATE_DIR"] = str(self.home / LIMA / "E\u0301te\u0301/INNER/later")
        self.assertEqual(self.eligible(), {f"{LIMA}/other"})
        self.refused(name)

    def test_a_rule_that_cannot_be_compared_stops_the_run(self):
        self.mac.file(f"{LIMA}/one/data")
        locked = self.home / "locked"
        (locked / "inside").mkdir(parents=True)
        self.addCleanup(locked.chmod, 0o700)
        self.rules(excluded=["path:locked/inside/link"])
        self.assertEqual(self.eligible(), {f"{LIMA}/one"})
        before = self.mac.everything()
        locked.chmod(0)
        report = self.json("clean", status=2)
        self.assertEqual([(row["eligible"], row["unknown"], row["reason"]) for row in report["entries"]], [(False, True, "could not check exclusions")])
        self.assertFalse(report["complete"])
        self.assertTrue(self.json("clean", f"{LIMA}/one", "--kind", "cache", status=2)["unknown"])
        preview = self.json("clean", f"{LIMA}/one/data", "--kind", "junk", status=None)
        self.assertEqual((preview["eligible"], preview["confirmation"]), (False, None))
        run = self.run_drift("clean")
        self.assertEqual(run.returncode, 2)
        self.assertNotIn("Permanently remove", run.stdout)
        locked.chmod(0o700)
        self.assertEqual(self.mac.everything(), before)

    def test_installed_programs_are_never_a_cache(self):
        """Whether npm runs on this Mac cannot matter here: a refused cache is
        listed with its reason, and these places are not listed at all."""
        program = ".npm/_npx/0a1b2c3d4e5f6071"
        memory = f"{program}/node_modules/@modelcontextprotocol/server-memory/dist/memory.jsonl"
        folders = [program, "Library/Caches/Yarn/v6/npm-left-pad-1.0.0-0123/node_modules/left-pad", ".bun/install/cache/left-pad@1.0.0",
                   ".cache/node/corepack/v1/pnpm/9.0.0", "Library/Caches/typescript/5.9/node_modules/@types/node", ".cache/typescript/5.9"]
        for name in [memory] + [f"{folder}/index.js" for folder in folders]:
            self.mac.file(name, days=400)
        # A listed cache that holds an installed package is refused whole.
        self.mac.file(f"{LIMA}/one/node_modules/tool/data", days=400)
        self.mac.file(f"{LIMA}/two/data", days=400)
        for name in (".npm/_cacache/index-v5/ab/data", ".npm/_logs/a.log", ".npm/_prebuilds/a.tgz"):
            self.mac.file(name, days=400)
        report = self.json("clean")
        listed = {row["relative"]: row for row in report["entries"]}
        self.assertEqual({name for name in listed if not name.startswith(LIMA)}, {".npm/_cacache/index-v5", ".npm/_logs/a.log", ".npm/_prebuilds/a.tgz"})
        self.assertEqual(listed[f"{LIMA}/one"]["reason"], "holds files that need a manual review")
        self.assertTrue(listed[f"{LIMA}/two"]["eligible"])
        for name in [".npm/_npx", memory, f"{program}/node_modules"] + folders:
            self.refused(name)
            for kind in ("personal", "project"):
                self.assertFalse(self.json("clean", name, "--kind", kind, status=None).get("eligible", False), (name, kind))
        kept = {name: row for name, row in self.mac.everything().items() if not name.startswith((LIMA, ".npm/_cacache", ".npm/_logs", ".npm/_prebuilds"))}
        self.clean()
        after = self.mac.everything()
        self.assertEqual({name: after.get(name) for name in kept}, kept)
        self.assertFalse((self.home / LIMA / "two").exists())
        for rule in ("npm-cache", "job:npm-cache"):
            self.rules(excluded=[rule])
            self.assertFalse(any(row["relative"].startswith(".npm") for row in self.json("clean")["entries"]))
            for name in (memory, ".npm/_cacache/index-v5"):
                self.refused(name)
            self.assertEqual(self.json("clean", program, "--kind", "personal")["reason"], "Excluded by you")

    def test_an_npx_install_is_no_project(self):
        """The same tree with the same records, once as somebody's project and
        once where npx installed it."""
        def install(folder, more):
            manifest = {"name": "app", "dependencies": {"pkg": "1.0.0"}}
            package = {"version": "1.0.0", "resolved": "https://registry.npmjs.org/pkg/-/pkg-1.0.0.tgz", "integrity": "sha512-" + "A" * 86 + "=="}
            for name, value in ((f"{folder}/package.json", {**manifest, **more}), (f"{folder}/node_modules/pkg/package.json", {"name": "pkg", "version": "1.0.0"}),
                                (f"{folder}/package-lock.json", {"name": "app", "lockfileVersion": 3, "packages": {"": manifest, "node_modules/pkg": package}}),
                                (f"{folder}/node_modules/.package-lock.json", {"name": "app", "lockfileVersion": 3, "packages": {"node_modules/pkg": package}})):
                path = self.mac.file(name)
                path.write_text(json.dumps(value))
            (self.home / folder / ".gitignore").write_text("node_modules/\n")
            subprocess.run(["/usr/bin/git", "init", "-q", self.home / folder], check=True, env=self.env)

        install("work/app", {})
        install("work/npx", {"_npx": {"packages": ["pkg"]}})
        install(".npm/_npx/0a1b2c3d4e5f6071", {})
        self.assertTrue(self.json("clean", "work/app/node_modules")["eligible"])
        self.assertFalse(self.json("clean", "work/npx/node_modules")["eligible"])
        preview = self.json("clean", ".npm/_npx/0a1b2c3d4e5f6071/node_modules")
        self.assertEqual((preview["eligible"], preview["reason"]), (False, "Holds installed programs. Remove them with the tool that installed them."))
        self.assertEqual([row["plan"]["target"] for row in self.json("purge") if row["plan"]["eligible"]], [str(self.home / "work/app/node_modules")])


if __name__ == "__main__":
    unittest.main()
