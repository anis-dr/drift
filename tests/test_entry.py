"""Force name changes at the exclusive claim boundary in a disposable directory."""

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


class Entry(unittest.TestCase):
    def test_claim_checks_replacement_survivor_and_failed_return(self):
        platform = Path(__file__).resolve().parents[1] / "src/platform"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            env = dict(os.environ, HOME=str(root), DRIFT_STATE_DIR=str(root / "state"))
            probe = root / "probe"
            sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
            args = ["-isysroot", str(sdk)] if sdk.exists() else []
            subprocess.run(["/usr/bin/clang", *args, "-I", platform, "-x", "c", "-", platform / "clone.c",
                            "-o", probe], input=HARNESS, text=True, env=env, check=True)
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
