# SPDX-License-Identifier: Apache-2.0
"""What the GCC reader's rows say about an aggregate's designators and ``va_list``.

``tests/test_native_gcc_parity_regressions.py`` compares the same facts with the
compiler; these rows need no plugin.
"""

from __future__ import annotations

import copy
from itertools import permutations
from pathlib import Path
from typing import Any

import pytest

from abicheck.extract.headers.gcc.contracts import designator_order
from abicheck.extract.headers.gcc.projection import project
from tests._native_gcc_fixtures import fixture_header, fixture_rows


def _field(name: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "bitfield": False, **extra}


def _aggregate(*fields: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"kind": "record_type", "aggregate": True, "fields": [*fields], **extra}


@pytest.mark.parametrize("names", list(permutations("abc")) + [("a", "b")])
def test_designators_follow_the_declared_order(names: tuple[str, ...]) -> None:
    assert designator_order(_aggregate(*map(_field, names))) == names


@pytest.mark.parametrize(
    "row",
    [
        _aggregate(_field("a"), _field("b")) | {"kind": "union_type"},
        _aggregate(_field("a"), _field("b")) | {"aggregate": False},
        _aggregate(_field("a"), _field("b"), bases=[{"name": "B"}]),
        _aggregate(_field("a"), _field("")),
        _aggregate(_field("a"), _field("b", bitfield=True)),
        _aggregate(_field("a")),
        _aggregate(_field("a"), _field("_vptr", artificial=True)),
        _aggregate(),
    ],
    ids="union class base unnamed bitfield one one-and-vptr empty".split(),
)
def test_no_order_where_reordering_shows_nothing(row: dict[str, Any]) -> None:
    assert designator_order(row) is None


@pytest.mark.parametrize(
    ("printed", "flag", "kept"),
    [
        # i386 and MinGW: a pointer typedef, printed as what it points to.
        ("char *", True, "va_list"),
        ("va_list", True, "va_list"),
        ("struct __va_list_tag *", True, "__va_list_tag *"),
        ("char *", False, "char *"),
    ],
)
def test_a_va_list_parameter_keeps_a_name_of_its_own(
    tmp_path: Path, printed: str, flag: bool, kept: str
) -> None:
    header = fixture_header(tmp_path, "c")
    rows = fixture_rows("c", header)
    end = rows.pop()
    function = copy.deepcopy(next(r for r in rows if r["kind"] == "function_decl"))
    function["name"] = function["qualified"] = function["mangled"] = "log_all"
    function["uid"] += 1
    function["parameters"][1].update(type=printed, va_list=flag)
    fields = project([*rows, function, end], header, language="c")
    found = next(f for f in fields.functions if f.name == "log_all")
    assert found.params[1].type == kept
