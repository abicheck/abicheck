# SPDX-License-Identifier: Apache-2.0
"""Clang 21 names virtual tables in units that hold no declarations."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from abicheck.extract.dwarf_reduced_units import omits_declarations


def _die(tag: str, *children: Any, **attributes: Any) -> Any:
    return SimpleNamespace(
        tag=f"DW_TAG_{tag}",
        attributes={
            f"DW_AT_{k}": SimpleNamespace(value=v) for k, v in attributes.items()
        },
        iter_children=lambda: iter(children),
    )


def _class(*members: Any, **attributes: Any) -> Any:
    return _die("class_type", *members, name=b"R", **attributes)


_TABLE = _die("variable", linkage_name=b"_ZTV1R")
_MARK = _die("variable", name=b"_vtable$", type=1)
_MARKS = (_TABLE, _class(_MARK), _die("pointer_type"))
_CODE = _die("subprogram", name=b"f", low_pc=1)


@pytest.mark.parametrize(
    ("children", "omitted"),
    [
        ((*_MARKS, _CODE), True),
        ((_TABLE, _die("namespace", _class(_MARK), name=b"n"), _CODE), True),
        ((_die("namespace", _die("namespace", _class(_MARK))), _CODE), True),
        # The same markers beside declarations.
        ((*_MARKS, _die("subprogram", name=b"f", type=1)), False),
        ((*_MARKS, _class(_die("member", name=b"m", type=1), byte_size=8)), False),
        ((*_MARKS, _class(_MARK, byte_size=8)), False),
        ((*_MARKS, _class(_MARK, _die("member", name=b"m", type=1))), False),
        ((*_MARKS, _die("namespace", _class(byte_size=1), name=b"n")), False),
        ((*_MARKS, _die("base_type", name=b"int")), False),
    ],
)
def test_a_vtable_marker_is_no_declaration(
    children: tuple[Any, ...], omitted: bool
) -> None:
    top = _die("compile_unit", *children, producer=b"clang version 21.1.8", high_pc=16)
    assert omits_declarations(top) is omitted


@pytest.mark.parametrize("producer", [b"GNU C17 13.3.0", b"clang version 18.1.3"])
@pytest.mark.parametrize("line", [{}, {"decl_line": 1}])
def test_a_void_pointer_without_a_marker_is_a_type(
    producer: bytes, line: dict[str, int]
) -> None:
    function = _die("subprogram", name=b"f", low_pc=1, **line)
    children = (function, _die("pointer_type", byte_size=8))
    top = _die("compile_unit", *children, producer=producer, high_pc=16)
    assert not omits_declarations(top)
