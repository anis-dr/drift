#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

// The Blood walk is synchronous on the calling thread. Guard directory
// enumeration as well as ZIP reads, including races after lstat.
int drift_catalog_policy(int policy) {
    int type = IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES;
    int prior = getiopolicy_np(type, IOPOL_SCOPE_THREAD);
    if (prior < 0 || setiopolicy_np(type, IOPOL_SCOPE_THREAD, policy)) return -1;
    return prior;
}

// Set the process default around child creation as well. Only the serial
// cleanup path calls this, never a parallel scan worker.
int drift_child_policy(int policy) {
    int type = IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES;
    int prior = getiopolicy_np(type, IOPOL_SCOPE_PROCESS);
    if (prior < 0 || setiopolicy_np(type, IOPOL_SCOPE_PROCESS, policy)) return -1;
    return prior;
}

int drift_catalog_root(const char *path) {
    return open(path, O_DIRECTORY | O_RDONLY | O_CLOEXEC | O_NOFOLLOW_ANY);
}

static uint16_t le16(const uint8_t *p) {
    return p[0] | p[1] << 8;
}

static uint32_t le32(const uint8_t *p) {
    return le16(p) | (uint32_t)le16(p + 2) << 16;
}

// Archive names are evidence only. Never extract, decompress or execute.
static int installer_name(const uint8_t *name, size_t n) {
    if (!n || n >= 1024 || name[0] == '/' || name[n-1] == '/' ||
        memchr(name, 0, n) || memchr(name, '\\', n)) return 0;
    char path[1024];
    memcpy(path, name, n);
    path[n] = 0;
    if (!strncmp(path, "__MACOSX/", 9) || !strncmp(path, "../", 3) ||
        strstr(path, "/../") || strstr(path, "//")) return 0;
    const char *base = strrchr(path, '/');
    base = base ? base + 1 : path;
    if (!strncmp(base, "._", 2)) return 0;
    const char *ext = strrchr(base, '.');
    if (ext && ext != base &&
        (!strcasecmp(ext, ".pkg") || !strcasecmp(ext, ".mpkg") ||
         !strcasecmp(ext, ".dmg") || !strcasecmp(ext, ".xip") ||
         !strcasecmp(ext, ".iso"))) return 1;
    const char *app = strcasestr(path, ".app/Contents/");
    if (!app || app == path || app[-1] == '/') return 0;
    const char *member = app + strlen(".app/Contents/");
    return !strcasecmp(member, "Info.plist") ||
           (!strncasecmp(member, "MacOS/", 6) && !strchr(member + 6, '/'));
}

// The common no-comment case touches only the last 22 bytes. A ZIP
// comment can move the end record up to 65535 bytes earlier.
static off_t end_record(int fd, off_t size, uint8_t end[22]) {
    if (size < 22 || pread(fd, end, 22, size - 22) != 22) return -1;
    if (le32(end) == 0x06054b50 && !le16(end + 20)) return size - 22;
    size_t n = size < 65535 + 22 ? (size_t)size : 65535 + 22;
    uint8_t *tail = malloc(n);
    if (!tail) return -1;
    off_t position = -1;
    if (pread(fd, tail, n, size - (off_t)n) == (ssize_t)n) {
        for (size_t i = n - 22; i-- > 0;) {
            if (le32(tail + i) == 0x06054b50 && le16(tail + i + 20) == n - i - 22) {
                memcpy(end, tail + i, 22);
                position = size - (off_t)n + (off_t)i;
                break;
            }
        }
    }
    free(tail);
    return position;
}

// Validate one candidate against its local header. No ZIP64, split or
// encrypted archives. Negative results signal an incomplete observation.
static int inspect_zip(int fd, off_t size) {
    uint8_t end[22];
    off_t position = end_record(fd, size, end);
    if (position < 0) return -1;
    size_t count = le16(end + 10), bytes = le32(end + 12);
    off_t offset = le32(end + 16);
    if (le32(end + 4) || le16(end + 8) != count || count > 4096 ||
        bytes > 1024 * 1024 || bytes < count * 46 ||
        offset + (off_t)bytes != position) return -1;
    if (!count) return bytes ? -1 : 0;
    uint8_t *dir = malloc(bytes);
    if (!dir) return -1;
    int verdict = -1;
    if (pread(fd, dir, bytes, offset) != (ssize_t)bytes) goto done;
    const uint8_t *candidate = NULL;
    size_t at = 0;
    for (size_t entry = 0; entry < count; ++entry) {
        const uint8_t *h = dir + at;
        if (bytes - at < 46 || le32(h) != 0x02014b50 || le16(h + 34)) goto done;
        size_t len = le16(h + 28);
        at += 46 + len + le16(h + 30) + le16(h + 32);
        if (at > bytes) goto done;
        unsigned type = le16(h + 40) & S_IFMT;
        if (le16(h + 8) & 1) goto done;
        if (!candidate && !(h[38] & 0x10) &&
            (!type || type == S_IFREG) && installer_name(h + 46, len)) candidate = h;
    }
    if (at != bytes) goto done;
    if (!candidate) { verdict = 0; goto done; }
    off_t local = le32(candidate + 42);
    size_t len = le16(candidate + 28);
    uint8_t header[30 + 1024];
    if (local + 30 + (off_t)len > offset ||
        pread(fd, header, 30 + len, local) != (ssize_t)(30 + len) ||
        le32(header) != 0x04034b50 || le16(header + 26) != len ||
        le32(header + 6) != le32(candidate + 8) ||
        local + 30 + (off_t)len + le16(header + 28) + le32(candidate + 20) > offset ||
        memcmp(header + 30, candidate + 46, len)) goto done;
    verdict = 1;
done:
    free(dir);
    return verdict;
}

int drift_catalog_zip(int parent, const char *name, uint64_t dev, uint64_t inode, uint64_t size) {
    if (!*name || strchr(name, '/')) return -1;
    int fd = openat(parent, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return -1;
    struct stat st;
    int result = -1;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && !(st.st_flags & SF_DATALESS) &&
        (uint32_t)st.st_dev == dev && st.st_ino == inode && (uint64_t)st.st_size == size)
        result = inspect_zip(fd, st.st_size);
    close(fd);
    return result;
}
