// Loaded into the release binary by tests/test_performance.py to prove that
// the budgets notice a mistake. SLOWER names one, and it happens at every
// batch of names that Drift reads from a folder.
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/stat.h>
#include <unistd.h>

static void look(int folder, long times) {
    struct stat st;
    while (times-- > 0) fstat(folder, &st);
}

static void *_Atomic held;

static void keep(size_t size) {
    void **more = malloc(size);
    if (!more) return;
    memset(more, 1, size);
    *more = atomic_exchange(&held, more);
}

// The tenth folder that was read, and that one again each time.
static int tenth(int folder) {
    static atomic_long folders;
    static _Atomic ino_t skipped;
    static _Thread_local ino_t last;
    struct stat st;
    if (fstat(folder, &st)) return 0;
    if (st.st_ino != last && atomic_fetch_add(&folders, 1) == 9) skipped = st.st_ino;
    last = st.st_ino;
    return st.st_ino == skipped;
}

static int slower(int folder, void *list, void *out, size_t size, uint64_t options) {
    static atomic_long seen;
    int n = getattrlistbulk(folder, list, out, size, options);
    const char *mistake = getenv("SLOWER");
    if (n <= 0 || !mistake) return n;
    long before = atomic_fetch_add(&seen, n);
    // Asks about every entry over and over.
    if (!strcmp(mistake, "work")) look(folder, n * 24L);
    // Costs more for every entry that came before.
    if (!strcmp(mistake, "growth")) look(folder, n * before / 1500);
    // Keeps something for every entry until the end.
    if (!strcmp(mistake, "memory")) keep(n * 512L);
    // Is fast because it leaves one folder out.
    if (!strcmp(mistake, "missing") && tenth(folder)) return 0;
    return n;
}

__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hooks[] = {{(void *)slower, (void *)getattrlistbulk}};
