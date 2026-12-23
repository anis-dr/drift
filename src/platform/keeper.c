#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <sys/acl.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

// Recheck the kernel's spelling even on pinned descriptors. A case-only
// rename of an ancestor need not change the leaf's timestamps.
static int named(int fd, const unsigned char *bytes, size_t len) {
    char canonical[PATH_MAX];
    return fcntl(fd, F_GETPATH, canonical) >= 0 &&
           strlen(canonical) == len && !memcmp(canonical, bytes, len);
}

// Obtain metadata without opening a data stream. Require canonical names
// so a case, normalization or firmlink alias cannot hide a selected ancestor.
int drift_keeper_open(const unsigned char *bytes, size_t len) {
    char path[PATH_MAX];
    if (!len || len >= sizeof path || bytes[0] != '/' || memchr(bytes, 0, len)) {
        errno = EINVAL;
        return -1;
    }
    memcpy(path, bytes, len);
    path[len] = 0;
    int fd = open(path, O_EVTONLY | O_NOFOLLOW_ANY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return -1;
    struct statfs fs;
    struct stat st;
    if (fstat(fd, &st) || (!S_ISREG(st.st_mode) && !S_ISDIR(st.st_mode)) ||
        (st.st_flags & SF_DATALESS) || fstatfs(fd, &fs) || !(fs.f_flags & MNT_LOCAL) || (fs.f_flags & MNT_IGNORE_OWNERSHIP) ||
        !named(fd, bytes, len)) {
        close(fd);
        errno = EINVAL;
        return -1;
    }
    return fd;
}

// macOS can automatically attach provenance to a newly created file. Allow
// only identical provenance. Any other attribute (including a resource fork),
// ACL, unsupported metadata operation or short read disqualifies the pair.
static int provenance(int fd, unsigned char *value, size_t capacity) {
    acl_t acl = acl_get_fd_np(fd, ACL_TYPE_EXTENDED);
    if (acl) {
        acl_free(acl);
        return -1;
    }
    if (errno != ENOENT) return -1;
    static const char key[] = "com.apple.provenance";
    char name[sizeof key];
    ssize_t n = flistxattr(fd, name, sizeof name, XATTR_SHOWCOMPRESSION);
    if (n == 0) return 0;
    if (n != sizeof key || memcmp(name, key, sizeof key)) return -1;
    n = fgetxattr(fd, key, value, capacity, 0, 0);
    return n > 0 && (size_t)n <= capacity ? (int)n : -1;
}

int drift_keeper_metadata(int item, int keeper, const unsigned char *path, size_t len,
                          const unsigned char *other, size_t other_len) {
    struct stat a, b;
    if (!named(item, path, len) || !named(keeper, other, other_len) ||
        fstat(item, &a) || fstat(keeper, &b) ||
        !S_ISREG(a.st_mode) || a.st_mode != b.st_mode || a.st_flags || b.st_flags ||
        a.st_uid != b.st_uid || a.st_gid != b.st_gid) return 0;
    unsigned char x[256], y[256];
    int n = provenance(item, x, sizeof x);
    return n >= 0 && n == provenance(keeper, y, sizeof y) && !memcmp(x, y, n);
}
