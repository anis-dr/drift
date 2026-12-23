"""Worktree checks use isolated roots, including real Git metadata."""
import json
import os
import subprocess
import unittest

from terminal_session import Terminal
from test_cli import BINARY
import test_storage


class Worktrees(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory

    def test_git_evidence_and_misleading_paths(self):
        repo = self.root / "任意"
        repo.mkdir()
        linked = self.root / "personal/Lots of folders/A/B/C/copy"
        git = ["/usr/bin/git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org"]
        for args in [["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "initial"],
                     ["worktree", "add", "-q", "--detach", str(linked)]]:
            subprocess.run([*git, *args], env=self.env, check=True)
        self.make("shelf/worktrees/book/volume/content", 1)
        self.make("fake/.git/HEAD").write_text("ref: refs/heads/main\n")
        self.make("bogus/.git").write_bytes((linked / ".git").read_bytes())
        (self.root / "alias").mkdir()
        (self.root / "alias/.git").symlink_to(repo / ".git")
        for d in (repo, linked):
            (d / "notes").write_bytes(b"abc")
        folders = {str(d.relative_to(self.root)): name for d, name in
                   [(repo, "Git worktree"), (linked, "Linked Git worktree")]}
        inventory = self.inventory()
        self.assertEqual({f["path"]: f["rule"]["owner"] for f in inventory["findings"]
                          if f["rule"]["kind"] == "Worktree"}, folders)
        self.assertEqual({b["path"] for b in inventory["boundaries"] if b["git"]}, set(folders))
        self.assertTrue(all(f["rule"]["risk"] == "Protected" for f in inventory["findings"]
                            if f["rule"]["kind"] == "Worktree"))
        nested = self.inventory("--root", linked)
        self.assertEqual(nested["boundaries"], [dict(path=".", git=True, manifest=False, linked=True)])

    def test_projects_without_git_are_not_checkouts(self):
        self.make("worktrees/fiction/book/volume/package.json").write_text("{}")
        self.make("worktrees/fiction/book/volume/node_modules/pkg/index", 1)
        self.inventory()
        row, = json.loads(self.cli("purge", "--json"))
        self.assertEqual(row["project"], "worktrees/fiction/book/volume")
        self.assertEqual((row["checkout"], row["repository"]), ("", ""))
        self.assertEqual(row["checkout_total"]["count"], 0)
        view = Terminal(self, self.env, BINARY, "purge")
        view(until="Artifacts")
        self.assertIn("fiction", view(b"\t", until="Projects"))
        self.assertIn("No matching artifacts", view(b"\t", until="Worktrees"))
        self.assertIn("No matching artifacts", view(b"\t", until="Repositories"))
        view(b"q")
