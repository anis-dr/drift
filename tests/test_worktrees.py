"""Worktree checks use isolated roots, including real Git metadata."""
import unittest

from terminal_session import Terminal
from test_cli import BINARY
import test_storage


class Worktrees(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory

    def test_projects_without_git_are_not_checkouts(self):
        self.make("worktrees/fiction/book/volume/package.json").write_text("{}")
        self.make("worktrees/fiction/book/volume/node_modules/pkg/index", 1)
        view = Terminal(self, self.env, BINARY, "purge")
        view(until="Artifacts")
        self.assertIn("fiction", view(b"\t", until="Projects"))
        self.assertIn("No matching artifacts", view(b"\t", until="Worktrees"))
        self.assertIn("No matching artifacts", view(b"\t", until="Repositories"))
        view(b"q")
