"""Compile the real Blood/Objective-C bridge against isolated provider doubles."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]

# Replace all provider and network entry points at compile time. No runtime
# switch in Drift can enable the doubles. Keep real stat and thread policy.
DOUBLE = r"""
#import <Foundation/Foundation.h>
#import <Network/Network.h>
#include <sys/stat.h>

// The Blood launcher locates its toolchain relative to HOME. Switch only
// the compiled test executable to the same home used by the provider.
__attribute__((constructor)) static void fixture_home(void) {
    const char *home = getenv("DRIFT_FAKE_HOME");
    if (!home || !*home || setenv("HOME", home, 1)) abort();
}

static int calls, reads;
static int file_status(int fd, const char *name, struct stat *st, int flags) {
    int rc = fstatat(fd, name, st, flags);
    if (!rc && !strcmp(strrchr(name, '/') + 1, "dataless")) st->st_flags |= SF_DATALESS;
    return rc;
}
static const char *path;
static BOOL scenario(const char *name) { return !strcmp(strrchr(path, '/') + 1, name); }

@interface Item : NSObject
@end
@implementation Item
+ (instancetype)fileURLWithFileSystemRepresentation:(const char *)p isDirectory:(BOOL)d relativeToURL:(id)base {
    path = p;
    return [[[self alloc] init] autorelease];
}
- (const char *)fileSystemRepresentation { return path; }
- (NSDictionary *)resourceValuesForKeys:(NSArray *)keys error:(NSError **)error {
    ++reads;
    if (scenario("unavailable")) return nil;
    NSMutableDictionary *values = [@{
        NSURLIsUbiquitousItemKey: @YES, NSURLUbiquitousItemIsExcludedFromSyncKey: @NO,
        NSURLUbiquitousItemIsUploadedKey: @YES, NSURLUbiquitousItemIsUploadingKey: @NO,
        NSURLUbiquitousItemIsDownloadingKey: @NO, NSURLUbiquitousItemHasUnresolvedConflictsKey: @NO,
        NSURLUbiquitousItemDownloadingStatusKey: NSURLUbiquitousItemDownloadingStatusCurrent
    } mutableCopy];
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 260000
    if (@available(macOS 26.0, *)) values[NSURLUbiquitousItemIsSyncPausedKey] = @(scenario("paused"));
#endif
    if (scenario("unsynced") || (scenario("changed") && reads == 2)) values[NSURLUbiquitousItemIsUploadedKey] = @NO;
    if (scenario("unknown")) [values removeObjectForKey:NSURLUbiquitousItemHasUnresolvedConflictsKey];
    if (scenario("conflict")) values[NSURLUbiquitousItemHasUnresolvedConflictsKey] = @YES;
    if (scenario("placeholder")) values[NSURLUbiquitousItemDownloadingStatusKey] = NSURLUbiquitousItemDownloadingStatusNotDownloaded;
    if (scenario("stale")) values[NSURLUbiquitousItemDownloadingStatusKey] = NSURLUbiquitousItemDownloadingStatusDownloaded;
    if (scenario("busy")) values[NSURLUbiquitousItemIsUploadingKey] = @YES;
    if (scenario("excluded")) values[NSURLUbiquitousItemIsExcludedFromSyncKey] = @YES;
    if (scenario("error")) values[NSURLUbiquitousItemDownloadingErrorKey] = [NSError errorWithDomain:@"fixture" code:1 userInfo:nil];
    if (scenario("replaced") && reads == 2 && rename("replacement", path)) abort();
    for (id key in values.allKeys) if (![keys containsObject:key]) [values removeObjectForKey:key];
    return [values autorelease];
}
@end

@interface Manager : NSObject
@end
@implementation Manager
+ (instancetype)defaultManager { return [[[self alloc] init] autorelease]; }
- (BOOL)respondsToSelector:(SEL)sel { return !scenario("unsupported") && [super respondsToSelector:sel]; }
- (BOOL)isUbiquitousItemAtURL:(id)url { return !scenario("other"); }
- (id)ubiquityIdentityToken { return scenario("signed-out") ? nil : @1; }
- (BOOL)evictUbiquitousItemAtURL:(id)url error:(NSError **)error {
    ++calls;
    return !scenario("declined");
}
@end

#define fstatat file_status
#define NSFileManager Manager
#define NSURL Item
#define NSHomeDirectory() [NSString stringWithUTF8String:getenv("DRIFT_FAKE_HOME")]
#define nw_path_monitor_create() ((nw_path_monitor_t)1)
#define nw_path_monitor_set_queue(m, q)
#define nw_path_monitor_set_update_handler(m, block) (block)(NULL)
#define nw_path_get_status(p) (scenario("offline") ? nw_path_status_unsatisfied : nw_path_status_satisfied)
#define nw_path_monitor_start(m)
#define nw_path_monitor_cancel(m)
#define nw_release(m)
#include "provider.m"

uint64_t count_calls(void) {
    int result = calls;
    reads = calls = 0;
    return result;
}
"""

MANIFEST = """
Package {
    name: "drift"
    ffi: Ffi {
        symbols: ["drift_provider", "count_calls"]
        macos: Link { c_sources: ["double.m", "catalog.c"], frameworks: ["Foundation", "Network"] }
    }
}
"""


class Provider(unittest.TestCase):
    def test_provider_bridge(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "package"
            root.mkdir()
            home = root.parent / "home"
            drive = home / "Library/Mobile Documents/com~apple~CloudDocs"
            drive.mkdir(parents=True)
            (root / "replacement").write_text("new inode")
            for name in ("provider.blood", "provider.m"):
                shutil.copyfile(ROOT / "src/cloud" / name, root / name)
            shutil.copyfile(ROOT / "src/platform/catalog.c", root / "catalog.c")
            (root / "double.m").write_text(DOUBLE)
            (root / "package.blood").write_text(MANIFEST)
            tests = ['namespace drift', 'priv extern service Spy { fn count() -> u64 = "count_calls" }',
                     'test "provider bridge" { provide { CloudIO, Spy } {']
            cases = ["supported", "unsynced", "unknown", "conflict", "placeholder", "offline",
                     "signed-out", "other", "dataless", "unsupported", "stale", "busy", "excluded", "error", ".legacy.icloud",
                     "changed", "declined", "replaced", "wrong-inode", "wrong-device", "symlink", "linked",
                     "unavailable", "outside", "ancestor"]
            if int(os.uname().release.split(".")[0]) >= 25:
                cases.append("paused")
            (drive / "redirect").symlink_to(drive, target_is_directory=True)
            paths = {case: drive / case for case in cases}
            paths["outside"] = home / "outside"
            paths["ancestor"] = drive / "redirect" / "ancestor"
            for case, path in paths.items():
                if case == "symlink":
                    path.symlink_to(drive / "supported")
                else:
                    path.write_text("retained")
                if case == "linked":
                    os.link(path, home / "alias")
                st = path.stat()
                dev = st.st_dev + (case == "wrong-device")
                ino = st.st_ino + (case == "wrong-inode")
                for execute in (False, True):
                    ok = case == "supported" or (not execute and case in ("changed", "declined", "replaced"))
                    calls = int(execute and case in ("supported", "declined"))
                    check = 'is_empty()' if ok else 'contains("Finder")'
                    tests.append(f'assert provider_review("{path}", {dev}, {ino}, {st.st_ctime_ns}, {str(execute).lower()}).{check}')
                    tests.append(f'assert Spy.count() == {calls}')
            (root / "probe_tests.blood").write_text("\n".join(tests + ["} }"]))
            env = dict(os.environ, DRIFT_FAKE_HOME=str(home), DRIFT_STATE_DIR=str(root / "state"),
                       BLOOD_NO_VERDICT_CACHE="1", BLOOD_CC="/usr/bin/clang")
            subprocess.run(["blood", "test", "--engine", "native"], cwd=root, check=True, env=env, timeout=90)
            for case, path in paths.items():
                self.assertEqual(path.read_text(), "new inode" if case == "replaced" else "retained")

    def test_guided_local_and_provider_actions_have_distinct_consent(self):
        import json
        import re
        from terminal_session import Terminal

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            package = root / "package"
            shutil.copytree(ROOT / "src", package / "src")
            shutil.copyfile(ROOT / "package.lock", package / "package.lock")
            manifest = (ROOT / "package.blood").read_text().replace("src/cloud/provider.m", "src/cloud/double.m")
            (package / "package.blood").write_text(manifest)
            (package / "src/cloud/double.m").write_text(DOUBLE)
            home = root / "home"
            drive = home / "Library/Mobile Documents/com~apple~CloudDocs"
            drive.mkdir(parents=True)
            local = home / "Downloads/note.txt"
            local.parent.mkdir()
            local.write_text("local")
            original = drive / "supported"
            original.write_text("synced")
            subprocess.run(["blood", "pkg", "fetch"], cwd=package, check=True, timeout=90)
            subprocess.run(["blood", "build"], cwd=package, check=True, timeout=150)
            env = dict(os.environ, DRIFT_FAKE_HOME=str(home), HOME=str(home), DRIFT_ROOT=str(home),
                       TERM="xterm", DRIFT_STATE_DIR=str(root / "state"))
            binary = package / "drift"
            view = Terminal(self, env, binary, "review", rows=42)
            view(until="0 selected")
            view(b"\r", until="Space mark")
            view(b" ", until="1 selected")
            view(b"m", until="Remove Local Download")
            self.assertIn("supported", view(b"j\r", until="v review"))
            page = view(b" ", until="2 selected")
            self.assertIn("allocation mixed (1/2 known)", page)
            review = view(b"v", until="Final review")
            self.assertIn("allocation mixed (1/2 known)", review)
            self.assertIn("allocation unknown", review)
            prompt = view(b"j\r", until="Type DELETE")
            self.assertNotIn("supported", prompt)
            phrase = re.search(r"Type (DELETE \d+)", prompt)[1]
            view(phrase.encode() + b"\r", until="includes other activity")
            prompt = view(b"q", until="Type REMOVE DOWNLOAD")
            self.assertNotIn("PERMANENT DELETE", prompt)
            self.assertFalse(local.exists())
            phrase = re.search(r"Type (REMOVE DOWNLOAD \d+)", prompt)[1]
            view(phrase.encode() + b"\r", until="download removed")
            view(b"q")
            self.assertEqual(original.read_text(), "synced")
            receipts = json.loads(subprocess.check_output([binary, "receipts", "--json"], env=env))
            self.assertEqual([row["state"] for row in receipts], ["deleted", "download removed"])
            self.assertNotEqual(receipts[0]["batch_id"], receipts[1]["batch_id"])
            self.groups(root, env, binary, local, original)

    def groups(self, root, env, binary, local, original):
        """Two groups with one confirmation each. A lock or a record that
        fails ends the review with exit 1. Saying no does not."""
        import errno
        import re
        from edges import Edges, rule
        from terminal_session import Terminal

        yes, no = True, False
        lock = lambda name, number: rule("lock", name, number, "refuse", errno.ENOLCK)
        save = lambda number: rule("replace", "activity.json", number, "refuse", errno.ENOSPC)
        # The failure, both answers, whether the first group is gone, whether
        # the second one was asked about, the exit status and what is said.
        for name, how, first, second, gone, asked, code, said in (
                ("no to the first", (), no, None, False, False, None, ("Cancelled",)),
                ("no to the second", (), yes, no, True, True, 2, ("Cancelled",)),
                ("no lock", (lock("activity.lock", 1),), yes, None, False, False, 1, ("Could not lock", "No locks available", "Nothing was removed")),
                ("no lock for the item", (lock("operations.lock", 1),), yes, None, False, False, 1, ("Could not lock", "The rest was not started")),
                ("no plan", (save(1),), yes, None, False, False, 1, ("Could not save", "Nothing was removed")),
                ("no result", (save(4),), yes, None, True, False, 1, ("Could not save", "Receipts may show an earlier state", "deleted")),
                ("no lock for the second", (lock("activity.lock", 2),), yes, yes, True, True, 1, ("Could not lock", "Nothing was removed")),
                ("no plan for the second", (save(5),), yes, yes, True, True, 1, ("Could not save", "Nothing was removed"))):
            with self.subTest(name):
                shutil.rmtree(root / "state", ignore_errors=True)
                local.write_text("local")
                edges = Edges(self, env, *how)
                # The shell would lose the library if it came as its own
                # environment.
                view = Terminal(self, {key: value for key, value in edges.env.items() if key != "DYLD_INSERT_LIBRARIES"}, "/bin/sh", "-c",
                                f'DYLD_INSERT_LIBRARIES={edges.env["DYLD_INSERT_LIBRARIES"]} "$@"; echo "[exit $?]"; exec /bin/cat >/dev/null', "sh", binary, "review", rows=42)
                view(until="0 selected")
                view(b"\r", until="Space mark")
                view(b" ", until="1 selected")
                view(b"m", until="Remove Local Download")
                view(b"j\r", until="v review")
                view(b" ", until="2 selected")
                view(b"v", until="Final review")
                page = view(b"j\r", until="Type DELETE")
                shown = [page]
                for answer, kind, following in ((first, "DELETE", "REMOVE DOWNLOAD"), (second, "REMOVE DOWNLOAD", None)):
                    if answer is None:
                        break
                    phrase = re.search(rf"Type ({kind} \d+)", page)[1]
                    page = view((phrase.encode() if answer else b"") + b"\r", until="Enter back")
                    shown.append(page)
                    if following and asked:
                        page = view(b"q", until=f"Type {following}")
                if len(shown) > 1 and "Stopped" not in page and code == 1 and name in ("no result", "no lock for the item"):
                    page = view(b"q", until="Stopped")
                    self.assertIn("Remaining groups were not attempted", page)
                for part in said:
                    self.assertIn(part, " ".join(shown[-1].split()))
                if "Receipts may" in " ".join(said):
                    text = " ".join(shown[-1].split())
                    self.assertLess(text.index("Receipts may"), text.index("deleted"))
                end = view(b"q", until="v review" if code is None else "[exit ")
                if code is not None:
                    self.assertIn(f"[exit {code}]", end)
                self.assertNotIn("Type REMOVE", end if not asked else "")
                self.assertEqual(edges.applied(), ["refuse"] * len(how))
                self.assertEqual((local.exists(), original.read_text()), (not gone, "synced"))
