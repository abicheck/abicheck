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

    return _nested("int aux; " if broken else "char aux; ", 2, 4 if broken else 0)


def nested_variant(width: int, count: int) -> Pair:
    """Insert a byte array after tag in every element of the caller's array."""
    if (
        type(width) is not int
        or not 1 <= width <= 11
        or type(count) is not int
        or count not in (2, 5)
    ):
        raise ValueError("expected width 1..11 and count 2 or 5")
    # tag occupies byte zero. aux[1..3] fits in padding. The int and the
    # stride advance by four at widths 4, 8, ... on this ABI.
    return _nested(f"char aux[{width}]; ", count, 4 * (width // 4), width=width)


def _nested(extra: str, count: int, growth: int, *, width: int | None = None) -> Pair:
    last = count - 1
    broken = growth != 0

    def provider(insert: str) -> Source:
        return Source(
            f"struct Leaf {{ char tag; {insert}int value; }};\n"
            f"struct Packet {{ int id; struct Leaf slots[{count}]; }};\n"
            "int value(const struct Packet *p);\n",
            '#include "api.h"\n'
            f"int value(const struct Packet *p) {{ return p->slots[{last}].value; }}\n",
        )

    def witness(old: Path, new: Path) -> str:
        # The last field moves by growth for each preceding element and
        # by growth again within its own element.
        for directory, delta in ((old, 0), (new, growth)):
            size = 8 + delta
            width_check = (
                f'_Static_assert(sizeof(((struct Leaf *)0)->aux) == {width}, "width");\n'
                if directory == new and width is not None
                else ""
            )
            _check(
                directory,
                f'_Static_assert(sizeof(struct Leaf) == {size}, "stride");\n'
                f'_Static_assert(offsetof(struct Leaf, value) == {4 + delta}, "field");\n'
                f'_Static_assert(sizeof(struct Packet) == {4 + count * size}, "packet");\n'
                f'_Static_assert(offsetof(struct Packet, slots[{last}].value) == {count * size}, "address");\n'
                + width_check,
            )
        return (
            f"Leaf stride 8 -> {8 + growth}, Packet.slots[{last}].value byte offset "
            f"{8 * count} -> {(8 + growth) * count}"
        )

    return Pair(
        provider(""),
        provider(extra),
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
                why=f"The caller allocates a packet containing {count} consecutive leaves.",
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
