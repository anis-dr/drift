// Create or verify one flat batch at a time. The Python driver supplies only
// generated relative names and runs us inside its private sample directory.
#include <dirent.h>
#include <err.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/mount.h>
#include <unistd.h>

static void reserve(int fd) {
    struct statfs fs;
    if (fstatfs(fd, &fs)) err(1, "fstatfs");
    if ((unsigned long long)fs.f_bavail * fs.f_bsize < (8ULL << 30))
        errx(1, "less than 8 GiB reserve");
}

int main(int argc, char **argv) {
    if (argc != 2 || (strcmp(argv[1], "create") && strcmp(argv[1], "verify")))
        errx(1, "use create or verify");
    int create = !strcmp(argv[1], "create");
    char path[128], name[32], data[4096];
    int count, blocks;
    while (scanf("%127s%d%d", path, &count, &blocks) == 3) {
        int dir = open(path, O_DIRECTORY | O_NOFOLLOW);
        if (dir < 0) err(1, "%s", path);
        for (int i = 0; i < count; ++i) {
            if (i % 8192 == 0) reserve(dir);
            snprintf(name, sizeof(name), "item-%06d.dat", i);
            if (create) {
                int fd = openat(dir, name, O_CREAT | O_EXCL | O_WRONLY, 0600);
                if (fd < 0) err(1, "%s/%s", path, name);
                if (!i) {
                    for (int j = 0; j < blocks; ++j) {
                        arc4random_buf(data, sizeof(data));
                        if (write(fd, data, sizeof(data)) != sizeof(data)) err(1, "write");
                    }
                }
                if (close(fd)) err(1, "close");
            } else {
                struct stat st;
                if (fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW)) err(1, "%s/%s", path, name);
                if (!S_ISREG(st.st_mode) || st.st_nlink != 1 ||
                    st.st_size != (i ? 0 : blocks * 4096) || st.st_blocks * 512 != st.st_size)
                    errx(1, "unexpected file %s/%s", path, name);
            }
        }
        if (!create) {
            DIR *stream = fdopendir(dir);
            if (!stream) err(1, "fdopendir");
            struct dirent *entry;
            while ((entry = readdir(stream)))
                if (strcmp(entry->d_name, ".") && strcmp(entry->d_name, "..")) --count;
            if (count) errx(1, "unexpected contents in %s", path);
            closedir(stream);
        } else close(dir);
        puts("ok");
    }
    return ferror(stdin) ? 1 : 0;
}
