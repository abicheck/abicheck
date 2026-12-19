# SPDX-License-Identifier: Apache-2.0
"""Linux C17 controls for nested array addressing and callback transport."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.model.calibration import Pair, Source
from abiforge.model.finding import EntityClaim, EntityRef

_L2 = frozenset({"B", "H"})


def _check(directory: Path, assertions: str) -> None:
    # Compare the two header contracts separately. Never pass a short old
    # allocation or a callback of incompatible type to a new provider.
    subprocess.run(
        ["gcc", "-std=c17", "-fsyntax-only", "-x", "c", "-"],
        cwd=directory,
        input='#include "api.h"\n#include <stddef.h>\n' + assertions,
        text=True,
        check=True,
        timeout=30,
    )


def nested_pair(broken: bool) -> Pair:
    """Insert a field that either moves the next field or fits in padding."""

    def provider(extra: str) -> Source:
        return Source(
            f"struct Leaf {{ char tag; {extra}int value; }};\n"
            "struct Packet { int id; struct Leaf slots[2]; };\n"
            "int value(const struct Packet *p);\n",
            '#include "api.h"\n'
            "int value(const struct Packet *p) { return p->slots[1].value; }\n",
        )

    def witness(old: Path, new: Path) -> str:
        stride, offset = (12, 8) if broken else (8, 4)
        address = 4 + stride + offset
        for directory, size, field, absolute in (
            (old, 8, 4, 16),
            (new, stride, offset, address),
        ):
            _check(
                directory,
                f'_Static_assert(sizeof(struct Leaf) == {size}, "stride");\n'
                f'_Static_assert(offsetof(struct Leaf, value) == {field}, "field");\n'
                f'_Static_assert(sizeof(struct Packet) == {4 + 2 * size}, "packet");\n'
                f'_Static_assert(offsetof(struct Packet, slots[1].value) == {absolute}, "address");\n',
            )
        return f"Leaf stride 8 -> {stride}, Packet.slots[1].value byte offset 16 -> {address}"

    return Pair(
        provider(""),
        provider("int aux; " if broken else "char aux; "),
        EntityClaim(
            EntityRef("Leaf"),
            required=broken,
            kinds=frozenset({"TYPE_FIELD_OFFSET_CHANGED"}) if broken else frozenset(),
            needs=_L2,
            why="Leaf.value moves if aux exceeds the padding after tag.",
        ),
        witness,
        (
            EntityClaim(
                EntityRef("Packet"),
                required=broken,
                kinds=frozenset({"TYPE_SIZE_CHANGED"}) if broken else frozenset(),
                needs=_L2,
                why="The caller allocates a packet containing two consecutive leaves.",
            ),
        ),
    )


def callback_pair(broken: bool) -> Pair:
    """Change the callback's argument class or just spell out signedness."""

    def provider(argument: str) -> Source:
        signature = f"int invoke(int (*fn)({argument}))"
        return Source(
            signature + ";\n",
            '#include "api.h"\n' + signature + " { return fn(42); }\n",
        )

    def witness(old: Path, new: Path) -> str:
        target = "double" if broken else "int"
        for directory, argument in ((old, "int"), (new, target)):
            _check(
                directory,
                f'_Static_assert(_Generic(&invoke, int (*)(int (*)({argument})): 1, default: 0), "callback type");\n',
            )
        return f"SysV callback argument int -> {target} (INTEGER -> {'SSE' if broken else 'INTEGER'})"

    return Pair(
        provider("int"),
        provider("double" if broken else "signed int"),
        EntityClaim(
            EntityRef("invoke", symbol="invoke"),
            required=broken,
            kinds=frozenset({"FUNC_PARAMS_CHANGED"}) if broken else frozenset(),
            needs=_L2,
            why="The provider calls a client function with an INTEGER or SSE argument.",
        ),
        witness,
    )
