# SPDX-License-Identifier: Apache-2.0
"""Stripped providers and one frozen client per real Linux C protocol.

A provider is a shared library whose shim decodes each selector's argument by
its documented type and then forwards to the real libc entry point. A change
is a set of atoms. Each atom edits one private definition in the provider:

* ``record.field``: the old slot becomes reserved and the field is added again
  in a slot after the old record;
* ``pointee@site``: that decoder uses element 1 instead of element 0;
* ``fetch``: the shared variadic read takes the second argument.

The client is linked once, against the old library. Its payload objects cover
both layouts, and the second slots and the surplus variadic argument hold
different values, so using them is defined and visible. The client observes
the effect through direct libc calls. It never sees the change description.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.run.c_protocol_sources import (
    BODIES,
    CLIENT_COMMON,
    CLIENT_MAIN,
    CLIENTS,
    FACTS_MAIN,
    PARAMETERS,
    PREAMBLE,
    RECORDS,
)
from abiforge.run.linux_calibration import _build

SYMBOLS = {name: f"proto_{name}" for name in ("fcntl", "setsockopt", "prctl")}
# Variants that change the public header or exports, or no protocol fact.
EDITS = ("control", "visible", "api_break", "addition")

# Byte distance from the old payload to its second slot, for a lone handler.
_SECOND_SLOT = {
    "SO_LINGER": 8,
    "SO_RCVTIMEO": 16,
    "SO_SNDTIMEO": 16,
    "TCP_CONGESTION": 16,
}

# x86-64 glibc layout of each public payload type: size, then field offsets.
LAYOUTS: dict[str, tuple[int, dict[str, int]]] = {
    "struct flock": (
        32,
        {"l_type": 0, "l_whence": 2, "l_start": 8, "l_len": 16, "l_pid": 24},
    ),
    "struct f_owner_ex": (8, {"type": 0, "pid": 4}),
    "struct linger": (8, {"l_onoff": 0, "l_linger": 4}),
    "struct timeval": (16, {"tv_sec": 0, "tv_usec": 8}),
    "int": (4, {}),
    "unsigned long": (8, {}),
    "uint64_t": (8, {}),
    "void *": (8, {}),
}

# The documented result of each call, stated here without running it. The
# order is the client's argument.
EXPECTED: dict[str, dict[str, str]] = {
    "fcntl": {
        "F_GETFD": "ok flags=1",
        "F_GETFL": "ok flags=0x402",
        "F_GETOWN": "ok owner=self",
        "F_GETSIG": "ok signal=10",
        "F_GETLEASE": "ok lease=1",
        "F_GETPIPE_SZ": "ok size=4096",
        "F_GET_SEALS": "ok seals=4",
        "F_DUPFD": "ok fd=40 cloexec=0",
        "F_DUPFD_CLOEXEC": "ok fd=41 cloexec=1",
        "F_SETFD": "ok flags=1",
        "F_SETFL": "ok flags=0x402",
        "F_SETOWN": "ok owner=self",
        "F_SETSIG": "ok signal=10",
        "F_SETLEASE": "ok lease=1",
        "F_NOTIFY": "ok created=1",
        "F_SETPIPE_SZ": "ok size=4096",
        "F_ADD_SEALS": "ok seals=4",
        "F_SETLK": "ok type=1 start=100 len=50",
        "F_SETLKW": "ok type=1 start=100 len=50",
        "F_GETLK": "ok type=1 whence=0 start=100 len=50 pid=-1",
        "F_OFD_GETLK": "ok type=1 whence=0 start=100 len=50 pid=self",
        "F_OFD_SETLK": "ok type=1 start=100 len=50",
        "F_OFD_SETLKW": "ok type=1 start=100 len=50",
        "F_SETOWN_EX": "ok type=1 owner=self",
        "F_GETOWN_EX": "ok type=1 owner=self",
        "F_GET_RW_HINT": "ok hint=2",
        "F_SET_RW_HINT": "ok hint=2",
    },
    "setsockopt": {
        "SO_REUSEADDR": "ok value=1",
        "SO_KEEPALIVE": "ok value=1",
        "SO_BROADCAST": "ok value=1",
        "SO_RCVBUF": "ok value=16384",  # socket(7): the kernel doubles it
        "SO_SNDBUF": "ok value=16384",
        "SO_PRIORITY": "ok value=3",
        "SO_OOBINLINE": "ok value=1",
        "SO_DONTROUTE": "ok value=1",
        "SO_REUSEPORT": "ok value=1",
        "SO_RCVLOWAT": "ok value=5",
        "SO_TIMESTAMP": "ok value=1",
        "SO_LINGER": "ok onoff=1 linger=5",
        "SO_RCVTIMEO": "ok sec=3 usec=500000",
        "SO_SNDTIMEO": "ok sec=3 usec=500000",
        "TCP_NODELAY": "ok value=1",
        "TCP_KEEPIDLE": "ok value=33",
        "TCP_KEEPINTVL": "ok value=34",
        "TCP_KEEPCNT": "ok value=5",
        "TCP_SYNCNT": "ok value=3",
        "TCP_USER_TIMEOUT": "ok value=1234",
        "TCP_LINGER2": "ok value=7",
        "TCP_DEFER_ACCEPT": "ok value=1",
        "TCP_CONGESTION": "ok name=reno",
        "IP_TTL": "ok value=33",
        "IP_TOS": "ok value=16",
        "IP_MTU_DISCOVER": "ok value=0",
        "IP_RECVTTL": "ok value=1",
        "IP_PKTINFO": "ok value=1",
        "IP_RECVERR": "ok value=1",
        "IP_MULTICAST_TTL": "ok value=4",
        "IP_MULTICAST_LOOP": "ok value=0",
        "IP_FREEBIND": "ok value=1",
        "IP_RECVTOS": "ok value=1",
    },
    "prctl": {
        "PR_GET_DUMPABLE": "ok value=0",
        "PR_GET_KEEPCAPS": "ok value=1",
        "PR_GET_TIMERSLACK": "ok value=12345",
        "PR_SET_PDEATHSIG": "ok value=10",
        "PR_SET_DUMPABLE": "ok value=0",
        "PR_SET_KEEPCAPS": "ok value=1",
        "PR_SET_TIMERSLACK": "ok value=12345",
        "PR_SET_CHILD_SUBREAPER": "ok value=1",
        "PR_SET_NO_NEW_PRIVS": "ok value=1",
        "PR_GET_NO_NEW_PRIVS": "ok value=1",
        "PR_SET_NAME": "ok name=documented",
        "PR_GET_NAME": "ok name=documented",
        "PR_GET_PDEATHSIG": "ok value=10",
        "PR_GET_CHILD_SUBREAPER": "ok value=1",
        "PR_GET_TSC": "ok value=1",
    },
}


def atoms(protocol: str) -> frozenset[str]:
    """Return every edit this provider can express, from its own source."""
    body, records, _, fetch = BODIES[protocol]
    names = {
        f"{r}.{field.split('[')[0]}" for r in records for _, field in RECORDS[r][1]
    }
    names |= {f"pointee@{site}" for site in re.findall(r"@pointee@(\w+)@", body)}
    return frozenset(names | ({"fetch"} if fetch else set()))


def _record(name: str, change: frozenset[str]) -> str:
    public, fields = RECORDS[name]
    old, tail, checks = [], [], []
    for index, (kind, field) in enumerate(fields):
        moved = f"{name}.{field.split('[')[0]}" in change
        slot = f"reserved_{field}" if moved else field
        old.append(f"    {kind} {slot};\n")
        align = "_Alignas(8) " if index == 0 else ""
        tail.append(f"    {align}{kind} {field if moved else 'tail_' + field};\n")
        if public:
            checks.append(
                f"_Static_assert(offsetof(struct wire_{name}, {slot}) == "
                f'offsetof({public}, {field}), "old slot");\n'
            )
    return f"struct wire_{name} {{\n{''.join(old + tail)}}};\n{''.join(checks)}"


def _selector(protocol: str, name: str) -> str:
    """A C condition selecting one documented selector in the shim."""
    if protocol != "setsockopt":
        return f"{'cmd' if protocol == 'fcntl' else 'option'} == {name}"
    prefixes = {"SO_": "SOL_SOCKET", "TCP": "IPPROTO_TCP", "IP_": "IPPROTO_IP"}
    return f"level == {prefixes[name[:3]]} && optname == {name}"


def provider(
    protocol: str,
    change: Iterable[str] = (),
    *,
    solo: str | None = None,
    edit: str = "",
) -> Source:
    """Render one provider.

    ``solo`` changes the handler of one selector alone, which no atom of the
    shared model describes. ``edit`` names one of :data:`EDITS`.
    """
    change = frozenset(change)
    if unknown := change - atoms(protocol):
        raise ValueError(f"{protocol}: no provider edit for {sorted(unknown)}")
    if edit and edit not in EDITS:
        raise ValueError(f"unknown edit: {edit}")
    body, records, none, fetch = BODIES[protocol]
    symbol = SYMBOLS[protocol] + ("_v2" if edit == "visible" else "")
    unsupported = "PROTO_REJECTED" if edit == "api_break" else "PROTO_UNSUPPORTED"
    prototype = f"int {symbol}({PARAMETERS[protocol]})"
    condition = _selector(protocol, solo) if solo else ""
    take = f"argument = va_arg(args, {fetch});" if fetch else ""
    fetches = f"    {take}\n" if "fetch" in change else ""
    if solo and solo not in none:
        fetches += f"    if ({condition})\n        " + (
            take or f"optval = (const char *)optval + {_SECOND_SLOT.get(solo, 4)};"
        )
        fetches += "\n"
    replacements = {
        "@PROTOTYPE@": prototype,
        "@VOLATILE@": "volatile " if edit == "control" else "",
        "@NONE@": "\n".join(f"    case {name}:" for name in none),
        "@SOLO_RESULT@": f" + ({condition})" if solo in none else "",
        "@FETCH@": fetches,
        "@UNSUPPORTED@": unsupported,
    }
    for atom in atoms(protocol):
        if atom.startswith("pointee@"):
            replacements[f"@{atom}@"] = "1" if atom in change else "0"
    for key, value in replacements.items():
        body = body.replace(key, value)
    # The enum constant is public source vocabulary. It has no ELF symbol.
    header = (
        "#include <sys/socket.h>\n"
        f"enum proto_error {{ {unsupported} = 95 }};\n{prototype};\n"
    )
    extra = ""
    if edit == "addition":
        header += "int proto_version(void);\n"
        extra = "int proto_version(void) { return 2; }\n"
    definitions = "".join(_record(name, change) for name in records)
    return Source(header, PREAMBLE + definitions + body + extra)


def verify_headers(folder: Path, numbers: dict[str, int]) -> dict[str, int]:
    """Compare documented macro numbers and payload layouts with real headers."""
    wanted = dict(numbers)
    statements = [f"VALUE({name});" for name in numbers]
    for kind, (size, fields) in LAYOUTS.items():
        wanted[f"sizeof({kind})"] = size
        statements.append(f"SIZE({kind});")
        for field, offset in fields.items():
            wanted[f"offsetof({kind}, {field})"] = offset
            statements.append(f"OFFSET({kind}, {field});")
    folder.mkdir()
    source = folder / "facts.c"
    includes = PREAMBLE.replace('#include "api.h"\n', "")
    body = "\n".join(statements)
    source.write_text(f"{includes}{FACTS_MAIN}int main(void) {{\n{body}\n}}\n")
    program = folder / "facts"
    subprocess.run(["gcc", "-std=c17", source, "-o", program], check=True, timeout=60)
    output = subprocess.check_output([program], text=True, timeout=30)
    found = {}
    for line in output.splitlines():
        name, value = line.rsplit(" ", 1)
        found[name] = int(value)
    if found != wanted:
        wrong = {n: (found.get(n), v) for n, v in wanted.items() if found.get(n) != v}
        raise ValueError(f"documented header facts differ: {wrong}")
    return found


def _projection(folder: Path) -> dict[str, Any]:
    """Header text and dynamic exports: what a public comparison can see."""
    table = subprocess.check_output(
        ["nm", "-D", "--defined-only", "-P", folder / "libpilot.so"],
        text=True,
        timeout=30,
    )
    return {
        "header": (folder / "api.h").read_text(encoding="utf-8"),
        "exports": sorted(" ".join(line.split()[:2]) for line in table.splitlines()),
    }


def build(folder: Path, source: Source) -> dict[str, Any]:
    """Build one stripped provider with its public projection."""
    return {**_build(folder, source), "public": _projection(folder)}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Client:
    """One executable, linked once against the old provider."""

    def __init__(self, protocol: str, old: Path, path: Path) -> None:
        self.protocol = protocol
        self.path = path
        source = path.with_suffix(".c")
        source.write_text(
            PREAMBLE + CLIENT_COMMON + CLIENTS[protocol] + CLIENT_MAIN,
            encoding="utf-8",
        )
        subprocess.run(
            # The slash in DT_NEEDED makes the loader use the working directory.
            ["gcc", "-std=c17", "-O2", "-g0", "-I", ".", str(source)]
            + ["./libpilot.so", "-o", str(path)],
            cwd=old,
            check=True,
            timeout=60,
        )
        self.sha256 = _digest(path)

    def _run(
        self, folder: Path, selectors: Sequence[str]
    ) -> subprocess.CompletedProcess[str]:
        if _digest(self.path) != self.sha256:
            raise ValueError(f"{self.protocol}: the client changed during replay")
        order = list(EXPECTED[self.protocol])
        return subprocess.run(
            [self.path, *(str(order.index(name)) for name in selectors)],
            cwd=folder,
            env={**os.environ, "LC_ALL": "C", "LD_BIND_NOW": "1"},
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=300,
        )

    def observe(self, folder: Path, selectors: Sequence[str]) -> dict[str, str]:
        """Return one observed line per selector, or raise: never skip one."""
        process = self._run(folder, selectors)
        lines = process.stdout.splitlines()
        if process.returncode or process.stderr or len(lines) != len(selectors):
            raise ValueError(
                f"{self.protocol}: {folder.name}: client exit "
                f"{process.returncode}: {process.stderr.strip()}"
            )
        return dict(zip(selectors, lines, strict=True))

    def cannot_load(self, folder: Path) -> bool:
        """Whether the loader rejects the replacement for the missing shim."""
        process = self._run(folder, list(EXPECTED[self.protocol])[:1])
        symbol = SYMBOLS[self.protocol]
        return (
            process.returncode == 127
            and f"undefined symbol: {symbol}" in process.stderr
        )


def baseline(protocol: str, observed: dict[str, str]) -> None:
    """The old provider must give every documented result."""
    documented = EXPECTED[protocol]
    wrong = {
        name: (line, documented[name])
        for name, line in observed.items()
        if line != documented[name]
    }
    if wrong:
        raise ValueError(f"{protocol}: undocumented baseline results: {wrong}")


def broken(protocol: str, observed: dict[str, str]) -> set[str]:
    """Selectors whose old call no longer gives its documented result."""
    return {n for n, line in observed.items() if line != EXPECTED[protocol][n]}
