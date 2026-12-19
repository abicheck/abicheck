# SPDX-License-Identifier: Apache-2.0
"""C++17 object layout and virtual dispatch on Linux x86-64 (Itanium ABI)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.model.calibration import Pair, Source
from abiforge.model.finding import EntityClaim, EntityRef

_L2 = frozenset({"B", "H"})


def _observe(folder: Path, probe: str) -> str:
    # Compile each caller against its own headers. Comparing their offsets and
    # slots avoids executing a call on an object with an incompatible definition.
    (folder / "probe.cpp").write_text(probe, encoding="utf-8")
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O2",
            "-g0",
            "probe.cpp",
            (folder / "libpilot.so").resolve(),
            "-o",
            "probe",
        ],
        cwd=folder,
        check=True,
        timeout=30,
    )
    return subprocess.check_output(
        ["./probe"], cwd=folder, text=True, timeout=30
    ).strip()


def template_pair(broken: bool) -> Pair:
    """Adding a member to a nested template shifts its sibling only for instance data."""

    def provider(member: str) -> Source:
        return Source(
            f"template<class T> struct Box {{ T value; {member} }};\n"
            "struct Packet { Box<int> payload; int tail; };\n"
            "int read_tail(const Packet& p);\n",
            '#include "api.h"\nint read_tail(const Packet& p) { return p.tail; }\n',
            is_cxx=True,
        )

    def witness(old: Path, new: Path) -> str:
        probe = """\
#include "api.h"
#include <cstdio>
#include <cstddef>
int main() {
    Packet p{};
    p.tail = 42;
    if (read_tail(p) != 42) return 1;
    std::printf("%zu %zu", sizeof(Box<int>), offsetof(Packet, tail));
}
"""
        observed = _observe(old, probe), _observe(new, probe)
        if observed != ("4 4", "8 8" if broken else "4 4"):
            raise RuntimeError(f"Unexpected nested template layout {observed}")
        return f"sizeof(Box<int>) and Packet.tail offset in bytes: {observed[0]} -> {observed[1]}"

    return Pair(
        provider(""),
        provider("T extra;" if broken else "inline static T extra;"),
        EntityClaim(
            EntityRef("Packet"),
            required=broken,
            kinds=frozenset({"TYPE_FIELD_OFFSET_CHANGED"}) if broken else frozenset(),
            needs=_L2,
            why="A caller supplies storage for the packet containing Box<int>.",
        ),
        witness,
    )


def virtual_pair(broken: bool) -> Pair:
    """Swap virtual or non-virtual declarations of the same interface."""

    def provider(old: bool) -> Source:
        virtuals = ("first", "second") if old or not broken else ("second", "first")
        ordinary = ("x", "y") if old or broken else ("y", "x")
        return Source(
            "struct Channel {\n"
            + "".join(f"    virtual int {name}() = 0;\n" for name in virtuals)
            + "".join(f"    int {name}();\n" for name in ordinary)
            + "};\nChannel& channel();\n",
            """\
#include "api.h"
int Channel::x() { return 1; }
int Channel::y() { return 2; }
namespace {
struct Local final : Channel {
    int first() override { return 10; }
    int second() override { return 20; }
};
}
Channel& channel() { static Local c; return c; }
""",
            is_cxx=True,
        )

    def witness(old: Path, new: Path) -> str:
        # Itanium C++ ABI §2.3.2 on AMD64 encodes a virtual member pointer as
        # (1 + the byte offset in the vtable, this-adjustment).
        probe = """\
#include "api.h"
#include <cstddef>
#include <cstdio>
#include <cstring>
std::ptrdiff_t offset(int (Channel::*method)()) {
    std::ptrdiff_t words[2];
    static_assert(sizeof(words) == sizeof(method));
    std::memcpy(words, &method, sizeof(words));
    return words[1] == 0 ? words[0] - 1 : -1;
}
int main() {
    Channel& c = channel();
    if (c.first() != 10 || c.second() != 20) return 1;
    std::printf("%td %td", offset(&Channel::first), offset(&Channel::second));
}
"""
        observed = _observe(old, probe), _observe(new, probe)
        if observed != ("0 8", "8 0" if broken else "0 8"):
            raise RuntimeError(f"Unexpected virtual slots {observed}")
        return f"Channel first and second vtable byte offsets: {observed[0]} -> {observed[1]}"

    def claim(entity: EntityRef) -> EntityClaim:
        return EntityClaim(
            entity,
            required=broken,
            kinds=frozenset({"TYPE_VTABLE_CHANGED"}) if broken else frozenset(),
            needs=_L2,
            why="Virtual calls depend on the declared Channel slot order.",
        )

    return Pair(
        provider(True),
        provider(False),
        claim(EntityRef("Channel")),
        witness,
        (
            claim(EntityRef("Channel::first", "_ZN7Channel5firstEv")),
            claim(EntityRef("Channel::second", "_ZN7Channel6secondEv")),
        ),
    )
