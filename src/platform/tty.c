#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

// Inline sessions keep their output in scrollback, so nothing here switches
// to the alternate screen. A signal must always leave a usable terminal:
// cursor visible, echo restored and no program status still working.
static struct termios saved;
static volatile sig_atomic_t active, quiet, stopped, status, resumed;

// What tells a deliberate Return from a held or a pasted one is measured here
// and judged in return_counts. The last Return, the question and the last key
// have a time each.
static const int MS = 1000000, BEHIND_MS = 25;
static volatile uint64_t entered;
static uint64_t asked;
static uint64_t typed;
// The last call took a byte, so one that already waits came right behind it,
// also when this program was held up in between.
static int taken;
static struct { int rest, shown, apart, alone; } last;

static uint64_t now(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC); }

static int since(uint64_t then, uint64_t at) { return at < then ? 0 : (at - then) / MS > INT32_MAX ? INT32_MAX : (int)((at - then) / MS); }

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
    // The shell was on this screen, and its last key was Return.
    entered = now();
    resumed = 1;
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
    resumed = 0;
    entered = now();
    asked = 0;
    taken = 0;
    memset(&last, 0, sizeof last);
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

int drift_tty_rows(void) {
    struct winsize size;
    return ioctl(STDOUT_FILENO, TIOCGWINSZ, &size) ? 0 : size.ws_row;
}

// Milliseconds since the last Return and since the question appeared, now and
// when the last key came, then what lay between that key and the one before,
// and whether it came by itself.
int drift_tty_pause(int which) {
    switch (which) {
        case 0: return since(entered, now());
        case 1: return since(asked, now());
        case 2: return last.rest;
        case 3: return last.shown;
        case 4: return last.apart;
        default: return last.alone;
    }
}

// A question is on the screen from here on.
void drift_tty_asked(void) { asked = now(); }

// Once after each return from the background.
int drift_tty_resumed(void) {
    int was = resumed;
    resumed = 0;
    return was;
}

// One key, or -1 at the deadline, on a signal and at end of input.
int drift_tty_key(int wait_ms) {
    if (!active || stopped) return -1;
    struct pollfd input = { STDIN_FILENO, POLLIN, 0 };
    int behind = taken && poll(&input, 1, 0) > 0;
    taken = 0;
    if (poll(&input, 1, wait_ms) <= 0 || stopped) return -1;
    unsigned char c;
    ssize_t n = read(STDIN_FILENO, &c, 1);
    if (n != 1) return input.revents & (POLLHUP | POLLERR) ? -2 : -1;
    uint64_t at = now();
    taken = 1;
    int enter = c == '\r' || c == '\n';
    last.rest = since(entered, at);
    last.shown = since(asked, at);
    last.apart = since(typed, at);
    // Only a Return waits to see whether more of the same text follows.
    last.alone = !behind && enter && poll(&input, 1, BEHIND_MS) == 0;
    if (enter) entered = at;
    typed = at;
    if (c != 27) return c;
    // Discard an escape sequence. A lone Escape cancels, an arrow does not.
    unsigned char rest[32];
    if (poll(&input, 1, BEHIND_MS) <= 0) return 27;
    n = read(STDIN_FILENO, rest, sizeof rest);
    if (n >= 2 && (rest[0] == '[' || rest[0] == 'O')) {
        if (rest[1] == 'A') return 'k';
        if (rest[1] == 'B') return 'j';
    }
    return 0;
}
