"""Force name changes at the exclusive claim boundary in a disposable directory."""

import mmap
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


HARNESS = r"""
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
#include <string.h>
static int scenario;
static int claim(int fd, const char *name, int dest, const char *tmp, unsigned flags) {
    if (!strcmp(name,"candidate") && scenario == 1) {
        assert(!renameat(fd,name,fd,"original"));
        assert(!renameat(fd,"late",fd,name));
    }
    int result = renameatx_np(fd,name,dest,tmp,flags);
    if (!result && !strcmp(name,"candidate") && scenario >= 2) {
        assert(!renameat(fd,"keeper",fd,"former"));
        if (scenario == 3) assert(!renameat(fd,"late",fd,name));
    }
    return result;
}
#define renameatx_np claim
#include "entry.c"
int main(int argc, char **argv) {
    assert(argc == 4);
    scenario = atoi(argv[1]);
    unsigned char *file = (void *)argv[2], *keep = (void *)argv[3];
    uint64_t item[8], copy[8];
    struct stat observed;
    assert(!stat((char *)file,&observed));
    assert(drift_inspect_entry(file,strlen((char *)file),item,8));
    assert(item[7] == (uint64_t)observed.st_blocks * 512);
    assert(drift_inspect_entry(keep,strlen((char *)keep),copy,8));
    int result = drift_remove_entry(file,strlen((char *)file),item,7,
        (const unsigned char *)"Drift-review-9",14,keep,strlen((char *)keep),copy,7);
    assert(result == (scenario == 3 ? -1 : 0));
}
"""


# The production routine as it is. Only an old kernel and a name taken while the
# claimed entry waits need a stand-in, and both start from the real answer.
REMOVER = r"""
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
static const char *world, *original;
static int gone(int fd, const char *name, int flags) {
    if (!strcmp(world,"old-kernel") && (flags & ~AT_REMOVEDIR)) { errno = EINVAL; return -1; }
    int result = unlinkat(fd,name,flags);
    int why = errno;
    if (!strcmp(world,"taken")) assert(close(openat(fd,original,O_CREAT|O_EXCL|O_WRONLY,0600)) == 0);
    errno = why;
    return result;
}
#define unlinkat gone
#include "entry.c"
int main(int argc, char **argv) {
    assert(argc == 4);
    world = argv[1];
    original = strrchr(argv[3],'/') + 1;
    const unsigned char *path = (void *)argv[3], *temporary = (void *)"Drift-review-9";
    size_t n = strlen(argv[3]);
    uint64_t facts[7], none[7] = {0};
    int cache = !strcmp(argv[2],"cache");
    assert(entry(path,n,cache,facts,NULL,NULL,NULL,NULL,NULL));
    printf("%d",cache ? drift_remove_cache(path,n,facts,7,temporary,14) :
        drift_remove_entry(path,n,facts,7,temporary,14,(void *)"",0,none,7));
}
"""
REMOVED, BUSY, UNCHECKED, IN_DOUBT = "1", "2", "3", "-1"
SYMLINK_ITSELF = 0x200000


class Entry(unittest.TestCase):
    def compile(self, source, output, env):
        platform = Path(__file__).resolve().parents[1] / "src/platform"
        sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
        args = ["-isysroot", str(sdk)] if sdk.exists() else []
        subprocess.run(["/usr/bin/clang", *args, "-I", platform, "-x", "c", "-", platform / "clone.c",
                        "-o", output], input=source, text=True, env=env, check=True)

    def test_macos_itself_refuses_a_file_that_is_open(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            env = dict(os.environ, HOME=str(root), DRIFT_STATE_DIR=str(root / "state"))
            probe = root / "probe"
            self.compile(REMOVER, probe, env)
            number = iter(range(100))

            def file(case, name="item"):
                (case / name).write_text("reviewed")
                return case / name

            def shared(case):
                os.link(file(case, "other"), case / "item")
                return case / "item"

            def link(case):
                (case / "item").symlink_to(file(case, "target"))
                return case / "item"

            def folder(case):
                (case / "item").mkdir()
                return case / "item"

            def mapped(path, access):
                with path.open("r+b") as stream:
                    return mmap.mmap(stream.fileno(), 0, access=access)

            def attempt(make, expected, hold=None, mode="cache", world="now"):
                case = root / str(next(number))
                case.mkdir()
                path = make(case)
                before = {p.name: p.lstat().st_ino for p in case.iterdir()}
                held = hold(case) if hold else None
                try:
                    done = subprocess.run([probe, world, mode, path], cwd=case, env=env, check=True,
                                          text=True, capture_output=True)
                    self.assertEqual(done.stdout, expected, (make.__name__, mode, world))
                    after = {p.name: p.lstat().st_ino for p in case.iterdir()}
                    if expected == IN_DOUBT:
                        self.assertEqual(after.pop("Drift-review-9"), before["item"])
                        self.assertNotEqual(after["item"], before["item"])
                    else:
                        # Its own name again, or gone. Nothing else ever moves.
                        if expected == REMOVED:
                            del before["item"]
                        self.assertEqual(after, before)
                finally:
                    if isinstance(held, int):
                        os.close(held)
                    elif held is not None:
                        held.close()

            def opened(name, flags):
                return lambda case: os.open(case / name, flags)

            for mode in ("cache", "entry"):
                attempt(file, REMOVED, mode=mode)
                # Watching for changes, as Drift itself does, is no use of it.
                attempt(file, REMOVED, opened("item", os.O_EVTONLY), mode)
                for flags in (os.O_RDONLY, os.O_WRONLY, os.O_RDWR):
                    attempt(file, BUSY, opened("item", flags), mode)
                # The descriptor is closed. Only the mapping remains.
                for access in (mmap.ACCESS_READ, mmap.ACCESS_WRITE, mmap.ACCESS_COPY):
                    attempt(file, BUSY, lambda case, kind=access: mapped(case / "item", kind), mode)
                attempt(file, UNCHECKED, mode=mode, world="old-kernel")
                attempt(file, IN_DOUBT, opened("item", os.O_RDONLY), mode, "taken")
                # macOS has no such refusal for folders. They are empty here.
                attempt(folder, REMOVED, mode=mode)
                attempt(folder, REMOVED, opened("item", os.O_RDONLY), mode)
                attempt(folder, REMOVED, mode=mode, world="old-kernel")
            attempt(shared, REMOVED)
            attempt(shared, BUSY, opened("other", os.O_RDONLY))
            attempt(link, REMOVED)
            attempt(link, REMOVED, opened("target", os.O_RDONLY))
            attempt(link, BUSY, opened("item", os.O_RDONLY | SYMLINK_ITSELF))

    def test_claim_checks_replacement_survivor_and_failed_return(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            env = dict(os.environ, HOME=str(root), DRIFT_STATE_DIR=str(root / "state"))
            probe = root / "probe"
            self.compile(HARNESS, probe, env)
            for scenario in (1, 2, 3):
                case = root / str(scenario)
                case.mkdir()
                target = case / "candidate"
                keeper = case / "keeper"
                for path in (target, keeper):
                    path.write_text("reviewed")
                (case / "late").write_text("unreviewed")
                subprocess.run([probe, str(scenario), target, keeper], cwd=case, env=env, check=True)
                self.assertEqual(sorted(p.read_text() for p in case.iterdir()),
                                 ["reviewed", "reviewed", "unreviewed"])
                self.assertEqual(target.read_text(), "reviewed" if scenario == 2 else "unreviewed")
                self.assertEqual((case / "Drift-review-9").exists(), scenario == 3)
