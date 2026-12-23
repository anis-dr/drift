// Observe metadata selection without modifying results or injecting errors.
// The tiny directory containing metadata-witness fits in one bulk batch.
#include <fcntl.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/stat.h>
#include <unistd.h>

static _Atomic int bulk, scalar;

static int observed_bulk(int fd, void *query, void *data, size_t bytes, uint64_t options) {
    int count = getattrlistbulk(fd, query, data, bytes, options);
    if (count > 0) bulk = 1;
    return count;
}

static int observed_stat(int fd, const char *name, struct stat *st, int flags) {
    if (!strcmp(name, "metadata-witness") && (flags & AT_SYMLINK_NOFOLLOW)) scalar = 1;
    return fstatat(fd, name, st, flags);
}

__attribute__((destructor)) static void report(void) {
    fprintf(stderr, "bulk=%d scalar=%d\n", bulk, scalar);
}

__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hooks[] = {
    {(void *)observed_bulk, (void *)getattrlistbulk},
    {(void *)observed_stat, (void *)fstatat}
};
