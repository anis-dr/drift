#include <CoreFoundation/CoreFoundation.h>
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
#include <unistd.h>

// One private view of this user's processes: executables, bundle identifiers,
// open files, working directories and file-backed mappings. An unreadable
// process owned by this user makes the whole view unusable. Other users'
// processes are invisible here, as they are to an unprivileged lsof.
typedef struct { char **items; size_t count, room; } Names;
typedef struct { uint64_t dev, ino; } Id;
static struct { Names paths, programs; Id *ids; size_t count, room; int ready; } view;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;

static int add(Names *names, const char *text) {
    if (!*text) return 1;
    if (names->count == names->room) {
        size_t room = names->room ? names->room * 2 : 4096;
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

static int remember(const struct vnode_info_path *v) {
    if (!add(&view.paths, v->vip_path)) return 0;
    if (view.count == view.room) {
        size_t room = view.room ? view.room * 2 : 4096;
        Id *ids = realloc(view.ids, room * sizeof *ids);
        if (!ids) return 0;
        view.ids = ids;
        view.room = room;
    }
    view.ids[view.count++] = (Id){v->vip_vi.vi_stat.vst_dev, v->vip_vi.vi_stat.vst_ino};
    return 1;
}

static void empty(Names *names) {
    for (size_t i = 0; i < names->count; i++) free(names->items[i]);
    names->count = 0;
}

static int by_text(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }
static int by_case(const void *a, const void *b) { return strcasecmp(*(char *const *)a, *(char *const *)b); }
static int by_id(const void *a, const void *b) {
    const Id *x = a, *y = b;
    if (x->dev != y->dev) return x->dev < y->dev ? -1 : 1;
    return x->ino < y->ino ? -1 : x->ino > y->ino;
}

static int bundle(const char *program) {
    const char *slash = strrchr(program, '/');
    if (!add(&view.programs, slash ? slash + 1 : program)) return 0;
    // Nested helpers belong to every enclosing application.
    for (const char *at = program; (at = strstr(at, ".app/")); at += 5) {
        char path[PROC_PIDPATHINFO_MAXSIZE], id[512];
        size_t n = at + 4 - program;
        memcpy(path, program, n);
        path[n] = 0;
        char *name = strrchr(path, '/');
        path[n - 4] = 0;
        if (name && !add(&view.programs, name + 1)) return 0;
        path[n - 4] = '.';
        CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)path, n, true);
        CFDictionaryRef info = url ? CFBundleCopyInfoDictionaryInDirectory(url) : NULL;
        CFTypeRef value = info ? CFDictionaryGetValue(info, kCFBundleIdentifierKey) : NULL;
        int ok = 1;
        if (value && CFGetTypeID(value) == CFStringGetTypeID() &&
            CFStringGetCString(value, id, sizeof id, kCFStringEncodingUTF8)) ok = add(&view.programs, id);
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

static int inspect(pid_t pid) {
    char program[PROC_PIDPATHINFO_MAXSIZE];
    if (proc_pidpath(pid, program, sizeof program) > 0 && !bundle(program)) return 0;
    struct proc_vnodepathinfo cwd;
    if (proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, &cwd, sizeof cwd) == sizeof cwd && !remember(&cwd.pvi_cdir)) return 0;
    int need = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, NULL, 0);
    if (need < 0 || (!need && alive(pid))) return !alive(pid);
    size_t room = need + 64 * sizeof(struct proc_fdinfo);
    struct proc_fdinfo *fds = malloc(room);
    if (!fds) return 0;
    int got = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, fds, room);
    int ok = got > 0 && (size_t)got < room ? 1 : !alive(pid);
    for (int i = 0; ok && got > 0 && i < got / (int)sizeof *fds; i++) {
        if (fds[i].proc_fdtype != PROX_FDTYPE_VNODE) continue;
        struct vnode_fdinfowithpath file;
        // The descriptor may close between the two calls.
        if (proc_pidfdinfo(pid, fds[i].proc_fd, PROC_PIDFDVNODEPATHINFO, &file, sizeof file) == sizeof file)
            ok = remember(&file.pvip);
    }
    free(fds);
    // A database can stay mapped after its descriptor is closed.
    uint64_t at = 0;
    for (int i = 0; ok && i < 100000; i++) {
        struct proc_regionwithpathinfo region;
        if (proc_pidinfo(pid, regions(), at, &region, sizeof region) != sizeof region) break;
        if (region.prp_vip.vip_path[0] && !remember(&region.prp_vip)) ok = 0;
        uint64_t next = region.prp_prinfo.pri_address + region.prp_prinfo.pri_size;
        if (next <= at) break;
        at = next;
    }
    return ok;
}

int drift_activity_refresh(void) {
    pthread_mutex_lock(&gate);
    view.ready = 0;
    empty(&view.paths);
    empty(&view.programs);
    view.count = 0;
    uid_t uid = geteuid();
    int need = proc_listpids(PROC_UID_ONLY, uid, NULL, 0);
    size_t room = need > 0 ? need + 256 * sizeof(pid_t) : 0;
    pid_t *pids = room ? malloc(room) : NULL;
    int got = pids ? proc_listpids(PROC_UID_ONLY, uid, pids, room) : 0;
    int ok = got > 0 && (size_t)got < room;
    for (int i = 0; ok && i < got / (int)sizeof *pids; i++)
        if (pids[i] > 0 && pids[i] != getpid()) ok = inspect(pids[i]);
    free(pids);
    if (ok) {
        qsort(view.paths.items, view.paths.count, sizeof(char *), by_text);
        qsort(view.programs.items, view.programs.count, sizeof(char *), by_case);
        if (view.count) qsort(view.ids, view.count, sizeof *view.ids, by_id);
        view.ready = 1;
    }
    pthread_mutex_unlock(&gate);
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
