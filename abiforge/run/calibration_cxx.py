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


def _template_source(member: str, count: int | None = None) -> Source:
    extent = "" if count is None else f"[{count}]"
    return Source(
        f"template<class T> struct Box {{ T value; {member} }};\n"
        f"struct Packet {{ Box<int> payload{extent}; int tail; }};\n"
        "int read_tail(const Packet& p);\n",
        '#include "api.h"\nint read_tail(const Packet& p) { return p.tail; }\n',
        is_cxx=True,
    )


_TEMPLATE_PROBE = """\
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


def _packet_claim(broken: bool) -> EntityClaim:
    return EntityClaim(
        EntityRef("Packet"),
        required=broken,
        kinds=frozenset({"TYPE_FIELD_OFFSET_CHANGED"}) if broken else frozenset(),
        needs=_L2,
        why="A caller supplies storage for the packet containing Box<int>.",
    )


def template_pair(broken: bool) -> Pair:
    """Adding a member to a nested template shifts its sibling only for instance data."""

    def witness(old: Path, new: Path) -> str:
        observed = _observe(old, _TEMPLATE_PROBE), _observe(new, _TEMPLATE_PROBE)
        if observed != ("4 4", "8 8" if broken else "4 4"):
            raise RuntimeError(f"Unexpected nested template layout {observed}")
        return f"sizeof(Box<int>) and Packet.tail offset in bytes: {observed[0]} -> {observed[1]}"

    return Pair(
        _template_source(""),
        _template_source("T extra;" if broken else "inline static T extra;"),
        _packet_claim(broken),
        witness,
    )


def template_variant(width: int, count: int, *, static: bool = False) -> Pair:
    """Vary the character array inside each Box<int> in a packet payload."""
    if (
        type(width) is not int
        or not 1 <= width <= 11
        or type(count) is not int
        or count not in (2, 5)
        or type(static) is not bool
    ):
        raise ValueError("expected width 1..11, count 2 or 5 and a boolean static flag")
    member = ("inline static " if static else "") + f"char extra[{width}];"
    stride = 4 if static else 4 + 4 * ((width + 3) // 4)

    def witness(old: Path, new: Path) -> str:
        # Pin the concrete edit even when several widths have the same stride.
        before = (
            _TEMPLATE_PROBE + f"static_assert(sizeof(Packet) == {4 * count + 4});\n"
        )
        after = _TEMPLATE_PROBE + (
            f"static_assert(sizeof(Packet) == {stride * count + 4});\n"
            f"static_assert(sizeof(Box<int>::extra) == {width});\n"
        )
        observed = _observe(old, before), _observe(new, after)
        if observed != (f"4 {4 * count}", f"{stride} {stride * count}"):
            raise RuntimeError(f"Unexpected nested template layout {observed}")
        return f"Box<int> stride and Packet.tail offset in bytes: {observed[0]} -> {observed[1]}"

    if static:
        extra = tuple(
            EntityClaim(
                EntityRef(name),
                required=False,
                needs=_L2,
                why="Static storage leaves both the template and its specialization unchanged in size.",
            )
            for name in ("Box", "Box<int>")
        )
    else:
        extra = (
            EntityClaim(
                EntityRef("Packet"),
                required=True,
                kinds=frozenset({"TYPE_SIZE_CHANGED"}),
                needs=_L2,
                why="Caller storage includes every element of the payload array.",
            ),
        )
    return Pair(
        _template_source("", count),
        _template_source(member, count),
        _packet_claim(not static),
        witness,
        extra,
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
