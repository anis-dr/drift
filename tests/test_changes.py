"""Exercise historical replay across short-lived processes on a disposable APFS root."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROBE = r"""
#include <assert.h>
#include "changes.c"

static void refusal(unsigned flag, char *path, size_t cap) {
    unsigned char out[32];
    struct replay r = { .path = "/tree", .since = 5, .out = out, .cap = cap,
                        .ready = dispatch_semaphore_create(0) };
    EventID id = 6;
    collect(NULL, &r, 1, &path, &flag, &id);
    assert(r.lost);
    dispatch_release(r.ready);
}

int main(int argc, char **argv) {
    unsigned char out[4096], *path = (void *)argv[2];
    size_t len = strlen(argv[2]);
    int n = -1;
    if (!strcmp(argv[1], "flags")) {
        for (unsigned f = 1; f <= 128; f <<= 1) {
            if (f != kFSEventStreamEventFlagHistoryDone) refusal(f, "tree/name", 32);
        }
        refusal(kFSEventStreamEventFlagItemIsHardlink, "tree/name", 32);
        refusal(kFSEventStreamEventFlagItemRenamed, "tree", 32);
        refusal(kFSEventStreamEventFlagItemCreated, "tree-other/name", 32);
        refusal(kFSEventStreamEventFlagItemRemoved, "tree/name", 4);
        return 0;
    } else if (!strcmp(argv[1], "cursor")) {
        n = drift_change_cursor(path, len, out, sizeof out);
        if (!n) return 1;
    } else if (!strcmp(argv[1], "replay")) {
        n = drift_changed_paths(path, len, (void *)argv[3], strlen(argv[3]), out, sizeof out);
    } else if (!strcmp(argv[1], "write")) {
        return !drift_index_write(path, len, (void *)argv[3], strlen(argv[3]));
    } else if (!strcmp(argv[1], "read")) {
        n = drift_index_read(path, len, NULL, 0);
        if (n <= 0 || n > sizeof out || drift_index_read(path, len, out, n) != n) return 1;
    }
    if (n < 0) return 1;
    return fwrite(out, 1, n, stdout) != (size_t)n;
}
"""


class Changes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(dir="/private/tmp")
        cls.addClassCleanup(directory.cleanup)
        cls.home = Path(directory.name).resolve()
        cls.state = cls.home / "state"
        cls.state.mkdir(mode=0o700)
        cls.env = dict(os.environ, HOME=str(cls.home), DRIFT_STATE_DIR=str(cls.state))
        cls.probe = cls.home / "probe"
        platform = Path(__file__).resolve().parents[1] / "src/platform"
        sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
        args = ["-isysroot", str(sdk)] if sdk.exists() else []
        subprocess.run(["/usr/bin/clang", *args, "-I", platform, "-x", "c", "-",
                        "-framework", "CoreServices", "-framework", "CoreFoundation", "-o", cls.probe],
                       input=PROBE, text=True, env=cls.env, check=True)

    def call(self, *args, rejected=False):
        result = subprocess.run([self.probe, *args], cwd=self.home, env=self.env,
                                stdout=subprocess.PIPE, timeout=12)
        self.assertEqual(result.returncode, int(rejected), args[0])
        return result.stdout

    def test_coverage_loss(self):
        self.call("flags", self.home)

    def test_replay(self):
        parent = self.home / "parent"
        root = parent / "tree"
        old, new = root / "old", root / "new"
        old.mkdir(parents=True)
        new.mkdir()
        (old / "move").touch()
        (old / "delete").touch()
        (new / "edit").write_bytes(b"before")
        alias = self.home / "alias"
        alias.symlink_to(parent)
        self.call("cursor", alias / "tree", rejected=True)
        cursor = self.call("cursor", root)
        self.assertEqual(self.call("replay", root, cursor), b"")
        (old / "move").rename(new / "moved")
        (old / "delete").unlink()
        (new / "edit").write_bytes(b"after")
        (new / "line\nbreak").touch()
        paths = self.call("replay", root, cursor).split(b"\0")
        for name in (b"old/move", b"new/moved", b"old/delete", b"new/edit", b"new/line\nbreak"):
            self.assertIn(name, paths)
        # Valid syntax, absent history witness.
        marker = cursor.index(b"drift-journal-") + len(b"drift-journal-")
        bad = b"Z" if cursor[marker:marker + 1] != b"Z" else b"Y"
        self.call("replay", root, cursor[:marker] + bad + cursor[marker + 1:], rejected=True)
        self.call("replay", root, cursor.replace(b"1:", b"2:", 1), rejected=True)
        away = self.home / "away"
        parent.rename(away)
        (away / "tree/new/unseen").touch()
        away.rename(parent)
        self.call("replay", root, cursor, rejected=True)
        cursor = self.call("cursor", root)
        root.chmod(0)
        try:
            self.call("replay", root, cursor, rejected=True)
        finally:
            root.chmod(0o700)
        cursor = self.call("cursor", root)
        root.rename(parent / "previous")
        root.mkdir()
        self.call("replay", root, cursor, rejected=True)

    def test_index_publish(self):
        path = self.state / "index"
        self.call("write", path, "first")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with path.open() as previous:
            self.call("write", path, "next")
            self.assertEqual(previous.read(), "first")
        self.assertEqual(self.call("read", path), b"next")
        alias = self.state / "link"
        alias.symlink_to(path)
        for target in [alias, path]:
            if target == path:
                path.chmod(0o644)
            self.call("read", target, rejected=True)
            self.call("write", target, "wrong", rejected=True)
        self.assertEqual(path.read_text(), "next")
        self.assertEqual(set(self.state.iterdir()), {path, alias})


if __name__ == "__main__":
    unittest.main()
