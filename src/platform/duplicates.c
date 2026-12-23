#include <CommonCrypto/CommonDigest.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

// faccessat's default behavior would follow a link swapped in after fstatat.
int drift_duplicate_readable(int fd, const unsigned char *bytes, size_t len) {
    char name[PATH_MAX];
    if (!len || len >= sizeof name || memchr(bytes, 0, len) || memchr(bytes, '/', len)) return 0;
    memcpy(name, bytes, len);
    name[len] = 0;
    return faccessat(fd, name, R_OK, AT_EACCESS | AT_SYMLINK_NOFOLLOW) == 0;
}

// A directory request also returns the absolute spelling for descendant
// reopens. Reject links in *every* component on each pass, even after a swap.
int drift_duplicate_open(const unsigned char *bytes, size_t len,
                         unsigned char *directory, size_t capacity) {
    char path[PATH_MAX];
    if (!len || len >= sizeof path || memchr(bytes, 0, len) ||
        (capacity && capacity < PATH_MAX)) { errno = EINVAL; return -1; }
    memcpy(path, bytes, len);
    path[len] = 0;
    int fd = open(path, O_RDONLY | O_NOFOLLOW_ANY | O_CLOEXEC | O_NONBLOCK |
                  (capacity ? O_DIRECTORY : 0));
    if (fd < 0) return -1;
    struct stat st;
    if (fstat(fd, &st) || (st.st_flags & SF_DATALESS) ||
        (capacity ? fcntl(fd, F_GETPATH, directory) < 0 : !S_ISREG(st.st_mode))) {
        close(fd);
        errno = EINVAL;
        return -1;
    }
    return fd;
}

// Buffer the incremental context in caller-owned storage. Fingerprints
// only partition candidates. Every reported pair also passes a byte compare.
int drift_duplicate_hash(uint64_t *words, size_t count,
                         const unsigned char *bytes, size_t len, int first, int last) {
    CC_SHA256_CTX ctx;
    if (count < 4 || count < (sizeof ctx + 7) / 8 || len > UINT32_MAX) return -1;
    if (first) {
        if (!CC_SHA256_Init(&ctx)) return -1;
    } else memcpy(&ctx, words, sizeof ctx);
    if (!CC_SHA256_Update(&ctx, bytes, (CC_LONG)len)) return -1;
    if (last) return CC_SHA256_Final((unsigned char *)words, &ctx) ? 0 : -1;
    memcpy(words, &ctx, sizeof ctx);
    return 0;
}
