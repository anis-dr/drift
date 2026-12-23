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
#include <time.h>
#include <unistd.h>

// One private view of this user's processes: executables, bundle identifiers,
// open files, working directories and file-backed mappings. An unreadable
// process owned by this user makes the whole view unusable. Other users'
// processes are invisible here, as they are to an unprivileged lsof.
typedef struct { char **items; size_t count, room; } Names;
typedef struct { uint64_t dev, ino; } Id;
typedef struct { Names paths, programs; Id *ids; size_t count, room; uint64_t started; int ready; } View;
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

static int inspect(View *out, pid_t pid) {
    char program[PROC_PIDPATHINFO_MAXSIZE];
    if (proc_pidpath(pid, program, sizeof program) > 0 && !bundle(out, program)) return 0;
    struct proc_vnodepathinfo cwd;
    if (proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, &cwd, sizeof cwd) == sizeof cwd && !remember(out, &cwd.pvi_cdir)) return 0;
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
        if (proc_pidinfo(pid, regions(), at, &region, sizeof region) != sizeof region) break;
        if (region.prp_vip.vip_path[0] && !remember(out, &region.prp_vip)) ok = 0;
        uint64_t next = region.prp_prinfo.pri_address + region.prp_prinfo.pri_size;
        if (next <= at) break;
        at = next;
    }
    return ok;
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
            ok = parts[i].ready && join(&whole->paths, &parts[i].paths) && join(&whole->programs, &parts[i].programs);
            if (ok && parts[i].count) memcpy(whole->ids + whole->count, parts[i].ids, parts[i].count * sizeof *whole->ids);
            if (ok) whole->count += parts[i].count;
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

// The snapshot in use afterwards always began after this call did. Callers
// that arrive while one is being taken share the next one.
int drift_activity_refresh(void) {
    uint64_t asked = moment();
    pthread_mutex_lock(&turn);
    pthread_mutex_lock(&gate);
    int current = view.started > asked, ok = view.ready;
    pthread_mutex_unlock(&gate);
    if (!current) {
        View next = {.started = moment()};
        ok = next.ready = snapshot(&next);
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
    pthread_mutex_unlock(&gate);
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
