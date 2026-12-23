#include <CoreServices/CoreServices.h>
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include <uuid/uuid.h>

typedef FSEventStreamEventId EventID;

static int absolute(const unsigned char *bytes, size_t len, char path[PATH_MAX]) {
    if (len < 2 || len >= PATH_MAX || bytes[0] != '/' || memchr(bytes, 0, len)) return 0;
    memcpy(path, bytes, len);
    path[len] = 0;
    return 1;
}

// A per-device stream takes the path relative to the *physical* mount.
// Check the Data volume mapping through the firmlink, never guess it for
// another volume. The journal marker below must be on this same device.
struct root {
    char path[PATH_MAX];
    dev_t dev;
    char identity[2048];
};

static int identify(struct root *r) {
    int fd = open(r->path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW_ANY | O_CLOEXEC);
    if (fd < 0) return 0;
    struct stat st, tmp, physical;
    struct statfs fs;
    char path[PATH_MAX];
    int ok = !fstat(fd, &st) && !(st.st_flags & SF_DATALESS) &&
        !faccessat(fd, ".", R_OK | X_OK, AT_EACCESS) &&
        !fcntl(fd, F_GETPATH, path) && !strcmp(path, r->path) &&
        !fstatfs(fd, &fs) && (fs.f_flags & MNT_LOCAL) && !strcmp(fs.f_fstypename, "apfs") &&
        !stat("/private/tmp", &tmp) && tmp.st_dev == st.st_dev &&
        strcmp(r->path, "/private") && strcmp(r->path, "/private/tmp") &&
        snprintf(path, sizeof path, "%s%s", fs.f_mntonname, r->path) < (int)sizeof path &&
        !lstat(path, &physical) && physical.st_dev == st.st_dev && physical.st_ino == st.st_ino;
    close(fd);
    if (!ok) return 0;
    CFUUIDRef uuid = FSEventsCopyUUIDForDevice(st.st_dev);
    if (!uuid) return 0;
    CFUUIDBytes bytes = CFUUIDGetUUIDBytes(uuid);
    CFRelease(uuid);
    uuid_string_t journal, boot;
    uuid_unparse_lower((const unsigned char *)&bytes, journal);
    // A retained marker cannot rule out loss of the journal tail on a crash.
    size_t size = sizeof boot;
    if (sysctlbyname("kern.bootsessionuuid", boot, &size, NULL, 0) ||
        size != sizeof boot || boot[sizeof boot - 1]) return 0;
    r->dev = st.st_dev;
    int n = snprintf(r->identity, sizeof r->identity, "1:%s:%s:%u:%llu:%ld:%ld:%u:%u:%u:",
                     journal, boot, (unsigned)st.st_dev, st.st_ino, st.st_birthtimespec.tv_sec,
                     st.st_birthtimespec.tv_nsec, st.st_mode, st.st_uid, geteuid());
    if (n <= 0 || (size_t)n >= sizeof r->identity) return 0;

    // Moving an ancestor away, changing descendants and moving it back
    // leaves the root identity intact and can produce NO events below its
    // original path. A changed ancestor also covers access-policy changes.
    // /private/tmp itself changes for every journal marker.
    strcpy(path, r->path);
    char *slash;
    while ((slash = strrchr(path, '/')) != path) {
        *slash = 0;
        if (!strcmp(path, "/private/tmp")) break;
        if (lstat(path, &st) || !S_ISDIR(st.st_mode)) return 0;
        int m = snprintf(r->identity + n, sizeof r->identity - n, "%llu:%ld:%ld:",
                         st.st_ino, st.st_ctimespec.tv_sec, st.st_ctimespec.tv_nsec);
        if (m <= 0 || (size_t)m >= sizeof r->identity - n) return 0;
        n += m;
    }
    return 1;
}

struct replay {
    const char *path;
    EventID since, marker;
    unsigned char *out; // NULL for a marker stream
    size_t used, cap;
    int lost, history, removed;
    dispatch_semaphore_t ready;
};

static void collect(ConstFSEventStreamRef stream, void *info, size_t count, void *paths,
                    const FSEventStreamEventFlags *flags, const EventID *ids) {
    (void)stream;
    struct replay *r = info;
    const char *relative = r->path + 1;
    size_t prefix = strlen(relative);
    for (size_t i = 0; i < count && !r->lost; i++) {
        unsigned f = flags[i];
        if (f == kFSEventStreamEventFlagHistoryDone) {
            r->history = 1;
            continue;
        }
        if (f & (kFSEventStreamEventFlagMustScanSubDirs | kFSEventStreamEventFlagUserDropped |
                 kFSEventStreamEventFlagKernelDropped | kFSEventStreamEventFlagEventIdsWrapped |
                 kFSEventStreamEventFlagHistoryDone | kFSEventStreamEventFlagRootChanged |
                 kFSEventStreamEventFlagMount | kFSEventStreamEventFlagUnmount)) {
            r->lost = 1;
            break;
        }
        const char *path = ((char **)paths)[i];
        if (!ids[i] || ids[i] == kFSEventStreamEventIdSinceNow || !path) {
            r->lost = 1;
            break;
        }
        // FullHistory overlaps the first archive chunk. Events aren't
        // sorted by ID, so compare each one to the saved marker.
        if (r->since != kFSEventStreamEventIdSinceNow && ids[i] <= r->since) continue;
        if (!r->out) {
            if (!strcmp(path, relative) && (f & kFSEventStreamEventFlagItemIsDir) &&
                (f & kFSEventStreamEventFlagItemRemoved)) r->marker = ids[i];
            continue;
        }
        if ((f & (kFSEventStreamEventFlagItemIsHardlink | kFSEventStreamEventFlagItemIsLastHardlink)) ||
            strncmp(path, relative, prefix) || path[prefix] != '/' || !path[prefix + 1]) {
            r->lost = 1;
            break;
        }
        // Preserve both sides of a rename, including names no longer
        // reachable. NUL framing keeps newlines in filenames unambiguous.
        path += prefix + 1;
        size_t n = strlen(path) + 1;
        if (n > r->cap - r->used) {
            r->lost = 1;
            break;
        }
        memcpy(r->out + r->used, path, n);
        r->used += n;
    }
    if (r->lost || (r->since == kFSEventStreamEventIdSinceNow ? r->marker != 0 : r->history))
        dispatch_semaphore_signal(r->ready);
}

static void drained(void *unused) { (void)unused; }

static int replay(dev_t dev, struct replay *r) {
    CFStringRef path = CFStringCreateWithFileSystemRepresentation(NULL, r->path + 1);
    if (!path) return 0;
    CFArrayRef paths = CFArrayCreate(NULL, (const void **)&path, 1, &kCFTypeArrayCallBacks);
    CFRelease(path);
    if (!paths) return 0;
    FSEventStreamContext ctx = { .info = r };
    FSEventStreamCreateFlags flags = kFSEventStreamCreateFlagFileEvents |
        kFSEventStreamCreateFlagNoDefer | kFSEventStreamCreateFlagFullHistory;
    if (r->out) flags |= kFSEventStreamCreateFlagWatchRoot;
    FSEventStreamRef stream = FSEventStreamCreateRelativeToDevice(NULL, collect, &ctx,
        dev, paths, r->since, 0.01, flags);
    CFRelease(paths);
    if (!stream) return 0;
    dispatch_queue_t queue = dispatch_queue_create("drift.replay", DISPATCH_QUEUE_SERIAL);
    r->ready = dispatch_semaphore_create(0);
    FSEventStreamSetDispatchQueue(stream, queue);
    int ok = FSEventStreamStart(stream);
    if (ok) {
        if (r->since == kFSEventStreamEventIdSinceNow) {
            r->removed = !rmdir(r->path);
            ok = r->removed;
        }
        ok = ok && !dispatch_semaphore_wait(r->ready, dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC));
        if (ok && r->out) FSEventStreamFlushSync(stream);
        FSEventStreamStop(stream);
    }
    FSEventStreamInvalidate(stream);
    dispatch_sync_f(queue, NULL, drained);
    FSEventStreamRelease(stream);
    dispatch_release(queue);
    dispatch_release(r->ready);
    return ok && !r->lost && (r->out ? r->history : r->marker != 0);
}

#define MARKER_PREFIX "/private/tmp/drift-journal-"
#define MARKER MARKER_PREFIX "XXXXXXXXXXXX"

// HistoryDone and FlushSync can both precede events still in the kernel.
// Wait for a fresh same-device event outside the root. Its exact path and
// ID also let us verify next time that history still reaches this cursor.
static EventID marker(dev_t dev, char path[sizeof MARKER]) {
    if (!mkdtemp(path)) return 0;
    struct replay r = { .path = path, .since = kFSEventStreamEventIdSinceNow };
    int ok = replay(dev, &r);
    if (!r.removed) rmdir(path);
    return ok ? r.marker : 0;
}

int drift_change_cursor(const unsigned char *root, size_t len, unsigned char *out, size_t cap) {
    struct root r;
    if (!absolute(root, len, r.path) || !identify(&r)) return 0;
    char path[] = MARKER;
    EventID id = marker(r.dev, path);
    if (!id) return 0;
    int n = snprintf((char *)out, cap, "%s%016llx:%s:%s", r.identity, id, path, r.path);
    return n > 0 && (size_t)n < cap ? n : 0;
}

int drift_changed_paths(const unsigned char *root, size_t len, const unsigned char *cursor,
                        size_t size, unsigned char *out, size_t cap) {
    struct root r;
    if (!size || !absolute(root, len, r.path) || !identify(&r)) return -1;
    size_t n = strlen(r.identity);
    char old[] = MARKER, fresh[] = MARKER;
    if (size != n + 17 + sizeof old + len || memcmp(cursor, r.identity, n) ||
        cursor[n + 16] != ':' || cursor[size - len - 1] != ':' ||
        memcmp(cursor + size - len, root, len)) return -1;
    char hex[17] = {0};
    memcpy(hex, cursor + n, 16);
    memcpy(old, cursor + n + 17, sizeof old - 1);
    if (strspn(hex, "0123456789abcdef") != 16 ||
        memcmp(old, fresh, (sizeof MARKER_PREFIX - 1)) ||
        strspn(old + (sizeof MARKER_PREFIX - 1), "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ") != 12)
        return -1;
    EventID id = strtoull(hex, NULL, 16);
    EventID through = marker(r.dev, fresh);
    if (id < 2 || id >= through) return -1;
    // The live marker may arrive before the historical stream sees it.
    // Require the journal to replay both ends of the interval.
    struct replay end = { .path = fresh, .since = through - 1 };
    if (!replay(r.dev, &end) || end.marker != through) return -1;
    struct replay events = { .path = r.path, .since = id, .out = out, .cap = cap };
    if (!replay(r.dev, &events)) return -1;
    // Check retention last so pruning during replay also fails closed.
    struct replay check = { .path = old, .since = id - 1 };
    if (!replay(r.dev, &check) || check.marker != id ||
        !identify(&r) || strlen(r.identity) != n ||
        memcmp(cursor, r.identity, n)) return -1;
    return (int)events.used;
}

// The index is disposable. Never read through a link or publish a partial
// write. Pin the parent during each operation and accept only private files.
#define INDEX_LIMIT (128 * 1024 * 1024)

static int index_parent(const unsigned char *path, size_t len, char file[PATH_MAX], char **name) {
    if (!absolute(path, len, file)) return -1;
    char *slash = strrchr(file, '/');
    *name = slash + 1;
    if (slash == file || !**name || !strcmp(*name, ".") || !strcmp(*name, "..")) return -1;
    *slash = 0;
    int dir = open(file, O_RDONLY | O_DIRECTORY | O_NOFOLLOW_ANY | O_CLOEXEC);
    if (dir < 0) return -1;
    struct stat st;
    if (fstat(dir, &st) || st.st_uid != geteuid() || (st.st_mode & 022) || (st.st_flags & SF_DATALESS)) {
        close(dir);
        return -1;
    }
    return dir;
}

static int private_index(const struct stat *st) {
    return S_ISREG(st->st_mode) && st->st_uid == geteuid() && st->st_nlink == 1 &&
           !(st->st_mode & 077) && !(st->st_flags & SF_DATALESS);
}

int drift_index_read(const unsigned char *path, size_t len, unsigned char *out, size_t cap) {
    char file[PATH_MAX], *name;
    int dir = index_parent(path, len, file, &name);
    if (dir < 0) return -1;
    struct stat st;
    int fd = -1, result = -1;
    if (fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) || !private_index(&st)) goto done;
    fd = openat(dir, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0 || fstat(fd, &st) || !private_index(&st) || st.st_size <= 0 || st.st_size > INDEX_LIMIT)
        goto done;
    if (!cap) { result = (int)st.st_size; goto done; }
    if (cap != (size_t)st.st_size) goto done;
    for (size_t i = 0; i < cap;) {
        ssize_t n = read(fd, out + i, cap - i);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) goto done;
        i += n;
    }
    struct stat after;
    if (!fstat(fd, &after) && private_index(&after) && after.st_size == st.st_size &&
        after.st_ctimespec.tv_sec == st.st_ctimespec.tv_sec &&
        after.st_ctimespec.tv_nsec == st.st_ctimespec.tv_nsec) result = (int)cap;
done:
    if (fd >= 0) close(fd);
    close(dir);
    return result;
}

int drift_index_write(const unsigned char *path, size_t len, const unsigned char *data, size_t size) {
    if (!size || size > INDEX_LIMIT) return 0;
    char file[PATH_MAX], *name;
    int dir = index_parent(path, len, file, &name);
    if (dir < 0) return 0;
    char temp[64];
    snprintf(temp, sizeof temp, ".drift-%08x%08x%08x", arc4random(), arc4random(), arc4random());
    int fd = openat(dir, temp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) { close(dir); return 0; }
    int ok = 0;
    for (size_t i = 0; i < size;) {
        ssize_t n = write(fd, data + i, size - i);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) goto done;
        i += n;
    }
    struct stat st;
    if (fsync(fd) || fstat(fd, &st) || !private_index(&st)) goto done;
    if (fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) ? errno != ENOENT : !private_index(&st))
        goto done;
    ok = !renameat(dir, temp, dir, name);
done:
    if (!ok) unlinkat(dir, temp, 0);
    close(fd);
    close(dir);
    return ok;
}
