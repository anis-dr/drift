"""Directory comparisons use isolated roots, including real Git metadata."""
import json
import os
import subprocess
import unittest

from terminal_session import Terminal
from test_cli import BINARY
import test_storage


class Comparison(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory

    def changes(self):
        report = json.loads(self.cli("diff", "--json"))
        rows = report["changes"]
        self.assertEqual(report["logical_delta_bytes"], sum(row["delta_bytes"] for row in rows))
        for row in rows:
            self.assertEqual(row["delta_bytes"], row["after_bytes"] - row["before_bytes"])
            self.assertEqual(row["delta_bytes"], sum(c["delta_bytes"] for c in row["categories"]))
        return {row["path"]: row for row in rows}

    def test_direct_files_at_every_depth_without_detectors(self):
        self.cli("snapshot")
        self.make("notes").write_bytes(b"hi")
        self.make("2026/title").write_bytes(b"2026")
        photo = self.make("2026/June/Trip to Tunis/صور/film.mov")
        photo.write_bytes(b"x"*73)
        self.make("dev/node_modules/pkg/.venv/data").write_bytes(b"abc")
        os.link(photo, self.root / "second")
        (self.root / "loop").symlink_to(self.root)
        self.cli("snapshot")
        rows = self.changes()
        self.assertEqual({key: row["delta_bytes"] for key, row in rows.items()},
                         {".": 2, "2026": 4, "2026/June/Trip to Tunis/صور": 73,
                          "dev/node_modules/pkg/.venv": 3})
        self.assertEqual({p["category"] for r in rows.values() for p in r["categories"]}, {"Files"})
        view = Terminal(self, self.env, BINARY, "compare", cols=120)
        self.assertIn("[Folders]", view())
        self.assertIn("0 B → 73 B", view(b"\r"))
        self.assertIn("[Parents]", view(b"\t"))
        self.assertIn("2026/June/Trip to Tunis/صور", view(b"\r"))
        view(b"q")

    def test_custom_and_builtin_categories_with_no_net_change(self):
        rules = self.home / "rules.json"
        rules.write_text(json.dumps([
            dict(owner="Artwork", target="file", suffix=".paint", kind="data", impact="Keep"),
            dict(owner="Render store", target="directory", suffix="assets/renders", kind="cache", impact="Review"),
        ]))
        args = ("snapshot", "--detectors", rules)
        self.make("photos/film.mov").write_bytes(b"abc")
        self.cli(*args)
        self.make("photos/film.mov")
        self.make("photos/new.paint").write_bytes(b"abc")
        self.make("design/deep/assets/renders/node_modules/p/q.paint").write_bytes(b"abcd")
        self.cli(*args)
        rows = self.changes()
        self.assertEqual(rows["photos"]["delta_bytes"], 0)
        self.assertEqual({c["category"]: c["delta_bytes"] for c in rows["photos"]["categories"]},
                         {"Artwork": 3, "Video": -3})
        self.assertEqual(rows["design/deep/assets/renders"]["categories"],
                         [dict(category="Render store", before_bytes=0, after_bytes=4, delta_bytes=4)])
        self.assertEqual(len(rows), 2)
        self.assertIn("Artwork", self.cli("compare"))
        view = Terminal(self, self.env, BINARY, "compare")
        view()
        self.assertIn("Render store", view(b"\t"))
        self.assertIn("design/deep/assets/renders", view(b"\r"))
        view(b"q")
        for flags in [(), ("--classify",)]:
            self.assertIn("--reset", self.cli("snapshot", *flags, status=1))
        rules.write_text("[]")
        self.assertIn("--reset", self.cli(*args, status=1))
        self.assertEqual(rows, self.changes())

    def test_legacy_history_needs_explicit_complete_replacement(self):
        self.cli("snapshot")
        saved, = self.state.glob("*.json")
        legacy = json.dumps(dict(root=str(self.root), previous=None,
                                 latest=dict(timestamp="2026-09-01T00:00:00Z", trees=[])))
        saved.write_text(legacy)
        for verb in ("compare", "diff", "snapshot"):
            self.assertIn("--reset", self.cli(verb, status=1))
            self.assertEqual(saved.read_text(), legacy)
        blocked = self.make("private/data").parent
        blocked.chmod(0)
        try:
            if os.getuid():
                self.cli("snapshot", "--reset", status=2)
                self.assertEqual(saved.read_text(), legacy)
        finally:
            blocked.chmod(0o700)
        self.cli("snapshot", "--reset")
        self.assertIn("again", self.cli("diff", status=1))
        self.cli("snapshot")
        self.assertEqual(self.changes(), {})
        wrong = json.dumps(dict(root=str(self.home)))
        saved.write_text(wrong)
        self.cli("snapshot", "--reset", status=1)
        self.assertEqual(saved.read_text(), wrong)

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
        self.cli("snapshot", "--classify")
        for d in (repo, linked):
            (d / "notes").write_bytes(b"abc")
        self.cli("snapshot", "--classify")
        folders = {str(d.relative_to(self.root)): name for d, name in
                   [(repo, "Git worktree"), (linked, "Linked Git worktree")]}
        self.assertEqual({k: v["categories"][0]["category"] for k, v in self.changes().items()}, folders)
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

    def test_old_inventory_cannot_supply_checkout_evidence(self):
        subprocess.run(["/usr/bin/git", "init", "-q", self.root / "sample"], check=True, env=self.env)
        self.make("sample/data", 1)
        self.make("sample/node_modules/pkg/index", 1)
        self.inventory()
        file, = self.state.glob("storage-*.json")
        raw = json.loads(file.read_text())
        del raw["latest"]["verified_checkouts"]
        file.write_text(json.dumps(raw))
        before = file.read_bytes()
        report = json.loads(self.cli("storage", "--json"))
        self.assertFalse(any(b["git"] for b in report["boundaries"]))
        self.assertIn("Older detector evidence", str(report))
        self.assertEqual(json.loads(self.cli("purge", "--json"))[0]["checkout"], "")
        self.assertEqual(file.read_bytes(), before)
        self.inventory()
        self.assertEqual(len(json.loads(self.cli("history", "--json"))), 2)
