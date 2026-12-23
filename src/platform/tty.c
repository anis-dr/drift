#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stddef.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

// Inline sessions keep their output in scrollback, so nothing here switches
// to the alternate screen. A signal must always leave a usable terminal:
// cursor visible, echo restored and no program status still working.
static struct termios saved;
static volatile sig_atomic_t active, quiet, stopped, status;

static const char SHOW[] = "\r\033[2K\033[?25h";
static const char HIDE[] = "\033[?25l";
static const char IDLE[] = "\033]7501;state=idle:app=drift\033\\";

static void emit(const char *text, size_t n) {
    while (n) {
        ssize_t done = write(STDOUT_FILENO, text, n);
        if (done < 0 && errno == EINTR) continue;
        if (done <= 0) return;
        text += done;
        n -= done;
    }
}

static void silence(int on) {
    struct termios t = saved;
    if (on) {
        t.c_lflag &= ~(ECHO | ICANON);
        t.c_cc[VMIN] = 0;
        t.c_cc[VTIME] = 0;
    }
    tcsetattr(STDIN_FILENO, TCSANOW, &t);
}

static void interrupted(int sig) {
    int prior = errno;
    if (stopped) {
        silence(0);
        emit(SHOW, sizeof SHOW - 1);
        if (status) emit(IDLE, sizeof IDLE - 1);
        _exit(128 + sig);
    }
    stopped = sig;
    errno = prior;
}

static void suspended(int sig) {
    int prior = errno;
    silence(0);
    emit(SHOW, sizeof SHOW - 1);
    if (status) emit(IDLE, sizeof IDLE - 1);
    struct sigaction act = { .sa_handler = SIG_DFL }, old;
    sigaction(sig, &act, &old);
    sigset_t set, mask;
    sigemptyset(&set);
    sigaddset(&set, sig);
    raise(sig);
    sigprocmask(SIG_UNBLOCK, &set, &mask);
    // Execution resumes here after SIGCONT.
    sigprocmask(SIG_SETMASK, &mask, NULL);
    sigaction(sig, &old, NULL);
    if (quiet) { silence(1); emit(HIDE, sizeof HIDE - 1); }
    errno = prior;
}

static void restore(void) {
    if (!active) return;
    active = 0;
    silence(0);
    if (quiet) emit(SHOW, sizeof SHOW - 1);
    quiet = 0;
}

int drift_tty_begin(int reporting) {
    static int registered;
    if (active) return 1;
    if (tcgetattr(STDIN_FILENO, &saved)) return 0;
    stopped = 0;
    status = reporting;
    active = 1;
    struct sigaction act = { .sa_handler = interrupted };
    sigaction(SIGINT, &act, NULL);
    sigaction(SIGTERM, &act, NULL);
    sigaction(SIGHUP, &act, NULL);
    act.sa_handler = suspended;
    act.sa_flags = SA_RESTART;
    sigaction(SIGTSTP, &act, NULL);
    if (!registered) { registered = 1; atexit(restore); }
    return 1;
}

// Quiet while work is drawn. Prompts and child tools need normal input.
int drift_tty_quiet(int on) {
    if (!active) return 0;
    if (on == quiet) return 1;
    quiet = on;
    silence(on);
    if (on) emit(HIDE, sizeof HIDE - 1);
    else emit(SHOW, sizeof SHOW - 1);
    return 1;
}

int drift_tty_end(void) {
    restore();
    int caught = stopped;
    struct sigaction act = { .sa_handler = SIG_DFL };
    sigaction(SIGINT, &act, NULL);
    sigaction(SIGTERM, &act, NULL);
    sigaction(SIGHUP, &act, NULL);
    sigaction(SIGTSTP, &act, NULL);
    return caught;
}

int drift_tty_stopped(void) { return stopped; }

// Typed before a question was visible, so never an answer to it.
int drift_tty_flush(void) { return tcflush(STDIN_FILENO, TCIFLUSH); }

int drift_tty_columns(void) {
    struct winsize size;
    return ioctl(STDOUT_FILENO, TIOCGWINSZ, &size) ? 0 : size.ws_col;
}

// One key, or -1 at the deadline, on a signal and at end of input.
int drift_tty_key(int wait_ms) {
    if (!active || stopped) return -1;
    struct pollfd input = { STDIN_FILENO, POLLIN, 0 };
    if (poll(&input, 1, wait_ms) <= 0 || stopped) return -1;
    unsigned char c;
    ssize_t n = read(STDIN_FILENO, &c, 1);
    if (n != 1) return input.revents & (POLLHUP | POLLERR) ? -2 : -1;
    if (c != 27) return c;
    // Discard an escape sequence. A lone Escape cancels, an arrow does not.
    unsigned char rest[32];
    if (poll(&input, 1, 25) <= 0) return 27;
    n = read(STDIN_FILENO, rest, sizeof rest);
    if (n >= 2 && (rest[0] == '[' || rest[0] == 'O')) {
        if (rest[1] == 'A') return 'k';
        if (rest[1] == 'B') return 'j';
    }
    return 0;
}
