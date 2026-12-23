// Classify an open folder using Git's metadata, without running hooks,
// loading config or walking a linked checkout's external repository.
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int open_metadata(int dir, const char *path, int directory) {
    int fd = openat(dir, path, O_RDONLY | O_NOFOLLOW_ANY | O_NONBLOCK | O_CLOEXEC |
                               (directory ? O_DIRECTORY : 0));
    struct stat st;
    if (fd >= 0 && (fstat(fd, &st) || (st.st_flags & SF_DATALESS) ||
                    (!directory && !S_ISREG(st.st_mode)))) {
        close(fd);
        return -1;
    }
    return fd;
}

static int line(int dir, const char *name, char *out) {
    int fd = open_metadata(dir, name, 0);
    if (fd < 0) return 0;
    struct stat st;
    int ok = !fstat(fd, &st) && st.st_size > 0 && st.st_size < PATH_MAX &&
             read(fd, out, PATH_MAX) == st.st_size;
    close(fd);
    if (!ok) return 0;
    size_t n = (size_t)st.st_size;
    if (out[n - 1] == '\n') n--;
    out[n] = 0;
    return n && !memchr(out, 0, n) && !memchr(out, '\n', n);
}

static int git_layout(int admin, int common) {
    char head[PATH_MAX];
    if (!line(admin, "HEAD", head)) return 0;
    size_t n = strlen(head);
    if (strncmp(head, "ref: refs/", 10) &&
        !((n == 40 || n == 64) && strspn(head, "0123456789abcdefABCDEF") == n)) return 0;
    int objects = open_metadata(common, "objects", 1);
    if (objects < 0) return 0;
    close(objects);
    int refs = open_metadata(common, "refs", 1);
    if (refs < 0) return 0;
    close(refs);
    return 1;
}

// A .git file can also belong to a submodule. Require a common store
// and a reciprocal identity match before reporting a linked worktree.
int drift_git_checkout(int dir) {
    struct stat marker, back;
    if (fstatat(dir, ".git", &marker, AT_SYMLINK_NOFOLLOW) || (marker.st_flags & SF_DATALESS)) return 0;
    if (S_ISDIR(marker.st_mode)) {
        int admin = open_metadata(dir, ".git", 1);
        if (admin < 0) return 0;
        int ok = git_layout(admin, admin);
        close(admin);
        return ok;
    }
    char path[PATH_MAX];
    if (!S_ISREG(marker.st_mode) || !line(dir, ".git", path) || strncmp(path, "gitdir: ", 8)) return 0;
    int admin = open_metadata(dir, path + 8, 1);
    if (admin < 0) return 0;
    int result = 0;
    if (line(admin, "commondir", path)) {
        int common = open_metadata(admin, path, 1);
        if (common >= 0) {
            if (git_layout(admin, common) && line(admin, "gitdir", path)) {
                int file = open_metadata(admin, path, 0);
                if (file >= 0) {
                    if (!fstat(file, &back) && back.st_dev == marker.st_dev && back.st_ino == marker.st_ino)
                        result = 2;
                    close(file);
                }
            }
            close(common);
        }
    }
    close(admin);
    return result;
}
