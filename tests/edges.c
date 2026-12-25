// Loaded into the release binary by tests/edges.py. It names the moments at
// which Drift changes the disk or starts a program, and at a chosen one it refuses the call, cuts
// a write short, ends the process or waits for the test. Drift has no part in
// this: every call that no rule names goes to macOS unchanged.
//
// EDGE_DIR holds the log and the pipes. EDGE_RULES holds one rule per line:
// EDGE_CLOCK makes the clock that measures pauses between keys run that many
// times faster, for tests that are not about these pauses.
//   step or * <tab> end of the path or * <tab> which time, 0 for every time <tab> action <tab> value
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/file.h>
#include <sys/param.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

enum { RULES = 8 };
static struct { char step[16], end[512], action[16]; long nth, value; atomic_long seen; } rules[RULES];
static int count, journal = -1;
static char folder[MAXPATHLEN];
static uint64_t hurry = 1, began;
// The name that this thread moved aside last, since the next call only
// carries the temporary one.
static _Thread_local char claimed[MAXPATHLEN * 2];

static void broken(const char *why) {
    dprintf(2, "edges: %s\n", why);
    _exit(97);
}

__attribute__((constructor)) static void start(void) {
    const char *dir = getenv("EDGE_DIR"), *text = getenv("EDGE_RULES");
    // The programs that Drift starts run without this library. Apple's own
    // refuse it where the system protection is off.
    unsetenv("DYLD_INSERT_LIBRARIES");
    const char *clock = getenv("EDGE_CLOCK");
    if (clock) {
        hurry = strtoull(clock, NULL, 10);
        began = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (!hurry) broken("bad clock");
    }
    if (!dir) return;
    char log[MAXPATHLEN + 8];
    strlcpy(folder, dir, sizeof folder);
    snprintf(log, sizeof log, "%s/log", dir);
    journal = open(log, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0600);
    if (journal < 0) broken("no log");
    for (const char *at = text ? text : ""; *at; at += strcspn(at, "\n") + 1) {
        if (count == RULES || sscanf(at, "%15[^\t]\t%511[^\t]\t%ld\t%15[^\t]\t%ld", rules[count].step, rules[count].end,
                                    &rules[count].nth, rules[count].action, &rules[count].value) != 5) broken("bad rule");
        ++count;
        if (!strchr(at, '\n')) break;
    }
}

// One byte tells the test that this process is here, and one lets it go on.
// A test that is gone may not leave a process behind.
static void meet(long number) {
    char name[MAXPATHLEN + 32], byte = 1;
    snprintf(name, sizeof name, "%s/%ld.here", folder, number);
    int here = open(name, O_WRONLY | O_NONBLOCK | O_CLOEXEC);
    snprintf(name, sizeof name, "%s/%ld.go", folder, number);
    int go = open(name, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (here < 0 || go < 0 || write(here, &byte, 1) != 1) broken("no test to wait for");
    struct pollfd wait = { go, POLLIN, 0 };
    int ready;
    while ((ready = poll(&wait, 1, 30000)) < 0 && errno == EINTR) {}
    if (ready != 1 || read(go, &byte, 1) != 1) broken("the test never answered");
    close(here);
    close(go);
}

// The rule that applies to this call, or -1. Every rule counts for itself.
static int reach(const char *step, const char *path) {
    if (journal < 0) return -1;
    int prior = errno, found = -1;
    // This clock is the same for every process.
    char line[MAXPATHLEN * 2 + 64];
    int n = snprintf(line, sizeof line, "%s\t%llu\t%s\n", step, clock_gettime_nsec_np(CLOCK_UPTIME_RAW), path);
    if (n > 0 && (size_t)n < sizeof line) write(journal, line, n);
    size_t size = strlen(path);
    for (int i = 0; i < count; ++i) {
        size_t end = strlen(rules[i].end);
        // * is every step on the disk. Starting a program and reading the
        // names in a folder change nothing there.
        int changes = strcmp(step, "spawn") && strcmp(step, "list");
        if (strcmp(rules[i].step, changes ? "*" : step) && strcmp(rules[i].step, step)) continue;
        if (strcmp(rules[i].end, "*") && (end > size || strcmp(path + size - end, rules[i].end))) continue;
        long seen = atomic_fetch_add(&rules[i].seen, 1) + 1;
        if (found < 0 && (!rules[i].nth || seen == rules[i].nth)) found = i;
    }
    if (found >= 0) dprintf(journal, "applied\t0\t%s\n", rules[found].action);
    if (found >= 0 && !strcmp(rules[found].action, "kill")) { kill(getpid(), SIGKILL); pause(); }
    if (found >= 0 && !strcmp(rules[found].action, "pause")) meet(rules[found].value);
    errno = prior;
    return found;
}

static int refused(int rule) {
    if (rule < 0 || strcmp(rules[rule].action, "refuse")) return 0;
    errno = (int)rules[rule].value;
    return 1;
}

static void made(int rule) {
    if (rule < 0) return;
    int prior = errno;
    if (!strcmp(rules[rule].action, "killafter")) { kill(getpid(), SIGKILL); pause(); }
    if (!strcmp(rules[rule].action, "pauseafter")) meet(rules[rule].value);
    errno = prior;
}

static void name_of(int at, const char *name, char *out, size_t size) {
    char base[MAXPATHLEN] = "";
    if (name[0] != '/' && at != AT_FDCWD) fcntl(at, F_GETPATH, base);
    snprintf(out, size, "%s%s%s", base, *base ? "/" : "", name);
}

static int regular(int fd, char *path) {
    struct stat st;
    return journal >= 0 && fd > 2 && fd != journal && !fstat(fd, &st) && S_ISREG(st.st_mode) && !fcntl(fd, F_GETPATH, path);
}

static ssize_t edge_write(int fd, const void *data, size_t size) {
    char path[MAXPATHLEN];
    int prior = errno;
    if (!regular(fd, path)) { errno = prior; return write(fd, data, size); }
    errno = prior;
    int rule = reach("write", path);
    if (refused(rule)) return -1;
    if (rule >= 0 && !strcmp(rules[rule].action, "short") && (size_t)rules[rule].value < size) size = rules[rule].value;
    ssize_t n = write(fd, data, size);
    made(rule);
    return n;
}

// Drift writes at a place in a file only to say in its lock file which new
// file it has made.
static ssize_t edge_pwrite(int fd, const void *data, size_t size, off_t at) {
    char path[MAXPATHLEN];
    int prior = errno;
    if (!regular(fd, path)) { errno = prior; return pwrite(fd, data, size, at); }
    errno = prior;
    int rule = reach("record", path);
    if (refused(rule)) return -1;
    ssize_t n = pwrite(fd, data, size, at);
    made(rule);
    return n;
}

static int edge_fsync(int fd) {
    char path[MAXPATHLEN];
    int rule = journal >= 0 && !fcntl(fd, F_GETPATH, path) ? reach("sync", path) : -1;
    if (refused(rule)) return -1;
    int result = fsync(fd);
    made(rule);
    return result;
}

static int edge_fcntl(int fd, int command, ...) {
    va_list list;
    va_start(list, command);
    void *value = va_arg(list, void *);
    va_end(list);
    char path[MAXPATHLEN];
    int full = command == F_FULLFSYNC || command == F_BARRIERFSYNC;
    int rule = full && journal >= 0 && !fcntl(fd, F_GETPATH, path) ? reach("sync", path) : -1;
    if (refused(rule)) return -1;
    int result = fcntl(fd, command, value);
    made(rule);
    return result;
}

static int edge_flock(int fd, int how) {
    char path[MAXPATHLEN];
    const char *step = how & LOCK_UN ? "release" : "lock";
    int rule = journal >= 0 && !fcntl(fd, F_GETPATH, path) ? reach(step, path) : -1;
    if (refused(rule)) return -1;
    int result = flock(fd, how);
    made(rule);
    return result;
}

static int edge_renameat(int from, const char *name, int to, const char *target) {
    char path[MAXPATHLEN * 2] = "";
    if (journal >= 0) name_of(to, target, path, sizeof path);
    int rule = reach("replace", path);
    if (refused(rule)) return -1;
    int result = renameat(from, name, to, target);
    made(rule);
    return result;
}

static int edge_renameatx(int from, const char *name, int to, const char *target, unsigned flags) {
    int claim = !strncmp(target, "Drift-review-", 13), back = !strncmp(name, "Drift-review-", 13);
    char path[MAXPATHLEN * 2] = "";
    if (journal >= 0) name_of(claim ? from : to, claim ? name : target, path, sizeof path);
    int rule = reach(claim ? "claim" : back ? "return" : "replace", path);
    if (refused(rule)) return -1;
    int result = renameatx_np(from, name, to, target, flags);
    if (claim) strlcpy(claimed, result ? "" : path, sizeof claimed);
    made(rule);
    return result;
}

static int edge_unlinkat(int at, const char *name, int flags) {
    char path[MAXPATHLEN * 2] = "";
    int ours = !strncmp(name, "Drift-review-", 13);
    if (journal >= 0 && !ours) name_of(at, name, path, sizeof path);
    int rule = reach(ours ? "remove" : "unlink", ours ? claimed : path);
    if (refused(rule)) return -1;
    int result = unlinkat(at, name, flags);
    made(rule);
    return result;
}

// One batch of the names in a folder. A pause here holds a scan.
static int edge_list(int fd, void *wanted, void *out, size_t size, uint64_t options) {
    char path[MAXPATHLEN];
    int rule = journal >= 0 && !fcntl(fd, F_GETPATH, path) ? reach("list", path) : -1;
    if (refused(rule)) return -1;
    return getattrlistbulk(fd, wanted, out, size, options);
}

// The only call that starts another program. It returns its error.
static int edge_spawn(pid_t *pid, const char *file, const posix_spawn_file_actions_t *actions, const posix_spawnattr_t *attributes,
                      char *const argv[], char *const env[]) {
    int rule = reach("spawn", file);
    if (rule >= 0 && !strcmp(rules[rule].action, "refuse")) return (int)rules[rule].value;
    int result = posix_spawnp(pid, file, actions, attributes, argv, env);
    made(rule);
    return result;
}

// inspect names a process by its number. starting refuses to describe it for
// so many milliseconds after the first question, and 0 never answers.
static int edge_pidinfo(int pid, int flavor, uint64_t arg, void *buffer, int size) {
    static atomic_ullong first;
    for (int i = 0; i < count && flavor == PROC_PIDVNODEPATHINFO; i++) {
        if (strcmp(rules[i].step, "inspect") || strtol(rules[i].end, NULL, 10) != pid) continue;
        unsigned long long now = clock_gettime_nsec_np(CLOCK_UPTIME_RAW), none = 0;
        atomic_compare_exchange_strong(&first, &none, now);
        if (!rules[i].value || now - atomic_load(&first) < (unsigned long long)rules[i].value * 1000000) { errno = EPERM; return 0; }
    }
    return proc_pidinfo(pid, flavor, arg, buffer, size);
}

// Only the terminal asks for this clock. No other one is changed.
static uint64_t edge_clock(clockid_t which) {
    uint64_t now = clock_gettime_nsec_np(which);
    return which == CLOCK_MONOTONIC && hurry > 1 ? began + (now - began) * hurry : now;
}

#define HOOK(ours, theirs) { (void *)ours, (void *)theirs }
__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hooks[] = {
    HOOK(edge_write, write), HOOK(edge_pwrite, pwrite), HOOK(edge_fsync, fsync), HOOK(edge_fcntl, fcntl), HOOK(edge_flock, flock),
    HOOK(edge_renameat, renameat), HOOK(edge_renameatx, renameatx_np), HOOK(edge_unlinkat, unlinkat),
    HOOK(edge_list, getattrlistbulk), HOOK(edge_spawn, posix_spawnp), HOOK(edge_pidinfo, proc_pidinfo), HOOK(edge_clock, clock_gettime_nsec_np)
};
