"""Black-box tests for the built macOS executable. Only temporary fixtures are scanned."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
# tests/pool.py sets it for cases with the program of tests/native/simulated.blood.
SIMULATED = "TEST_PROGRAM" in os.environ
BINARY = Path(os.environ.get("TEST_PROGRAM", ROOT / "drift"))
[VERSION] = re.findall(r'^    version: "([^"]*)"$', (ROOT / "package.blood").read_text(), re.M)
MIB = 1024 * 1024


class DriftCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "Family archive"
        self.root.mkdir()
        self.state = self.base / "state"

    def run_cli(self, *args, state=None):
        return subprocess.run(
            [BINARY, *args],
            env={**os.environ, "HOME": str(self.base), "DRIFT_ROOT": str(self.root),
                 "DRIFT_STATE_DIR": str(state or self.state)},
            capture_output=True, text=True, timeout=10,
        )

    def cli(self, *args, status=0, state=None):
        result = self.run_cli(*args, state=state)
        self.assertEqual(result.returncode, status, result)
        return result.stdout if not status else result.stderr

    def file(self, name, size):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as out:
            out.truncate(size)
        return path

    def test_generated_help_version_and_completions(self):
        help_text = self.cli("--help")
        # Nothing of tests/native/simulated.blood is in the program that ships.
        self.assertNotIn(b"TEST_CLOCK", BINARY.read_bytes())
        for verb in ("receipts", "media", "apps", "duplicates", "files", "settings", "junk", "installers", "storage", "discover", "clean", "scan", "usage"):
            self.assertRegex(help_text, rf"(?m)^  {verb} +")
            page = self.cli(verb, "-h")
            self.assertIn(f"Usage: drift {verb}", page)
            self.assertIn("--root", page)
            self.assertEqual("--apply" in page, verb == "clean")
            self.assertNotIn("--samples", page)
        self.assertIn("home directory", help_text)
        self.assertIn("drift usage .", help_text)
        self.assertEqual(self.cli("--version").strip(), f"drift {VERSION}")
        for shell in ("bash", "zsh", "fish"):
            script = self.cli("--completions", shell)
            for word in ("drift", "discover", "detectors", "clean", "apply", "confirm", "usage", "logical", "receipts"):
                self.assertIn(word, script)
        self.assertFalse(self.state.exists())

    def test_cli_rejects_invalid_requests_before_io(self):
        for args in ("missing", "clean a b", "clean a --apply --json",
                     "--json --apply clean a", "clean a --apply --apply", "storage --json --json",
                     "discover --docker --docker",
                     "scan --root", "scan --root --apply", "scan --root a --root b", "discover --detectors",
                     "--apply garbage clean", "--completions pwsh"):
            with self.subTest(args=args):
                self.assertIn("error:", self.cli(*args.split(), status=1))
        self.assertFalse(self.state.exists())

    def test_unknown_kinds_list_the_choices_and_valid_kinds_still_match(self):
        clean = "project installer junk cache personal duplicate app app-data cloud".split()
        files = {"photo": "a.heic", "raw": "a.cr3", "video": "a.mov", "audio": "a.m4a", "document": "a.pdf",
                 "archive": "a.tar", "installer": "a.dmg", "log": "a.log", "crash": "a.ips", "temporary": "a.tmp",
                 "device-backup": "MobileSync/Backup/a", "snapshot-backup": ".snapshots/a",
                 "photo-library": "a.photoslibrary/a", "file": "a.bin"}
        paths = {kind: str(self.file(name, 1).resolve()) for kind, name in files.items()}
        for command, choices, unknown in ((("clean", "a.pdf"), clean, "personel"), (("files",), list(files), "vidoe")):
            self.assertIn(f"[possible values: {', '.join(choices)}]", " ".join(self.cli(command[0], "-h").split()))
            for wrong in (unknown, choices[0].title(), ""):
                for extra in ((), ("--json",)):
                    with self.subTest(command=command, kind=wrong, extra=extra):
                        run = self.run_cli(*command, "--kind", wrong, *extra)
                        self.assertEqual((run.returncode, run.stdout), (1, ""), run)
                        self.assertIn(f"invalid value '{wrong}' for '--kind", run.stderr)
                        self.assertIn(f"expected one of: {', '.join(choices)}\n", run.stderr)
        for kind in clean:
            with self.subTest(clean=kind):
                run = self.run_cli("clean", "a.pdf", "--kind", kind, "--json")
                self.assertNotIn("--kind <", run.stderr)
                self.assertEqual(json.loads(run.stdout)["category"], kind, run)
        for kind, path in paths.items():
            with self.subTest(files=kind):
                report = json.loads(self.cli("files", "--kind", kind, "--json"))
                self.assertEqual([(row["path"], row["kind"]) for row in report["entries"]], [(path, kind)])
        self.assertFalse(self.state.exists())
