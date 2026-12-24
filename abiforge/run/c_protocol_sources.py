# SPDX-License-Identifier: Apache-2.0
"""C text of the protocol providers and clients. See ``c_protocol_clients``.

``@name@`` marks a point where the renderer inserts the unchanged contract or
one provider edit.
"""

from __future__ import annotations

PREAMBLE = """\
#define _GNU_SOURCE 1
#include "api.h"
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/time.h>
"""
PARAMETERS = {
    "fcntl": "int fd, int cmd, ...",
    "setsockopt": (
        "int fd, int level, int optname, const void *optval, socklen_t optlen"
    ),
    "prctl": "int option, ...",
}
# Private record -> (C type whose layout the old slots copy, fields).
RECORDS: dict[str, tuple[str | None, tuple[tuple[str, str], ...]]] = {
    "flock": (
        "struct flock",
        (
            ("short", "l_type"),
            ("short", "l_whence"),
            ("off_t", "l_start"),
            ("off_t", "l_len"),
            ("pid_t", "l_pid"),
        ),
    ),
    "f_owner_ex": ("struct f_owner_ex", (("int", "type"), ("pid_t", "pid"))),
    "linger": ("struct linger", (("int", "l_onoff"), ("int", "l_linger"))),
    "timeval": ("struct timeval", (("time_t", "tv_sec"), ("suseconds_t", "tv_usec"))),
    "tcp_congestion": (None, (("char", "name[16]"),)),
    "comm": (None, (("char", "name[16]"),)),
}
_FCNTL_NONE = (
    "F_GETFD",
    "F_GETFL",
    "F_GETOWN",
    "F_GETSIG",
    "F_GETLEASE",
    "F_GETPIPE_SZ",
    "F_GET_SEALS",
)
_PRCTL_NONE = (
    "PR_GET_DUMPABLE",
    "PR_GET_KEEPCAPS",
    "PR_GET_TIMERSLACK",
)

_FCNTL_BODY = """\
static int call_flock(int fd, int cmd, struct wire_flock *wire) {
    struct flock real = {0};
    real.l_type = wire->l_type;
    real.l_whence = wire->l_whence;
    real.l_start = wire->l_start;
    real.l_len = wire->l_len;
    real.l_pid = wire->l_pid;
    int result = fcntl(fd, cmd, &real);
    if (result == 0 && (cmd == F_GETLK || cmd == F_OFD_GETLK)) {
        wire->l_type = real.l_type;
        wire->l_whence = real.l_whence;
        wire->l_start = real.l_start;
        wire->l_len = real.l_len;
        wire->l_pid = real.l_pid;
    }
    return result;
}
static int call_owner(int fd, int cmd, struct wire_f_owner_ex *wire) {
    struct f_owner_ex real = {0};
    if (cmd == F_SETOWN_EX) {
        real.type = wire->type;
        real.pid = wire->pid;
    }
    int result = fcntl(fd, cmd, &real);
    if (result == 0 && cmd == F_GETOWN_EX) {
        wire->type = real.type;
        wire->pid = real.pid;
    }
    return result;
}
/* Two decoders: the kernel has a separate user copy for each command. */
static int get_rw_hint(int fd, uint64_t *wire) {
    uint64_t real = 0;
    int result = fcntl(fd, F_GET_RW_HINT, &real);
    if (result == 0)
        wire[@pointee@F_GET_RW_HINT@] = real;
    return result;
}
static int set_rw_hint(int fd, const uint64_t *wire) {
    uint64_t real = wire[@pointee@F_SET_RW_HINT@];
    return fcntl(fd, F_SET_RW_HINT, &real);
}
@PROTOTYPE@ {
    @VOLATILE@int selected = cmd;
    switch (selected) {
@NONE@
        return fcntl(fd, cmd)@SOLO_RESULT@;
    }
    va_list args;
    va_start(args, cmd);
    /* One read for every command, as in glibc's fcntl64.c. */
    void *argument = va_arg(args, void *);
@FETCH@    va_end(args);
    switch (selected) {
    case F_DUPFD: case F_DUPFD_CLOEXEC: case F_SETFD: case F_SETFL:
    case F_SETOWN: case F_SETSIG: case F_SETLEASE: case F_NOTIFY:
    case F_SETPIPE_SZ: case F_ADD_SEALS:
        return fcntl(fd, cmd, (int)(intptr_t)argument);
    case F_SETLK: case F_SETLKW: case F_GETLK:
    case F_OFD_GETLK: case F_OFD_SETLK: case F_OFD_SETLKW:
        return call_flock(fd, cmd, argument);
    case F_SETOWN_EX: case F_GETOWN_EX:
        return call_owner(fd, cmd, argument);
    case F_GET_RW_HINT:
        return get_rw_hint(fd, argument);
    case F_SET_RW_HINT:
        return set_rw_hint(fd, argument);
    }
    errno = @UNSUPPORTED@;
    return -1;
}
"""
# optlen is the size of the caller's whole object, so every read is in bounds.
_SETSOCKOPT_BODY = """\
static int call_linger(int fd, const struct wire_linger *wire) {
    struct linger real = {.l_onoff = wire->l_onoff, .l_linger = wire->l_linger};
    return setsockopt(fd, SOL_SOCKET, SO_LINGER, &real, sizeof real);
}
static int call_timeval(int fd, int optname, const struct wire_timeval *wire) {
    struct timeval real = {.tv_sec = wire->tv_sec, .tv_usec = wire->tv_usec};
    return setsockopt(fd, SOL_SOCKET, optname, &real, sizeof real);
}
static int call_congestion(int fd, const struct wire_tcp_congestion *wire) {
    char real[16];
    memcpy(real, wire->name, sizeof real);
    real[15] = 0;
    return setsockopt(fd, IPPROTO_TCP, TCP_CONGESTION, real, strlen(real));
}
static int call_socket(int fd, int optname, const int *wire) {
    int real = wire[@pointee@SOL_SOCKET@];
    return setsockopt(fd, SOL_SOCKET, optname, &real, sizeof real);
}
static int call_tcp(int fd, int optname, const int *wire) {
    int real = wire[@pointee@IPPROTO_TCP@];
    return setsockopt(fd, IPPROTO_TCP, optname, &real, sizeof real);
}
static int call_ip(int fd, int optname, const int *wire) {
    int real = wire[@pointee@IPPROTO_IP@];
    return setsockopt(fd, IPPROTO_IP, optname, &real, sizeof real);
}
@PROTOTYPE@ {
    @VOLATILE@int selected = level;
    if (optlen < 64) {
        errno = EINVAL;
        return -1;
    }
@FETCH@    switch (selected) {
    case SOL_SOCKET:
        if (optname == SO_LINGER)
            return call_linger(fd, optval);
        if (optname == SO_RCVTIMEO || optname == SO_SNDTIMEO)
            return call_timeval(fd, optname, optval);
        return call_socket(fd, optname, optval);
    case IPPROTO_TCP:
        if (optname == TCP_CONGESTION)
            return call_congestion(fd, optval);
        return call_tcp(fd, optname, optval);
    case IPPROTO_IP:
        return call_ip(fd, optname, optval);
    }
    errno = @UNSUPPORTED@;
    return -1;
}
"""
_PRCTL_BODY = """\
static int call_name(int option, struct wire_comm *wire) {
    char real[16] = {0};
    if (option == PR_SET_NAME)
        memcpy(real, wire->name, sizeof real);
    int result = prctl(option, real);
    if (result == 0 && option == PR_GET_NAME)
        memcpy(wire->name, real, sizeof real);
    return result;
}
/* Three separate writers, as in the three put_user sites of the kernel. */
static int get_pdeathsig(int *wire) {
    int real;
    int result = prctl(PR_GET_PDEATHSIG, &real);
    if (result == 0)
        wire[@pointee@PR_GET_PDEATHSIG@] = real;
    return result;
}
static int get_child_subreaper(int *wire) {
    int real;
    int result = prctl(PR_GET_CHILD_SUBREAPER, &real);
    if (result == 0)
        wire[@pointee@PR_GET_CHILD_SUBREAPER@] = real;
    return result;
}
static int get_tsc(int *wire) {
    int real;
    int result = prctl(PR_GET_TSC, &real);
    if (result == 0)
        wire[@pointee@PR_GET_TSC@] = real;
    return result;
}
@PROTOTYPE@ {
    @VOLATILE@int selected = option;
    switch (selected) {
@NONE@
        return prctl(option, 0UL, 0UL, 0UL, 0UL)@SOLO_RESULT@;
    }
    va_list args;
    va_start(args, option);
    /* One read for every option, as in glibc's prctl.c. Only the two options
       that document the later arguments continue from the same position. */
    unsigned long argument = va_arg(args, unsigned long);
    unsigned long later[3] = {0};
@FETCH@    if (option == PR_SET_NO_NEW_PRIVS || option == PR_GET_NO_NEW_PRIVS)
        for (int i = 0; i < 3; ++i)
            later[i] = va_arg(args, unsigned long);
    va_end(args);
    switch (selected) {
    case PR_SET_PDEATHSIG: case PR_SET_DUMPABLE: case PR_SET_KEEPCAPS:
    case PR_SET_TIMERSLACK: case PR_SET_CHILD_SUBREAPER:
        return prctl(option, argument, 0UL, 0UL, 0UL);
    case PR_SET_NO_NEW_PRIVS: case PR_GET_NO_NEW_PRIVS:
        return prctl(option, argument, later[0], later[1], later[2]);
    case PR_SET_NAME: case PR_GET_NAME:
        return call_name(option, (struct wire_comm *)argument);
    case PR_GET_PDEATHSIG:
        return get_pdeathsig((int *)argument);
    case PR_GET_CHILD_SUBREAPER:
        return get_child_subreaper((int *)argument);
    case PR_GET_TSC:
        return get_tsc((int *)argument);
    }
    errno = @UNSUPPORTED@;
    return -1;
}
"""
BODIES = {
    "fcntl": (_FCNTL_BODY, ("flock", "f_owner_ex"), _FCNTL_NONE, "void *"),
    "setsockopt": (_SETSOCKOPT_BODY, ("linger", "timeval", "tcp_congestion"), (), ""),
    "prctl": (_PRCTL_BODY, ("comm",), _PRCTL_NONE, "unsigned long"),
}


# Client side. Every selector runs in its own forked child.
CLIENT_COMMON = r"""
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
static char line[256];
static int current;
static void setup_failed(const char *what) {
    fprintf(stderr, "selector %d: setup failed: %s: %s\n", current, what,
            strerror(errno));
    _exit(3);
}
/* A direct libc call that the environment must support. */
#define MUST(call) do { if ((long)(call) < 0) setup_failed(#call); } while (0)
#define SAY(...) do { size_t used = strlen(line); \
    snprintf(line + used, sizeof line - used, __VA_ARGS__); } while (0)
/* The call under test. The result is printed only where it is documented
   to be reproducible, so CALL reports success or the error number. */
#define CALL(call) do { errno = 0; result = (call); \
    if (result < 0) SAY("error %d", errno); else SAY("ok"); } while (0)
static const char *who(long pid) {
    return pid == getpid() ? "self" : pid == getppid() ? "parent" : "other";
}
static long result;
"""
CLIENT_MAIN = r"""
static int run(int index) {
    current = index;
    alarm(10);
    line[0] = 0;
    if (!select_and_run(index)) {
        fprintf(stderr, "no selector %d\n", index);
        return 2;
    }
    SAY("\n");
    size_t size = strlen(line);
    return write(1, line, size) == (ssize_t)size ? 0 : 4;
}
/* One child per selector: process attributes, locks and descriptors are new. */
int main(int argc, char **argv) {
    for (int i = 1; i < argc; ++i) {
        pid_t child = fork();
        int status;
        if (child < 0)
            return 5;
        if (child == 0)
            _exit(run(atoi(argv[i])));
        if (waitpid(child, &status, 0) != child)
            return 5;
        if (!WIFEXITED(status) || WEXITSTATUS(status)) {
            fprintf(stderr, "selector %s: wait status %d\n", argv[i], status);
            return 6;
        }
    }
    return 0;
}
"""
_FCNTL_CLIENT = r"""
static int one, two; /* two open file descriptions of one file */
static void open_two(void) {
    char name[] = "proto-XXXXXX";
    MUST(one = mkstemp(name));
    MUST(two = open(name, O_RDWR));
    MUST(unlink(name));
    MUST(ftruncate(one, 200));
    MUST(lseek(one, 10, SEEK_SET));
}
static int owner_type(void) {
    struct f_owner_ex owner;
    MUST(fcntl(one, F_GETOWN_EX, &owner));
    return owner.type;
}
/* [0] is the documented object, [1] is only used by a changed provider. */
static void set_lock(int cmd, pid_t pid) {
    struct flock real[2] = {
        {.l_type = F_WRLCK, .l_whence = SEEK_SET, .l_start = 100, .l_len = 50,
         .l_pid = pid},
        {.l_type = F_RDLCK, .l_whence = SEEK_CUR, .l_start = 130, .l_len = 60,
         .l_pid = 7}};
    struct flock decoy[2] = {
        {.l_type = F_WRLCK, .l_whence = SEEK_SET, .l_start = 300, .l_len = 7},
        {.l_type = F_RDLCK, .l_whence = SEEK_CUR, .l_start = 400, .l_len = 9,
         .l_pid = 7}};
    CALL(proto_fcntl(one, cmd, real, decoy));
    struct flock seen = {.l_type = F_WRLCK, .l_whence = SEEK_SET};
    MUST(fcntl(two, F_OFD_GETLK, &seen));
    SAY(" type=%d start=%ld len=%ld", seen.l_type, (long)seen.l_start,
        (long)seen.l_len);
}
static void get_lock(int cmd) {
    int ofd = cmd == F_OFD_GETLK;
    /* A process never conflicts with its own POSIX lock. */
    struct flock held = {.l_type = F_WRLCK, .l_whence = SEEK_SET,
                         .l_start = 100, .l_len = 50};
    MUST(fcntl(two, ofd ? F_SETLK : F_OFD_SETLK, &held));
    struct flock real[2] = {
        {.l_type = F_RDLCK, .l_whence = SEEK_CUR, .l_start = 80, .l_len = 100},
        {.l_type = F_RDLCK, .l_whence = SEEK_CUR, .l_start = 81, .l_len = 101}};
    struct flock decoy[2] = {
        {.l_type = F_RDLCK, .l_whence = SEEK_CUR, .l_start = 82, .l_len = 102},
        {.l_type = F_RDLCK, .l_whence = SEEK_CUR, .l_start = 83, .l_len = 103}};
    CALL(proto_fcntl(one, cmd, real, decoy));
    SAY(" type=%d whence=%d start=%ld len=%ld pid=", real[0].l_type,
        real[0].l_whence, (long)real[0].l_start, (long)real[0].l_len);
    /* An OFD lock has no owning process: the kernel reports -1. */
    if (real[0].l_pid == -1)
        SAY("-1");
    else
        SAY("%s", who(real[0].l_pid));
}
static volatile sig_atomic_t notified;
static void on_notify(int signal) { (void)signal; ++notified; }

static int select_and_run(int index) {
    int fds[2], fd;
    struct stat info;
    open_two();
    switch (index) {
    case 0:
        MUST(fcntl(one, F_SETFD, FD_CLOEXEC));
        CALL(proto_fcntl(one, F_GETFD));
        SAY(" flags=%ld", result);
        return 1;
    case 1:
        MUST(fcntl(one, F_SETFL, O_APPEND));
        CALL(proto_fcntl(one, F_GETFL));
        SAY(" flags=%#lx", result & (O_ACCMODE | O_APPEND | O_NONBLOCK));
        return 1;
    case 2:
        MUST(fcntl(one, F_SETOWN, getpid()));
        CALL(proto_fcntl(one, F_GETOWN));
        SAY(" owner=%s", who(result));
        return 1;
    case 3:
        MUST(fcntl(one, F_SETSIG, SIGUSR1));
        CALL(proto_fcntl(one, F_GETSIG));
        SAY(" signal=%ld", result);
        return 1;
    case 4:
        close(two);
        MUST(fcntl(one, F_SETLEASE, F_WRLCK));
        CALL(proto_fcntl(one, F_GETLEASE));
        SAY(" lease=%ld", result);
        return 1;
    case 5:
        MUST(pipe(fds));
        MUST(fcntl(fds[0], F_SETPIPE_SZ, 4096));
        CALL(proto_fcntl(fds[0], F_GETPIPE_SZ));
        SAY(" size=%ld", result);
        return 1;
    case 6:
        MUST(fd = memfd_create("proto", MFD_ALLOW_SEALING));
        MUST(fcntl(fd, F_ADD_SEALS, F_SEAL_GROW));
        CALL(proto_fcntl(fd, F_GET_SEALS));
        SAY(" seals=%ld", result);
        return 1;
    case 7:
        CALL(proto_fcntl(one, F_DUPFD, 40, 60));
        SAY(" fd=%ld cloexec=%d", result, fcntl((int)result, F_GETFD));
        return 1;
    case 8:
        CALL(proto_fcntl(one, F_DUPFD_CLOEXEC, 41, 61));
        SAY(" fd=%ld cloexec=%d", result, fcntl((int)result, F_GETFD));
        return 1;
    case 9:
        MUST(fcntl(one, F_SETFD, 0));
        CALL(proto_fcntl(one, F_SETFD, FD_CLOEXEC, 0));
        SAY(" flags=%d", fcntl(one, F_GETFD));
        return 1;
    case 10:
        CALL(proto_fcntl(one, F_SETFL, O_APPEND, O_NONBLOCK));
        SAY(" flags=%#x",
            fcntl(one, F_GETFL) & (O_ACCMODE | O_APPEND | O_NONBLOCK));
        return 1;
    case 11:
        CALL(proto_fcntl(one, F_SETOWN, getpid(), getppid()));
        SAY(" owner=%s", who(fcntl(one, F_GETOWN)));
        return 1;
    case 12:
        CALL(proto_fcntl(one, F_SETSIG, SIGUSR1, SIGUSR2));
        SAY(" signal=%d", fcntl(one, F_GETSIG));
        return 1;
    case 13:
        close(two);
        CALL(proto_fcntl(one, F_SETLEASE, F_WRLCK, F_UNLCK));
        SAY(" lease=%d", fcntl(one, F_GETLEASE));
        return 1;
    case 14: {
        char name[] = "proto-dir-XXXXXX", path[64];
        if (mkdtemp(name) == NULL)
            setup_failed("mkdtemp");
        MUST(fd = open(name, O_RDONLY | O_DIRECTORY));
        struct sigaction action = {.sa_handler = on_notify};
        MUST(sigaction(SIGIO, &action, NULL));
        CALL(proto_fcntl(fd, F_NOTIFY, DN_CREATE, DN_DELETE));
        snprintf(path, sizeof path, "%s/file", name);
        int file;
        MUST(file = open(path, O_CREAT | O_WRONLY, 0600));
        SAY(" created=%d", (int)notified);
        close(file);
        MUST(unlink(path));
        MUST(rmdir(name));
        return 1;
    }
    case 15:
        MUST(pipe(fds));
        CALL(proto_fcntl(fds[0], F_SETPIPE_SZ, 4096, 8192));
        SAY(" size=%d", fcntl(fds[0], F_GETPIPE_SZ));
        return 1;
    case 16:
        MUST(fd = memfd_create("proto", MFD_ALLOW_SEALING));
        CALL(proto_fcntl(fd, F_ADD_SEALS, F_SEAL_GROW, F_SEAL_SHRINK));
        SAY(" seals=%d", fcntl(fd, F_GET_SEALS));
        MUST(fstat(fd, &info));
        return 1;
    /* POSIX set operations document l_pid as ignored: pass a value. */
    case 17: set_lock(F_SETLK, 5); return 1;
    case 18: set_lock(F_SETLKW, 5); return 1;
    case 19: get_lock(F_GETLK); return 1;
    case 20: get_lock(F_OFD_GETLK); return 1;
    case 21: set_lock(F_OFD_SETLK, 0); return 1;
    case 22: set_lock(F_OFD_SETLKW, 0); return 1;
    case 23: {
        struct f_owner_ex real[2] = {{F_OWNER_PID, getpid()},
                                     {F_OWNER_TID, getppid()}};
        struct f_owner_ex decoy[2] = {{F_OWNER_TID, getpid()},
                                      {F_OWNER_TID, getppid()}};
        CALL(proto_fcntl(one, F_SETOWN_EX, real, decoy));
        struct f_owner_ex seen;
        MUST(fcntl(one, F_GETOWN_EX, &seen));
        SAY(" type=%d owner=%s", owner_type(), who(seen.pid));
        return 1;
    }
    case 24: {
        struct f_owner_ex held = {F_OWNER_PID, getpid()};
        MUST(fcntl(one, F_SETOWN_EX, &held));
        struct f_owner_ex real[2] = {{9, -9}, {9, -9}}, decoy[2] = {{9, -9}, {9, -9}};
        CALL(proto_fcntl(one, F_GETOWN_EX, real, decoy));
        SAY(" type=%d owner=%s", real[0].type, who(real[0].pid));
        return 1;
    }
    case 25: {
        uint64_t held = RWH_WRITE_LIFE_SHORT, real[2] = {77, 77}, decoy[2] = {77, 77};
        MUST(fcntl(one, F_SET_RW_HINT, &held));
        CALL(proto_fcntl(one, F_GET_RW_HINT, real, decoy));
        SAY(" hint=%llu", (unsigned long long)real[0]);
        return 1;
    }
    case 26: {
        uint64_t real[2] = {RWH_WRITE_LIFE_SHORT, RWH_WRITE_LIFE_MEDIUM};
        uint64_t decoy[2] = {RWH_WRITE_LIFE_LONG, RWH_WRITE_LIFE_EXTREME};
        CALL(proto_fcntl(one, F_SET_RW_HINT, real, decoy));
        uint64_t seen;
        MUST(fcntl(one, F_GET_RW_HINT, &seen));
        SAY(" hint=%llu", (unsigned long long)seen);
        return 1;
    }
    }
    return 0;
}
"""
_SETSOCKOPT_CLIENT = r"""
/* Integer options: the documented value and the value in element 1. */
static const struct option {
    int kind, level, name, value, other;
} options[] = {
    {SOCK_STREAM, SOL_SOCKET, SO_REUSEADDR, 1, 0},
    {SOCK_STREAM, SOL_SOCKET, SO_KEEPALIVE, 1, 0},
    {SOCK_DGRAM, SOL_SOCKET, SO_BROADCAST, 1, 0},
    {SOCK_STREAM, SOL_SOCKET, SO_RCVBUF, 8192, 16384},
    {SOCK_STREAM, SOL_SOCKET, SO_SNDBUF, 8192, 16384},
    {SOCK_STREAM, SOL_SOCKET, SO_PRIORITY, 3, 5},
    {SOCK_STREAM, SOL_SOCKET, SO_OOBINLINE, 1, 0},
    {SOCK_STREAM, SOL_SOCKET, SO_DONTROUTE, 1, 0},
    {SOCK_STREAM, SOL_SOCKET, SO_REUSEPORT, 1, 0},
    {SOCK_STREAM, SOL_SOCKET, SO_RCVLOWAT, 5, 9},
    {SOCK_DGRAM, SOL_SOCKET, SO_TIMESTAMP, 1, 0},
    {SOCK_STREAM, SOL_SOCKET, SO_LINGER, 0, 0},
    {SOCK_STREAM, SOL_SOCKET, SO_RCVTIMEO, 0, 0},
    {SOCK_STREAM, SOL_SOCKET, SO_SNDTIMEO, 0, 0},
    {SOCK_STREAM, IPPROTO_TCP, TCP_NODELAY, 1, 0},
    {SOCK_STREAM, IPPROTO_TCP, TCP_KEEPIDLE, 33, 44},
    {SOCK_STREAM, IPPROTO_TCP, TCP_KEEPINTVL, 34, 45},
    {SOCK_STREAM, IPPROTO_TCP, TCP_KEEPCNT, 5, 7},
    {SOCK_STREAM, IPPROTO_TCP, TCP_SYNCNT, 3, 4},
    {SOCK_STREAM, IPPROTO_TCP, TCP_USER_TIMEOUT, 1234, 4321},
    {SOCK_STREAM, IPPROTO_TCP, TCP_LINGER2, 7, 9},
    {SOCK_STREAM, IPPROTO_TCP, TCP_DEFER_ACCEPT, 1, 0},
    {SOCK_STREAM, IPPROTO_TCP, TCP_CONGESTION, 0, 0},
    {SOCK_DGRAM, IPPROTO_IP, IP_TTL, 33, 44},
    {SOCK_DGRAM, IPPROTO_IP, IP_TOS, 16, 8},
    {SOCK_DGRAM, IPPROTO_IP, IP_MTU_DISCOVER, IP_PMTUDISC_DONT, IP_PMTUDISC_DO},
    {SOCK_DGRAM, IPPROTO_IP, IP_RECVTTL, 1, 0},
    {SOCK_DGRAM, IPPROTO_IP, IP_PKTINFO, 1, 0},
    {SOCK_DGRAM, IPPROTO_IP, IP_RECVERR, 1, 0},
    {SOCK_DGRAM, IPPROTO_IP, IP_MULTICAST_TTL, 4, 6},
    {SOCK_DGRAM, IPPROTO_IP, IP_MULTICAST_LOOP, 0, 1},
    {SOCK_DGRAM, IPPROTO_IP, IP_FREEBIND, 1, 0},
    {SOCK_DGRAM, IPPROTO_IP, IP_RECVTOS, 1, 0},
};
static int select_and_run(int index) {
    if (index < 0 || (size_t)index >= sizeof options / sizeof *options)
        return 0;
    const struct option *o = &options[index];
    /* The whole object is passed: Linux accepts a longer optlen. */
    union {
        int number[16];
        struct linger linger[2];
        struct timeval time[2];
        char name[4][16];
    } sent = {{o->value, o->other}}, seen = {{0}};
    _Static_assert(sizeof sent == 64, "covers both layouts");
    int fd;
    MUST(fd = socket(AF_INET, o->kind | SOCK_CLOEXEC, 0));
    socklen_t length = sizeof seen;
    int record = o->level == SOL_SOCKET && o->name == SO_LINGER ? 1
        : o->level == SOL_SOCKET && (o->name == SO_RCVTIMEO || o->name == SO_SNDTIMEO)
        ? 2 : o->level == IPPROTO_TCP && o->name == TCP_CONGESTION ? 3 : 0;
    if (record == 1) {
        sent.linger[0] = (struct linger){1, 5};
        sent.linger[1] = (struct linger){0, 9};
    } else if (record == 2) {
        /* Whole multiples of a tick for every supported kernel HZ. */
        sent.time[0] = (struct timeval){3, 500000};
        sent.time[1] = (struct timeval){4, 100000};
    } else if (record == 3) {
        strcpy(sent.name[0], "reno");
        strcpy(sent.name[1], "no-such-name");
    }
    CALL(proto_setsockopt(fd, o->level, o->name, &sent, sizeof sent));
    MUST(getsockopt(fd, o->level, o->name, &seen, &length));
    if (record == 1)
        SAY(" onoff=%d linger=%d", seen.linger[0].l_onoff, seen.linger[0].l_linger);
    else if (record == 2)
        SAY(" sec=%ld usec=%ld", (long)seen.time[0].tv_sec, (long)seen.time[0].tv_usec);
    else if (record == 3)
        SAY(" name=%.16s", seen.name[0]);
    else
        SAY(" value=%d", seen.number[0]);
    return 1;
}
"""
_PRCTL_CLIENT = r"""
static int fetched(int option) {
    int value;
    MUST(prctl(option, &value));
    return value;
}
/* The two NO_NEW_PRIVS options document four arguments. They pass all four
   and then the surplus one. */
#define SET(option, value, other) \
    CALL(proto_prctl(option, (unsigned long)(value), (unsigned long)(other)))
static int select_and_run(int index) {
    int real[2] = {77, 77}, decoy[2] = {77, 77};
    switch (index) {
    case 0:
        MUST(prctl(PR_SET_DUMPABLE, 0UL));
        CALL(proto_prctl(PR_GET_DUMPABLE));
        SAY(" value=%ld", result);
        return 1;
    case 1:
        MUST(prctl(PR_SET_KEEPCAPS, 1UL));
        CALL(proto_prctl(PR_GET_KEEPCAPS));
        SAY(" value=%ld", result);
        return 1;
    case 2:
        MUST(prctl(PR_SET_TIMERSLACK, 12345UL));
        CALL(proto_prctl(PR_GET_TIMERSLACK));
        SAY(" value=%ld", result);
        return 1;
    case 3:
        SET(PR_SET_PDEATHSIG, SIGUSR1, SIGUSR2);
        SAY(" value=%d", fetched(PR_GET_PDEATHSIG));
        return 1;
    case 4:
        SET(PR_SET_DUMPABLE, 0, 1);
        SAY(" value=%d", prctl(PR_GET_DUMPABLE));
        return 1;
    case 5:
        SET(PR_SET_KEEPCAPS, 1, 0);
        SAY(" value=%d", prctl(PR_GET_KEEPCAPS));
        return 1;
    case 6:
        SET(PR_SET_TIMERSLACK, 12345, 54321);
        SAY(" value=%d", prctl(PR_GET_TIMERSLACK));
        return 1;
    case 7:
        SET(PR_SET_CHILD_SUBREAPER, 1, 0);
        SAY(" value=%d", fetched(PR_GET_CHILD_SUBREAPER));
        return 1;
    case 8:
        CALL(proto_prctl(PR_SET_NO_NEW_PRIVS, 1UL, 0UL, 0UL, 0UL, 1UL));
        SAY(" value=%d", prctl(PR_GET_NO_NEW_PRIVS, 0UL, 0UL, 0UL, 0UL));
        return 1;
    case 9:
        MUST(prctl(PR_SET_NO_NEW_PRIVS, 1UL, 0UL, 0UL, 0UL));
        CALL(proto_prctl(PR_GET_NO_NEW_PRIVS, 0UL, 0UL, 0UL, 0UL, 1UL));
        SAY(" value=%ld", result);
        return 1;
    case 10: {
        char name[2][16] = {"documented", "second"}, other[2][16] = {"third", "fourth"};
        char seen[16];
        CALL(proto_prctl(PR_SET_NAME, name, other));
        MUST(prctl(PR_GET_NAME, seen));
        SAY(" name=%.16s", seen);
        return 1;
    }
    case 11: {
        char name[2][16] = {"unset", "unset"}, other[2][16] = {"unset", "unset"};
        MUST(prctl(PR_SET_NAME, "documented"));
        CALL(proto_prctl(PR_GET_NAME, name, other));
        SAY(" name=%.16s", name[0]);
        return 1;
    }
    case 12:
        MUST(prctl(PR_SET_PDEATHSIG, (unsigned long)SIGUSR1));
        CALL(proto_prctl(PR_GET_PDEATHSIG, real, decoy));
        SAY(" value=%d", real[0]);
        return 1;
    case 13:
        MUST(prctl(PR_SET_CHILD_SUBREAPER, 1UL));
        CALL(proto_prctl(PR_GET_CHILD_SUBREAPER, real, decoy));
        SAY(" value=%d", real[0]);
        return 1;
    case 14:
        CALL(proto_prctl(PR_GET_TSC, real, decoy));
        SAY(" value=%d", real[0]);
        return 1;
    }
    return 0;
}
"""
CLIENTS = {
    "fcntl": _FCNTL_CLIENT,
    "setsockopt": _SETSOCKOPT_CLIENT,
    "prctl": _PRCTL_CLIENT,
}

# One documented fact per line of output, compared with ``LAYOUTS`` in
# ``c_protocol_clients`` before anything is built from these sources.
FACTS_MAIN = """
#include <stdio.h>
#define VALUE(name) printf("%s %ld\\n", #name, (long)(name))
#define SIZE(type) printf("sizeof(%s) %zu\\n", #type, sizeof(type))
#define OFFSET(type, field) \\
    printf("offsetof(%s, %s) %zu\\n", #type, #field, offsetof(type, field))
"""
