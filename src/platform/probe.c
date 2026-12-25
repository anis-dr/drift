#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

// One read-only program that answers while something else is working. The
// caller asks for its answer and can end it at any time, so a program that
// hangs never holds up a cancelled run.
static pid_t child;
static int from = -1;

// words are NUL-terminated and follow each other. An empty one ends a list.
static int split(char *words, size_t len, char **out, int room) {
    int n = 0;
    for (size_t at = 0; at < len && n < room - 1; at += strlen(words + at) + 1) out[n++] = words + at;
    out[n] = NULL;
    return n;
}

void drift_probe_stop(void) {
    if (from >= 0) close(from);
    from = -1;
    if (!child) return;
    kill(child, SIGKILL);
    while (waitpid(child, NULL, 0) < 0 && errno == EINTR) {}
    child = 0;
}

int drift_probe_start(const unsigned char *args, size_t args_len, const unsigned char *env, size_t env_len) {
    static char words[4096], names[4096];
    char *argv[16], *envp[16];
    if (child || !args_len || args_len >= sizeof words || env_len >= sizeof names) return 0;
    memcpy(words, args, args_len);
    words[args_len] = 0;
    memcpy(names, env, env_len);
    names[env_len] = 0;
    if (!split(words, args_len, argv, 16)) return 0;
    split(names, env_len, envp, 16);
    int ends[2];
    if (pipe(ends)) return 0;
    posix_spawn_file_actions_t files;
    posix_spawnattr_t how;
    posix_spawn_file_actions_init(&files);
    posix_spawnattr_init(&how);
    posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0);
    posix_spawn_file_actions_adddup2(&files, ends[1], 1);
    posix_spawn_file_actions_addopen(&files, 2, "/dev/null", O_WRONLY, 0);
    posix_spawn_file_actions_addchdir_np(&files, "/");
    sigset_t plain, none;
    sigfillset(&plain);
    sigemptyset(&none);
    posix_spawnattr_setsigdefault(&how, &plain);
    posix_spawnattr_setsigmask(&how, &none);
    posix_spawnattr_setflags(&how, POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK);
    int failed = posix_spawnp(&child, argv[0], &files, &how, argv, envp);
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&how);
    close(ends[1]);
    if (failed) { child = 0; close(ends[0]); return 0; }
    fcntl(ends[0], F_SETFD, FD_CLOEXEC);
    fcntl(ends[0], F_SETFL, O_NONBLOCK);
    from = ends[0];
    return 1;
}

// The whole answer, -1 while it is not there yet, and -2 when there is none:
// the program failed or wrote more than fits. An answer of a pipe's size or
// more waits for a reader and then counts as too long.
int drift_probe_answer(unsigned char *out, size_t room) {
    if (!child) return -2;
    int status;
    pid_t done = waitpid(child, &status, WNOHANG);
    if (!done || (done < 0 && errno == EINTR)) return -1;
    child = 0;
    size_t n = 0;
    ssize_t got = 0;
    while (done > 0 && n < room && (got = read(from, out + n, room - n)) > 0) n += got;
    close(from);
    from = -1;
    return done > 0 && WIFEXITED(status) && !WEXITSTATUS(status) && n < room ? (int)n : -2;
}
