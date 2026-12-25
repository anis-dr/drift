import json
import re
import subprocess
import unittest

from terminal_session import Terminal
import test_storage
from test_cli import BINARY


class Review(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory
    project = test_storage.Storage.project
    preview = test_storage.Storage.preview

    def test_a_saved_detector_still_protects_after_a_scan_in_the_terminal(self):
        file = self.project()
        rules = self.home / "detectors.json"
        rules.write_text(json.dumps([dict(owner="Private", kind="data", target="file", suffix="file", impact="Keep")]))
        self.inventory("--detectors", rules)
        view = Terminal(self, self.env, BINARY)
        view(until="Q Quit")
        view(b"m", until="› Storage")
        view(b"\r", until="[Storage]")
        view(b"q", until="Analyze")
        view(b"q")
        self.assertFalse(self.preview()["eligible"])
        self.assertTrue(file.exists())

    def prepare_batch(self):
        for name in ("one", "two"):
            self.make(name + "/.pytest_cache/CACHEDIR.TAG").write_text("tag")
            self.make(name + "/.gitignore").write_text(".pytest_cache/\n")
            subprocess.run(["/usr/bin/git", "init", "-q", self.root / name], check=True, env=self.env)
        self.inventory()
        plans = json.loads(self.cli("purge", "--json"))
        self.assertEqual(len(plans), 2)
        self.assertTrue(all(x["plan"]["eligible"] for x in plans), plans)
        return Terminal(self, self.env, BINARY, "purge")

    def test_group_nested_projects_linked_worktrees_and_guarded_selection(self):
        repo = self.root / "app"
        repo.mkdir()
        git = ["/usr/bin/git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org"]
        for args in [["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "start"],
                     ["worktree", "add", "-q", "--detach", str(self.root / "linked")]]:
            subprocess.run([*git, *args], env=self.env, check=True)
        for name in ("app", "app/pkg", "linked", "app2"):
            self.make(name + "/package.json").write_text("{}")
            self.make(name + "/.gitignore").write_text(".pytest_cache/\n")
            self.make(name + "/.pytest_cache/CACHEDIR.TAG").write_text("tag")
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "app2"], check=True, env=self.env)
        self.make("app/pkg/dist/output", 3)
        view = Terminal(self, self.env, BINARY, "purge")
        view()
        view(b"\t", until="Projects")
        view(b"\t", until="Worktrees")
        view(b"\t", until="Repositories")
        self.assertIn("0 selected", view(b" \r", until="app/pkg/dist"))
        view(b"j jj ", until="2 selected")
        view(b"\x7f", until="3/4 eligible")
        prompt = view(b"v", until="to confirm")
        self.assertIn("2 selected", prompt)
        self.assertNotIn("app2/", prompt)
        self.assertNotIn("app/pkg/dist", prompt)
        self.cli("protect", self.root / "linked")
        phrase = re.search(r"Type (DELETE \d+)", prompt).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        self.assertEqual(len(list(self.trash.iterdir())), 0)
        self.assertTrue((self.root / "linked/.pytest_cache").is_dir())
        self.assertTrue((repo / ".pytest_cache").is_dir())
        self.assertFalse((repo / "pkg/.pytest_cache").exists())

    def test_batch_review_partial_success(self):
        view = self.prepare_batch()
        self.assertIn("Project artifacts", view())
        self.assertNotIn("two/", view(b"/one", until="Enter done"))
        view(b"\x1b", until="two/")
        view(b" j ", until="2 selected")
        review = view(b"\r", until="to confirm")
        self.cli("protect", self.root / "two")
        phrase = re.search(r"Type (DELETE \d+)", review).group(1)
        subprocess.run([*view.tmux, "send-keys", phrase, "Enter"], check=True)
        view(b"q")
        self.assertFalse((self.root / "one/.pytest_cache").exists())
        self.assertTrue((self.root / "two/.pytest_cache").exists())

    def test_volume_status_matches_macos(self):
        raw = json.loads(self.cli("status", "--json"))
        self.assertFalse(self.state.exists())
        fields = subprocess.check_output(["df", "-k", self.root], text=True).splitlines()[-1].split()
        for n, name in enumerate(("capacity_bytes", "used_bytes", "available_bytes"), 1):
            self.assertAlmostEqual(raw["current"][name], int(fields[n]) * 1024, delta=64 * 1024**2)
        view = Terminal(self, self.env, BINARY, "status")
        self.assertIn("Volume capacity", view())
        view(b"q")
