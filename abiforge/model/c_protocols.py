# SPDX-License-Identifier: Apache-2.0
"""Documented contracts of Linux C protocols with one entry and many selectors.

Everything here is written down from the manual pages, glibc 2.39 and Linux
6.12, before any build. ``Argument.ctype``, ``size`` and ``register`` and
``Selector.number`` describe the x86-64 LP64 call. They never take part in
the derivation of dependencies: ``c_protocol_classes.refute_merge`` uses them
to show that grouping by such facts is wrong.

A site is shared only when the cited source has one physical decoder (or one
definition) for the selectors that name it. A common type is not evidence of
a common decoder: ``F_GET_RW_HINT`` and ``F_SET_RW_HINT`` have separate
user copies in the kernel and so separate sites.
"""

from __future__ import annotations

from dataclasses import dataclass

_FCNTL2 = "man fcntl(2)"
_PRCTL2 = "man prctl(2)"
_GLIBC = "glibc 2.39 sysdeps/unix/sysv/linux/"
_LINUX = "Linux 6.12 "


@dataclass(frozen=True)
class Record:
    """A payload with one definition in a provider, and its contract fields."""

    name: str
    fields: tuple[str, ...]
    source: str


@dataclass(frozen=True)
class Site:
    """A decoder that the cited source shares between selectors."""

    name: str
    source: str


@dataclass(frozen=True)
class Argument:
    """``kind`` is none, scalar, record (also a string buffer) or pointee."""

    kind: str
    ctype: str = ""
    record: str = ""
    size: int = 0  # bytes of the scalar, or behind the pointer
    register: str = ""


@dataclass(frozen=True)
class Selector:
    """One documented operation.

    ``reads`` and ``writes`` are record fields, or ``value`` for a pointer to
    a scalar. ``site`` names a shared decoder; when empty, no shared decoder
    is documented and the selector decodes its own pointee.
    """

    name: str
    key: tuple[str, ...]
    argument: Argument
    reads: tuple[str, ...]
    writes: tuple[str, ...]
    site: str
    source: str
    number: int = 0


@dataclass(frozen=True)
class Unknown:
    """A real selector without one usable contract. It gets no class."""

    name: str
    reason: str
    source: str


@dataclass(frozen=True)
class Protocol:
    """``passing``, ``admissible`` and ``observable`` state the contract in prose.

    They are, in order, the argument passing rule, the edits that the model
    admits, and what a header and stripped-binary comparison (L2) can see.
    They are required, and no class is derived from them.
    """

    name: str
    symbol: str
    prototype: str
    headers: tuple[str, ...]
    selectors: tuple[Selector, ...]
    unknown: tuple[Unknown, ...]
    atoms: tuple[str, ...]
    sources: tuple[str, ...]
    records: tuple[Record, ...] = ()
    sites: tuple[Site, ...] = ()
    passing: str = ""
    admissible: str = ""
    observable: str = ""

    @property
    def variadic(self) -> bool:
        return "..." in self.prototype


def _all(
    names: dict[str, int],
    argument: Argument,
    source: str,
    *,
    reads: tuple[str, ...] = (),
    writes: tuple[str, ...] = (),
    site: str = "",
    level: str = "",
) -> tuple[Selector, ...]:
    prefix = (level,) if level else ()
    return tuple(
        Selector(
            name, (*prefix, name), argument, reads, writes, site, source, number=number
        )
        for name, number in names.items()
    )


_NONE = Argument("none")

# --- fcntl -----------------------------------------------------------------

_INT_RDX = Argument("scalar", "int", size=4, register="rdx")
_FLOCK = Argument("record", "struct flock *", "flock", 32, "rdx")
_OWNER = Argument("record", "struct f_owner_ex *", "f_owner_ex", 8, "rdx")
_HINT = Argument("pointee", "uint64_t *", size=8, register="rdx")
_LOCK_INPUT = ("l_type", "l_whence", "l_start", "l_len")
_LOCK = (*_LOCK_INPUT, "l_pid")
_OWNER_FIELDS = ("type", "pid")

_FCNTL = Protocol(
    name="fcntl",
    symbol="proto_fcntl",
    prototype="int proto_fcntl(int fd, int cmd, ...)",
    headers=("fcntl.h", "stdint.h"),
    selectors=(
        *_all(
            {
                "F_GETFD": 1,
                "F_GETFL": 3,
                "F_GETOWN": 9,
                "F_GETSIG": 11,
                "F_GETLEASE": 1025,
                "F_GETPIPE_SZ": 1032,
                "F_GET_SEALS": 1034,
            },
            _NONE,
            f"{_FCNTL2}: (void) in the operation heading",
        ),
        *_all(
            {
                "F_DUPFD": 0,
                "F_DUPFD_CLOEXEC": 1030,
                "F_SETFD": 2,
                "F_SETFL": 4,
                "F_SETOWN": 8,
                "F_SETSIG": 10,
                "F_SETLEASE": 1024,
                "F_NOTIFY": 1026,
                "F_SETPIPE_SZ": 1031,
                "F_ADD_SEALS": 1033,
            },
            _INT_RDX,
            f"{_FCNTL2}: (int) in the operation heading",
        ),
        *_all(
            {"F_SETLK": 6, "F_SETLKW": 7},
            _FLOCK,
            f"{_FCNTL2}, Advisory record locking; {_LINUX}fs/locks.c flock_to_posix_lock, fcntl_setlk",
            reads=_LOCK_INPUT,
        ),
        *_all(
            {"F_GETLK": 5},
            _FLOCK,
            f"{_FCNTL2}, Advisory record locking; {_LINUX}fs/locks.c fcntl_getlk, posix_lock_to_flock",
            reads=_LOCK_INPUT,
            writes=_LOCK,
        ),
        *_all(
            {"F_OFD_GETLK": 36},
            _FLOCK,
            f"{_FCNTL2}, Open file description locks: l_pid must be zero; {_LINUX}fs/locks.c fcntl_getlk",
            reads=_LOCK,
            writes=_LOCK,
        ),
        *_all(
            {"F_OFD_SETLK": 37, "F_OFD_SETLKW": 38},
            _FLOCK,
            f"{_FCNTL2}, Open file description locks: l_pid must be zero; {_LINUX}fs/locks.c fcntl_setlk",
            reads=_LOCK,
        ),
        *_all(
            {"F_SETOWN_EX": 15},
            _OWNER,
            f"{_FCNTL2}, Managing signals; {_LINUX}fs/fcntl.c f_setown_ex",
            reads=_OWNER_FIELDS,
        ),
        *_all(
            {"F_GETOWN_EX": 16},
            _OWNER,
            f"{_FCNTL2}, Managing signals; {_LINUX}fs/fcntl.c f_getown_ex",
            writes=_OWNER_FIELDS,
        ),
        *_all(
            {"F_GET_RW_HINT": 1035},
            _HINT,
            f"{_FCNTL2}, File read/write hints; {_LINUX}fs/fcntl.c fcntl_get_rw_hint (its own copy_to_user)",
            writes=("value",),
        ),
        *_all(
            {"F_SET_RW_HINT": 1036},
            _HINT,
            f"{_FCNTL2}, File read/write hints; {_LINUX}fs/fcntl.c fcntl_set_rw_hint (its own copy_from_user)",
            reads=("value",),
        ),
    ),
    unknown=tuple(
        Unknown(
            name,
            "documented, but the kernel removed the operation: EINVAL since Linux 5.18",
            f"{_FCNTL2}, File read/write hints; Linux commit 7b12e49669c9 (fs: remove fs.f_write_hint)",
        )
        for name in ("F_GET_FILE_RW_HINT", "F_SET_FILE_RW_HINT")
    ),
    atoms=(
        "fetch",
        *(f"flock.{field}" for field in _LOCK),
        *(f"f_owner_ex.{field}" for field in _OWNER_FIELDS),
        "pointee@F_GET_RW_HINT",
        "pointee@F_SET_RW_HINT",
    ),
    sources=(_FCNTL2, f"{_GLIBC}fcntl64.c", f"{_LINUX}fs/fcntl.c do_fcntl"),
    records=(
        Record("flock", _LOCK, f"{_FCNTL2}, Advisory record locking: struct flock"),
        Record(
            "f_owner_ex",
            _OWNER_FIELDS,
            f"{_FCNTL2}, Managing signals: struct f_owner_ex",
        ),
    ),
    sites=(
        Site(
            "fetch",
            f"{_GLIBC}fcntl64.c __libc_fcntl64: one va_arg (ap, void *) before the command is examined",
        ),
    ),
    passing=(
        "SysV AMD64 psABI 3.2.3: fd in EDI, cmd in ESI, the one optional argument "
        "in RDX as an int or a pointer. The command alone selects its type "
        f"({_FCNTL2})."
    ),
    admissible=(
        "Any set of atoms: the shared variadic read takes the next argument, a "
        "field of struct flock or struct f_owner_ex moves to a new slot after "
        "the old record, or one uint64_t hint decoder uses the next element. "
        f"Decoders follow {_GLIBC}fcntl64.c and {_LINUX}fs/fcntl.c, fs/locks.c."
    ),
    observable=(
        "The header shows int, int and an ellipsis, and the binary one export. "
        "C17 6.7.6.3p9 gives no information on the types after the ellipsis, so "
        "no atom is visible at L2."
    ),
)

# --- setsockopt ------------------------------------------------------------

_INT_PTR = Argument("pointee", "int *", size=4, register="rcx")
_VALUE = ("value",)
_LINGER_FIELDS = ("l_onoff", "l_linger")
_TIMEVAL_FIELDS = ("tv_sec", "tv_usec")

_SETSOCKOPT = Protocol(
    name="setsockopt",
    symbol="proto_setsockopt",
    prototype=(
        "int proto_setsockopt(int fd, int level, int optname, "
        "const void *optval, socklen_t optlen)"
    ),
    headers=("sys/socket.h", "netinet/in.h", "netinet/tcp.h", "sys/time.h"),
    selectors=(
        *_all(
            {
                "SO_REUSEADDR": 2,
                "SO_KEEPALIVE": 9,
                "SO_BROADCAST": 6,
                "SO_RCVBUF": 8,
                "SO_SNDBUF": 7,
                "SO_PRIORITY": 12,
                "SO_OOBINLINE": 10,
                "SO_DONTROUTE": 5,
                "SO_REUSEPORT": 15,
                "SO_RCVLOWAT": 18,
                "SO_TIMESTAMP": 29,
            },
            _INT_PTR,
            f"man socket(7), Socket options; {_LINUX}net/core/sock.c sk_setsockopt",
            reads=_VALUE,
            site="SOL_SOCKET",
            level="SOL_SOCKET",
        ),
        *_all(
            {"SO_LINGER": 13},
            Argument("record", "struct linger *", "linger", 8, "rcx"),
            f"man socket(7), SO_LINGER; {_LINUX}net/core/sock.c sk_setsockopt "
            "(a second copy into struct linger; the common int copy is not used)",
            reads=_LINGER_FIELDS,
            level="SOL_SOCKET",
        ),
        *_all(
            {"SO_RCVTIMEO": 20, "SO_SNDTIMEO": 21},
            Argument("record", "struct timeval *", "timeval", 16, "rcx"),
            f"man socket(7), SO_RCVTIMEO and SO_SNDTIMEO; {_LINUX}net/core/sock.c sock_set_timeout, "
            "sock_copy_user_timeval (the common int copy is not used)",
            reads=_TIMEVAL_FIELDS,
            level="SOL_SOCKET",
        ),
        *_all(
            {
                "TCP_NODELAY": 1,
                "TCP_KEEPIDLE": 4,
                "TCP_KEEPINTVL": 5,
                "TCP_KEEPCNT": 6,
                "TCP_SYNCNT": 7,
                "TCP_USER_TIMEOUT": 18,
                "TCP_LINGER2": 8,
                "TCP_DEFER_ACCEPT": 9,
            },
            _INT_PTR,
            f"man tcp(7), Socket options; {_LINUX}net/ipv4/tcp.c do_tcp_setsockopt",
            reads=_VALUE,
            site="IPPROTO_TCP",
            level="IPPROTO_TCP",
        ),
        *_all(
            {"TCP_CONGESTION": 13},
            Argument("record", "char *", "tcp_congestion", 16, "rcx"),
            f"man tcp(7), TCP_CONGESTION; {_LINUX}net/ipv4/tcp.c do_tcp_setsockopt "
            "(strncpy_from_sockptr before the common int copy)",
            reads=("name",),
            level="IPPROTO_TCP",
        ),
        *_all(
            {
                "IP_TTL": 2,
                "IP_TOS": 1,
                "IP_MTU_DISCOVER": 10,
                "IP_RECVTTL": 12,
                "IP_PKTINFO": 8,
                "IP_RECVERR": 11,
                "IP_MULTICAST_TTL": 33,
                "IP_MULTICAST_LOOP": 34,
                "IP_FREEBIND": 15,
                "IP_RECVTOS": 13,
            },
            _INT_PTR,
            f"man ip(7), Socket options; {_LINUX}net/ipv4/ip_sockglue.c do_ip_setsockopt",
            reads=_VALUE,
            site="IPPROTO_IP",
            level="IPPROTO_IP",
        ),
    ),
    unknown=(
        *(
            Unknown(
                name,
                "optlen chooses between several payload structures; needs CONFIG_IP_MULTICAST",
                f"man ip(7), {name}; {_LINUX}net/ipv4/ip_sockglue.c do_ip_setsockopt",
            )
            for name in ("IP_ADD_MEMBERSHIP", "IP_DROP_MEMBERSHIP", "IP_MULTICAST_IF")
        ),
        Unknown(
            "SO_ATTACH_FILTER",
            "the payload points to a nested program that this model does not describe",
            f"man socket(7), SO_ATTACH_FILTER; {_LINUX}net/core/sock.c sk_setsockopt",
        ),
    ),
    atoms=(
        "pointee@SOL_SOCKET",
        "pointee@IPPROTO_TCP",
        "pointee@IPPROTO_IP",
        *(f"linger.{field}" for field in _LINGER_FIELDS),
        *(f"timeval.{field}" for field in _TIMEVAL_FIELDS),
        "tcp_congestion.name",
    ),
    sources=("man setsockopt(2)", "man socket(7)", "man tcp(7)", "man ip(7)"),
    records=(
        Record("linger", _LINGER_FIELDS, "man socket(7), SO_LINGER: struct linger"),
        Record("timeval", _TIMEVAL_FIELDS, "man timeval(3type)"),
        Record(
            "tcp_congestion",
            ("name",),
            f"man tcp(7), TCP_CONGESTION; {_LINUX}net/ipv4/tcp.c name[TCP_CA_NAME_MAX]",
        ),
    ),
    sites=(
        Site(
            "SOL_SOCKET",
            f"{_LINUX}net/core/sock.c sk_setsockopt: one copy_from_sockptr(&val) before the option switch",
        ),
        Site(
            "IPPROTO_TCP",
            f"{_LINUX}net/ipv4/tcp.c do_tcp_setsockopt: one copy_from_sockptr(&val) after the string options",
        ),
        Site(
            "IPPROTO_IP",
            f"{_LINUX}net/ipv4/ip_sockglue.c do_ip_setsockopt: one copy_from_sockptr(&val) for the listed int options",
        ),
    ),
    passing=(
        "SysV AMD64 psABI 3.2.3: fd in EDI, level in ESI, optname in EDX, optval "
        "in RCX, optlen in R8D. The pair (level, optname) selects the type behind "
        "optval (man setsockopt(2))."
    ),
    admissible=(
        "Any set of atoms: the int decoder of one level uses the next element, "
        "or a field of struct linger, struct timeval or the congestion name "
        "moves to a new slot after the old payload. Decoders follow "
        f"{_LINUX}net/core/sock.c, net/ipv4/tcp.c and net/ipv4/ip_sockglue.c."
    ),
    observable=(
        "The header shows a const void * and a length, and the binary one "
        "export. C17 6.2.5p19 makes void an incomplete type without a layout, so "
        "no atom is visible at L2."
    ),
)

# --- prctl -----------------------------------------------------------------

_ULONG = Argument("scalar", "unsigned long", size=8, register="rsi")
_COMM = Argument("record", "char *", "comm", 16, "rsi")
_INT_OUT = Argument("pointee", "int *", size=4, register="rsi")

_PRCTL = Protocol(
    name="prctl",
    symbol="proto_prctl",
    prototype="int proto_prctl(int option, ...)",
    headers=("sys/prctl.h",),
    selectors=(
        *_all(
            {"PR_GET_DUMPABLE": 3, "PR_GET_KEEPCAPS": 7, "PR_GET_TIMERSLACK": 30},
            _NONE,
            f"{_PRCTL2}: the result is the function value; {_LINUX}kernel/sys.c prctl",
        ),
        *_all(
            {
                "PR_SET_PDEATHSIG": 1,
                "PR_SET_DUMPABLE": 4,
                "PR_SET_KEEPCAPS": 8,
                "PR_SET_TIMERSLACK": 29,
                "PR_SET_CHILD_SUBREAPER": 36,
                "PR_SET_NO_NEW_PRIVS": 38,
            },
            _ULONG,
            f"{_PRCTL2}: the value in arg2; {_LINUX}kernel/sys.c prctl",
        ),
        # The zero arguments are part of the contract, so they are fetched.
        *_all(
            {"PR_GET_NO_NEW_PRIVS": 39},
            _ULONG,
            f"{_PRCTL2}, ERRORS: EINVAL when arg2, arg3, arg4 or arg5 is nonzero; {_LINUX}kernel/sys.c prctl",
        ),
        *_all(
            {"PR_SET_NAME": 15},
            _COMM,
            f"{_PRCTL2}, PR_SET_NAME: up to 16 bytes; {_LINUX}kernel/sys.c prctl",
            reads=("name",),
        ),
        *_all(
            {"PR_GET_NAME": 16},
            _COMM,
            f"{_PRCTL2}, PR_GET_NAME: up to 16 bytes; {_LINUX}kernel/sys.c prctl",
            writes=("name",),
        ),
        *_all(
            {"PR_GET_PDEATHSIG": 2},
            _INT_OUT,
            f"{_PRCTL2}, PR_GET_PDEATHSIG; {_LINUX}kernel/sys.c prctl (its own put_user)",
            writes=_VALUE,
        ),
        *_all(
            {"PR_GET_CHILD_SUBREAPER": 37},
            _INT_OUT,
            f"{_PRCTL2}, PR_GET_CHILD_SUBREAPER; {_LINUX}kernel/sys.c prctl (its own put_user)",
            writes=_VALUE,
        ),
        *_all(
            {"PR_GET_TSC": 25},
            _INT_OUT,
            f"{_PRCTL2}, PR_GET_TSC; {_LINUX}arch/x86/kernel/process.c get_tsc_mode (its own put_user)",
            writes=_VALUE,
        ),
    ),
    unknown=(
        Unknown(
            "PR_SET_MM",
            "arg2 is a second selector that changes the types of the later arguments",
            f"{_PRCTL2}, PR_SET_MM",
        ),
        Unknown(
            "PR_SET_SECCOMP",
            "the meaning of arg3 depends on the mode in arg2",
            f"{_PRCTL2}, PR_SET_SECCOMP",
        ),
    ),
    atoms=(
        "fetch",
        "comm.name",
        "pointee@PR_GET_PDEATHSIG",
        "pointee@PR_GET_CHILD_SUBREAPER",
        "pointee@PR_GET_TSC",
    ),
    sources=(
        _PRCTL2,
        f"{_GLIBC}prctl.c",
        f"{_LINUX}kernel/sys.c SYSCALL_DEFINE5(prctl)",
    ),
    records=(
        Record(
            "comm",
            ("name",),
            f"{_LINUX}kernel/sys.c prctl: one buffer comm[sizeof(me->comm)] for both operations",
        ),
    ),
    sites=(
        Site(
            "fetch",
            f"{_GLIBC}prctl.c __prctl: arg2 to arg5 are read before the system call for every option",
        ),
    ),
    passing=(
        "SysV AMD64 psABI 3.2.3: option in EDI, optional arguments in RSI, RDX, "
        "RCX and R8 as unsigned long or pointers. The option selects their "
        f"number and types ({_PRCTL2})."
    ),
    admissible=(
        "Any set of atoms: the shared variadic read starts at the next argument, "
        "the 16-byte name moves to a new slot after the old buffer, or one of "
        "three int writers uses the next element. Decoders follow "
        f"{_GLIBC}prctl.c and {_LINUX}kernel/sys.c."
    ),
    observable=(
        "The header shows int and an ellipsis, and the binary one export. C17 "
        "6.7.6.3p9 gives no information on the types after the ellipsis, so no "
        "atom is visible at L2."
    ),
)

PROTOCOLS: dict[str, Protocol] = {p.name: p for p in (_FCNTL, _SETSOCKOPT, _PRCTL)}
