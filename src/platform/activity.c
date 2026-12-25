#include <CoreFoundation/CoreFoundation.h>
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <pthread.h>
#include <pwd.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/proc.h>
#include <sys/proc_info.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <time.h>
#include <unistd.h>

// One private view of this user's processes: executables, bundle identifiers,
// open files, working directories and file-backed mappings. A process whose
// files cannot be read makes the whole view unusable. One that cannot be named
// only makes "not running" unknown. Other users' processes are invisible here,
// as they are to an unprivileged lsof.
//
// The kernel refuses for a moment while a process starts, replaces its program
// or exits. That says nothing about the process, so it is asked again a few
// times before its answer counts as missing. A service that launchd starts can
// refuse for a third of a second. Waiting for it here would age what is known
// about all others, so the whole view is then taken anew.
typedef struct { char **items; size_t count, room; } Names;
typedef struct { uint64_t dev, ino; } Id;
typedef struct { Names paths, programs, scripts; Id *ids; size_t count, room; uint64_t started; int ready, unnamed, unidentified; pid_t blocked; } View;
static View view;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t turn = PTHREAD_MUTEX_INITIALIZER;

static int add(Names *names, const char *text) {
    if (!*text) return 1;
    if (names->count == names->room) {
        size_t room = names->room ? names->room * 2 : 64;
        char **items = realloc(names->items, room * sizeof *items);
        if (!items) return 0;
        names->items = items;
        names->room = room;
    }
    char *copy = strdup(text);
    if (!copy) return 0;
    names->items[names->count++] = copy;
    return 1;
}

static int remember(View *out, const struct vnode_info_path *v) {
    if (!add(&out->paths, v->vip_path)) return 0;
    if (out->count == out->room) {
        size_t room = out->room ? out->room * 2 : 256;
        Id *ids = realloc(out->ids, room * sizeof *ids);
        if (!ids) return 0;
        out->ids = ids;
        out->room = room;
    }
    out->ids[out->count++] = (Id){v->vip_vi.vi_stat.vst_dev, v->vip_vi.vi_stat.vst_ino};
    return 1;
}

static void empty(Names *names) {
    for (size_t i = 0; i < names->count; i++) free(names->items[i]);
    free(names->items);
    *names = (Names){0};
}

static void discard(View *old) {
    empty(&old->paths);
    empty(&old->programs);
    empty(&old->scripts);
    free(old->ids);
    *old = (View){0};
}

// Moves every item, so nothing is copied or freed twice.
static int join(Names *into, Names *from) {
    if (into->room < into->count + from->count) {
        size_t room = (into->count + from->count) * 2;
        char **items = realloc(into->items, room * sizeof *items);
        if (!items) return 0;
        into->items = items;
        into->room = room;
    }
    if (from->count) memcpy(into->items + into->count, from->items, from->count * sizeof *from->items);
    into->count += from->count;
    from->count = 0;
    return 1;
}

static int by_text(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }
static int by_case(const void *a, const void *b) { return strcasecmp(*(char *const *)a, *(char *const *)b); }
static int by_id(const void *a, const void *b) {
    const Id *x = a, *y = b;
    if (x->dev != y->dev) return x->dev < y->dev ? -1 : 1;
    return x->ino < y->ino ? -1 : x->ino > y->ino;
}

static int bundle(View *out, const char *program) {
    const char *slash = strrchr(program, '/');
    if (!add(&out->programs, slash ? slash + 1 : program)) return 0;
    // Nested helpers belong to every enclosing application.
    for (const char *at = program; (at = strstr(at, ".app/")); at += 5) {
        char path[PROC_PIDPATHINFO_MAXSIZE], id[512];
        size_t n = at + 4 - program;
        memcpy(path, program, n);
        path[n] = 0;
        char *name = strrchr(path, '/');
        path[n - 4] = 0;
        if (name && !add(&out->programs, name + 1)) return 0;
        path[n - 4] = '.';
        CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)path, n, true);
        CFDictionaryRef info = url ? CFBundleCopyInfoDictionaryInDirectory(url) : NULL;
        CFTypeRef value = info ? CFDictionaryGetValue(info, kCFBundleIdentifierKey) : NULL;
        int ok = 1;
        if (value && CFGetTypeID(value) == CFStringGetTypeID() &&
            CFStringGetCString(value, id, sizeof id, kCFStringEncodingUTF8)) ok = add(&out->programs, id);
        else out->unidentified = 1;
        if (info) CFRelease(info);
        if (url) CFRelease(url);
        if (!ok) return 0;
    }
    return 1;
}

static int alive(pid_t pid) {
    struct proc_bsdinfo info;
    return proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, sizeof info) == sizeof info && info.pbi_status != SZOMB;
}

// Tools that run inside an interpreter, whose own name says nothing. A command
// line gives away only a constant from this list and the absolute paths that a
// script interpreter was started with. Both stay in this private view.
static const char *const TOOLS[] = {
    "npm", "npx", "yarn", "yarnpkg", "pnpm", "pnpx", "corepack", "node-gyp", "electron", "tsserver", "tsc", "prisma", "turbo", "expo", "eas",
    "pip", "pip3", "poetry", "pyenv", "mypy", "pod", "cocoapods", "gem", "bundle", "bundler", "rbenv", "composer", "brew", "vagrant",
    "gcloud", "az", "opam", "minecraft",
};
static const char *const INTERPRETERS[] = {"node", "bun", "deno", "python", "ruby", "perl", "php", "java"};
static const char *const SHELLS[] = {"sh", "bash", "zsh", "dash", "ksh", "env"};
enum { ARGUMENTS = 1 << 20 };

// 1 a shell, 2 a script interpreter.
static int interpreter(const char *program) {
    const char *slash = strrchr(program, '/'), *name = slash ? slash + 1 : program;
    for (size_t i = 0; i < sizeof SHELLS / sizeof *SHELLS; i++) if (!strcasecmp(name, SHELLS[i])) return 1;
    // Versioned builds are called python3.13, ruby3.4 or node22.
    for (size_t i = 0; i < sizeof INTERPRETERS / sizeof *INTERPRETERS; i++) {
        size_t n = strlen(INTERPRETERS[i]);
        if (!strncasecmp(name, INTERPRETERS[i], n) && !name[n + strspn(name + n, "0123456789.-")]) return 2;
    }
    return 0;
}

// A tool can be the start of an argument, a path component or, for a module,
// the argument itself: npm-cli.js, .../node_modules/npm/bin, "npm install".
static int tools(View *out, const char *text) {
    for (const char *at = text; at; at = strchr(at, '/'), at = at ? at + 1 : NULL) {
        for (size_t i = 0; i < sizeof TOOLS / sizeof *TOOLS; i++) {
            size_t n = strlen(TOOLS[i]);
            char end = strncasecmp(at, TOOLS[i], n) ? 'x' : at[n];
            int inside = (end >= 'a' && end <= 'z') || (end >= 'A' && end <= 'Z') || (end >= '0' && end <= '9');
            if (!inside && !add(&out->programs, TOOLS[i])) return 0;
        }
    }
    return 1;
}

// An app without a program of its own shows only in the path of its script.
static int script(View *out, const char *path) {
    char part[NAME_MAX + 1];
    for (const char *at = path; *at;) {
        size_t n = strcspn(at, "/");
        if (n && n < sizeof part) {
            memcpy(part, at, n);
            part[n] = 0;
            if (!add(&out->scripts, part)) return 0;
        }
        at += n + (at[n] == '/');
    }
    return 1;
}

// The kernel's copy of the command line. program receives the executable when
// macOS no longer knows its path. The environment follows the arguments and is
// never looked at. Everything is wiped before the memory is released.
// 1 read, 0 not readable, -1 out of memory.
static int arguments(View *out, pid_t pid, char *program, size_t room) {
    size_t n = ARGUMENTS;
    char *data = malloc(n + 1);
    if (!data) return -1;
    int name[] = {CTL_KERN, KERN_PROCARGS2, pid}, count = 0, result = 0;
    if (!sysctl(name, 3, data, &n, NULL, 0) && n > sizeof count && n <= ARGUMENTS) {
        data[n] = 0;
        memcpy(&count, data, sizeof count);
        char *at = data + sizeof count, *end = data + n;
        size_t length = strlen(at);
        if (length && count >= 0) {
            result = 1;
            if (!*program && length < room) strlcpy(program, at, room);
            at += length;
            while (at < end && !*at) at++;
            int kind = interpreter(program);
            // A script is read once and closed, yet it still loads its
            // neighbours later. A shell keeps its script open, and its
            // arguments can be whole commands.
            if (kind) for (int i = 0; i < count && at < end && result > 0; i++, at += strlen(at) + 1)
                if (!tools(out, at) || (kind == 2 && *at == '/' && strlen(at) < PATH_MAX && (!add(&out->paths, at) || !script(out, at)))) result = -1;
        }
    }
    memset_s(data, ARGUMENTS + 1, 0, n < ARGUMENTS ? n + 1 : ARGUMENTS + 1);
    free(data);
    return result;
}

// Flavor 22 returns only file-backed regions, eight times faster than 8 on a
// busy login. It is absent from the public header, so confirm it on this
// process first and otherwise walk every region.
#define FILE_REGIONS 22
static int regions(void) {
    static int flavor;
    if (!flavor) {
        struct proc_regionwithpathinfo region;
        flavor = proc_pidinfo(getpid(), FILE_REGIONS, 0, &region, sizeof region) == sizeof region &&
            region.prp_vip.vip_path[0] ? FILE_REGIONS : PROC_PIDREGIONPATHINFO;
    }
    return flavor;
}

// macOS cannot name a program that was replaced or removed while it runs, as
// after an update. Its command line still can.
static int identify(View *out, pid_t pid) {
    char program[PROC_PIDPATHINFO_MAXSIZE] = "";
    int named = proc_pidpath(pid, program, sizeof program) > 0;
    if (!named) *program = 0;
    if (!named || interpreter(program)) {
        int read = arguments(out, pid, program, sizeof program);
        if (read < 0) return 0;
        // A relative name does not say which application it belongs to.
        if ((!read || (!named && *program != '/')) && alive(pid)) out->unnamed = 1;
    }
    return !*program || bundle(out, program);
}

static int look(View *out, pid_t pid) {
    if (!identify(out, pid)) return 0;
    struct proc_vnodepathinfo cwd;
    if (proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, &cwd, sizeof cwd) != sizeof cwd) return !alive(pid);
    if (!remember(out, &cwd.pvi_cdir)) return 0;
    int need = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, NULL, 0);
    if (need < 0 || (!need && alive(pid))) return !alive(pid);
    size_t room = need + 64 * sizeof(struct proc_fdinfo);
    struct proc_fdinfo *fds = malloc(room);
    if (!fds) return 0;
    // Zero with no error is a process that closed every descriptor. Zero with
    // an error is one that could not be read.
    errno = 0;
    int got = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, fds, room);
    int ok = (got > 0 || (!got && !errno)) && (size_t)got < room ? 1 : !alive(pid);
    for (int i = 0; ok && got > 0 && i < got / (int)sizeof *fds; i++) {
        if (fds[i].proc_fdtype != PROX_FDTYPE_VNODE) continue;
        struct vnode_fdinfowithpath file;
        // The descriptor may close between the two calls.
        if (proc_pidfdinfo(pid, fds[i].proc_fd, PROC_PIDFDVNODEPATHINFO, &file, sizeof file) == sizeof file)
            ok = remember(out, &file.pvip);
    }
    free(fds);
    // A database can stay mapped after its descriptor is closed.
    uint64_t at = 0;
    for (int i = 0; ok && i < 100000; i++) {
        struct proc_regionwithpathinfo region;
        // Every program maps at least its own file.
        if (proc_pidinfo(pid, regions(), at, &region, sizeof region) != sizeof region) { if (!i) ok = !alive(pid); break; }
        if (region.prp_vip.vip_path[0] && !remember(out, &region.prp_vip)) ok = 0;
        uint64_t next = region.prp_prinfo.pri_address + region.prp_prinfo.pri_size;
        if (next <= at) break;
        at = next;
    }
    return ok;
}

// Start over each time, so no answer mixes two programs of one process.
static int inspect(View *out, pid_t pid) {
    for (useconds_t wait = 500;; wait *= 2) {
        int ok = look(out, pid);
        if ((ok && !out->unnamed && !out->unidentified) || wait > 16000) return ok;
        discard(out);
        usleep(wait);
    }
}

static uint64_t moment(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

static int snapshot(View *whole) {
    uid_t uid = geteuid();
    int need = proc_listpids(PROC_UID_ONLY, uid, NULL, 0);
    size_t room = need > 0 ? need + 256 * sizeof(pid_t) : 0;
    pid_t *pids = room ? malloc(room) : NULL;
    int got = pids ? proc_listpids(PROC_UID_ONLY, uid, pids, room) : 0;
    int ok = got > 0 && (size_t)got < room;
    size_t count = ok ? got / sizeof *pids : 0;
    View *parts = count ? calloc(count, sizeof *parts) : NULL;
    if (count && !parts) ok = 0;
    if (ok) {
        regions();
        pid_t self = getpid();
        dispatch_apply(count, DISPATCH_APPLY_AUTO, ^(size_t i) {
            parts[i].ready = pids[i] <= 0 || pids[i] == self || inspect(&parts[i], pids[i]);
        });
        size_t ids = 0;
        for (size_t i = 0; i < count; i++) ids += parts[i].count;
        whole->ids = malloc((ids + 1) * sizeof *whole->ids);
        whole->room = ids;
        if (!whole->ids) ok = 0;
        for (size_t i = 0; ok && i < count; i++) {
            if (!parts[i].ready && !whole->blocked) whole->blocked = pids[i];
            ok = parts[i].ready && join(&whole->paths, &parts[i].paths) && join(&whole->programs, &parts[i].programs) && join(&whole->scripts, &parts[i].scripts);
            if (ok && parts[i].count) memcpy(whole->ids + whole->count, parts[i].ids, parts[i].count * sizeof *whole->ids);
            if (ok) whole->count += parts[i].count;
            whole->unnamed |= parts[i].unnamed;
            whole->unidentified |= parts[i].unidentified;
        }
        for (size_t i = 0; i < count; i++) discard(&parts[i]);
    }
    free(parts);
    free(pids);
    if (!ok) return 0;
    if (whole->paths.count) qsort(whole->paths.items, whole->paths.count, sizeof(char *), by_text);
    if (whole->programs.count) qsort(whole->programs.items, whole->programs.count, sizeof(char *), by_case);
    if (whole->count) qsort(whole->ids, whole->count, sizeof *whole->ids, by_id);
    return 1;
}

// Nanoseconds to wait for a process that refuses. One that never answers costs
// this only once.
#define PATIENCE 3000000000

// The snapshot in use afterwards always began after this call did. Callers
// that arrive while one is being taken share the next one.
int drift_activity_refresh(void) {
    uint64_t asked = moment();
    pthread_mutex_lock(&turn);
    pthread_mutex_lock(&gate);
    int current = view.started > asked, ok = view.ready;
    pthread_mutex_unlock(&gate);
    if (!current) {
        static pid_t silent;
        View next;
        for (;; discard(&next), usleep(50000)) {
            next = (View){.started = moment()};
            ok = next.ready = snapshot(&next);
            if (ok || !next.blocked || next.blocked == silent || moment() - asked > PATIENCE) break;
        }
        silent = ok ? 0 : next.blocked;
        pthread_mutex_lock(&gate);
        View old = view;
        view = next;
        pthread_mutex_unlock(&gate);
        discard(&old);
    }
    pthread_mutex_unlock(&turn);
    return ok;
}

// 1 in use, 0 idle, -1 unknown.
int drift_activity_path(const unsigned char *path, size_t n) {
    pthread_mutex_lock(&gate);
    int found = -1;
    if (view.ready && n && !memchr(path, 0, n)) {
        size_t low = 0, high = view.paths.count;
        while (low < high) {
            size_t mid = low + (high - low) / 2;
            int order = strncmp(view.paths.items[mid], (const char *)path, n);
            if (order < 0) low = mid + 1; else high = mid;
        }
        found = 0;
        for (; low < view.paths.count && !strncmp(view.paths.items[low], (const char *)path, n); low++) {
            char end = view.paths.items[low][n];
            if (!end || end == '/') { found = 1; break; }
        }
    }
    pthread_mutex_unlock(&gate);
    return found;
}

int drift_activity_file(uint64_t dev, uint64_t ino) {
    pthread_mutex_lock(&gate);
    Id key = {(uint32_t)dev, ino};
    int found = !view.ready ? -1 : view.count && bsearch(&key, view.ids, view.count, sizeof key, by_id) != NULL;
    pthread_mutex_unlock(&gate);
    return found;
}

int drift_activity_program(const unsigned char *name, size_t n) {
    char text[512];
    if (!n || n >= sizeof text || memchr(name, 0, n)) return -1;
    memcpy(text, name, n);
    text[n] = 0;
    char *key = text;
    pthread_mutex_lock(&gate);
    int found = !view.ready ? -1 : view.programs.count &&
        bsearch(&key, view.programs.items, view.programs.count, sizeof(char *), by_case) != NULL;
    // Absence is only known when every process could be named.
    if (!found && (view.unnamed || (view.unidentified && strchr(text, '.')))) found = -1;
    pthread_mutex_unlock(&gate);
    return found;
}

// One spelling for names that macOS treats as the same.
static int folded(const char *text, char *out, size_t room) {
    size_t i = 0;
    for (; text[i] && !(text[i] & 0x80) && i + 1 < room; i++) out[i] = text[i] >= 'A' && text[i] <= 'Z' ? text[i] + 32 : text[i];
    if (!text[i]) { out[i] = 0; return 1; }
    CFMutableStringRef copy = CFStringCreateMutable(NULL, 0);
    int ok = 0;
    if (copy) {
        CFStringAppendCString(copy, text, kCFStringEncodingUTF8);
        CFStringFold(copy, kCFCompareCaseInsensitive, NULL);
        CFStringNormalize(copy, kCFStringNormalizationFormD);
        ok = CFStringGetLength(copy) && CFStringGetCString(copy, out, room, kCFStringEncodingUTF8);
        CFRelease(copy);
    }
    return ok;
}

// The shorter name ends where the longer one starts a new word.
static int starts(const char *whole, const char *lead) {
    size_t n = strlen(lead);
    return n && !strncmp(whole, lead, n) && (!whole[n] || strchr(". -_", whole[n]));
}

// The part of an identifier that names the app: com.example.Notes. Words that
// end the identifiers of many apps name none of them.
static const char *title(const char *name) {
    static const char *const COMMON[] = {"shipit", "helper", "app", "mac", "macos", "osx", "desktop", "client", "agent", "updater", "launcher"};
    const char *dot = strrchr(name, '.');
    if (!dot || !dot[1] || strchr(name, '.') == dot) return name;
    for (size_t i = 0; i < sizeof COMMON / sizeof *COMMON; i++) if (!strcmp(dot + 1, COMMON[i])) return name;
    return dot + 1;
}

// A script's folders have everyday names, so only a whole one counts there.
static int relates(const char *app, const char *program, int script) {
    char other[1024];
    if (!folded(program, other, sizeof other)) return -1;
    if (script) return starts(app, other) || !strcmp(app, other);
    return starts(app, other) || starts(other, app) || !strcmp(title(other), app) || !strcmp(title(app), other);
}

// A folder and the program that fills it rarely have exactly one name:
// com.example.Notes.ShipIt, Notes, Notes Helper. Anything that could be the
// same app counts as running. 1 running, 0 not running, -1 unknown.
int drift_activity_related(const unsigned char *name, size_t n) {
    char text[512], app[1024];
    if (!n || n >= sizeof text || memchr(name, 0, n)) return -1;
    memcpy(text, name, n);
    text[n] = 0;
    if (!folded(text, app, sizeof app)) return -1;
    pthread_mutex_lock(&gate);
    int found = view.ready ? 0 : -1, unsure = view.unnamed || view.unidentified;
    const Names *lists[] = {&view.programs, &view.scripts};
    for (int k = 0; k < 2; k++) for (size_t i = 0; !found && i < lists[k]->count; i++) {
        int same = relates(app, lists[k]->items[i], k);
        if (same > 0) found = 1;
        if (same < 0) unsure = 1;
    }
    if (!found && unsure) found = -1;
    pthread_mutex_unlock(&gate);
    return found;
}

// macOS records which application a sandbox container belongs to. The folder
// name alone can be anything. 1 this application, 0 another one, -1 unknown.
int drift_activity_container(const unsigned char *path, size_t n, const unsigned char *id, size_t len) {
    char file[PATH_MAX];
    if (!n || n >= sizeof file || !len || memchr(path, 0, n)) return -1;
    memcpy(file, path, n);
    file[n] = 0;
    int fd = open(file, O_RDONLY | O_NOFOLLOW_ANY | O_NONBLOCK | O_CLOEXEC), found = -1;
    if (fd < 0) return -1;
    struct stat st;
    UInt8 *data = NULL;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == geteuid() && !(st.st_flags & SF_DATALESS) &&
        st.st_size > 0 && st.st_size <= 1 << 20 && (data = malloc(st.st_size)) && read(fd, data, st.st_size) == st.st_size) {
        CFDataRef bytes = CFDataCreateWithBytesNoCopy(NULL, data, st.st_size, kCFAllocatorNull);
        CFPropertyListRef plist = bytes ? CFPropertyListCreateWithData(NULL, bytes, kCFPropertyListImmutable, NULL, NULL) : NULL;
        CFTypeRef value = plist && CFGetTypeID(plist) == CFDictionaryGetTypeID() ? CFDictionaryGetValue(plist, CFSTR("MCMMetadataIdentifier")) : NULL;
        CFStringRef wanted = CFStringCreateWithBytes(NULL, id, len, kCFStringEncodingUTF8, false);
        if (value && wanted && CFGetTypeID(value) == CFStringGetTypeID() && CFStringGetLength(value))
            found = CFStringCompare(value, wanted, kCFCompareCaseInsensitive) == kCFCompareEqualTo;
        if (wanted) CFRelease(wanted);
        if (plist) CFRelease(plist);
        if (bytes) CFRelease(bytes);
    }
    free(data);
    close(fd);
    return found;
}

// HOME can point at a fixture or another account. Machine-wide work is only
// offered from the real home of the user who is running Drift.
int drift_activity_own_home(const unsigned char *home, size_t n) {
    char buffer[4096];
    struct passwd entry, *found = NULL;
    if (getpwuid_r(getuid(), &entry, buffer, sizeof buffer, &found) || !found || !found->pw_dir) return 0;
    return strlen(found->pw_dir) == n && !memcmp(found->pw_dir, home, n);
}
