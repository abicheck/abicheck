# SPDX-License-Identifier: Apache-2.0
"""Retypes only a rebuild can notice are source breaks, and nothing else is.

Bug class ``classification.source_only_change_scored_as_binary_break``: a
callback typedef whose parameter became ``const char *``, one that became
``noexcept``, and a handle typedef over another never-defined tag were scored
as binary breaks.

The oracle is the calling convention, stated per case: whether an old caller
and the new library still put every argument and result in the same place and
read it the same way.
"""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import Verdict
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    RecordType,
    TypeField,
    Visibility,
)

_CALLABLES = (
    # old, new, whether every call is made as before
    ("int (*)(char *)", "int (*)(const char *)", True),
    ("int (*)(const char *)", "int (*)(char *)", True),
    ("void (*)(int *, int)", "void (*)(volatile int *, int)", True),
    ("char *(*)(int)", "const char *(*)(int)", True),
    ("int (*)(int)", "int (*)(int) noexcept", True),
    ("int (*)(int) noexcept", "int (*)(int)", True),
    ("int (Widget::*)(int)", "int (Widget::*)(int) noexcept", True),
    ("int (*)(char *)", "int (*)(const int *)", False),
    ("int (*)(int)", "int (*)(long)", False),
    ("int (*)(int)", "double (*)(int)", False),
    ("int (*)(int)", "int (*)(int, int)", False),
    ("int (*)(int)", "int (*)(int, ...)", False),
    ("int (*)(char *)", "int (*)(char)", False),
    ("int (*)(box<char *>)", "int (*)(box<const char *>)", False),
    ("int (*)(int)", "int (Widget::*)(int)", False),
)


def _function(name: str, mangled: str, ret: str, *params: str) -> Function:
    return Function(
        name=name,
        mangled=mangled,
        return_type=ret,
        params=[
            Param(name=f"p{i}", type=t, callback_noexcept_observed=True)
            for i, t in enumerate(params)
        ],
        return_pointer_depth=int("*" in ret),
        visibility=Visibility.PUBLIC,
        is_extern_c=mangled == name,
    )


def _snap(version: str, **parts) -> AbiSnapshot:
    return AbiSnapshot(library="l", version=version, from_headers=True, **parts)


def _callable_sides(where: str, spelling: str, version: str) -> AbiSnapshot:
    if where == "typedef":
        return _snap(
            version,
            typedefs={"cb_t": spelling},
            functions=[_function("each", "each", "int", "cb_t")],
        )
    if where == "parameter":
        return _snap(version, functions=[_function("each", "each", "int", spelling)])
    if where == "result":
        return _snap(version, functions=[_function("hook", "hook", spelling, "int")])
    return _snap(
        version,
        types=[
            RecordType(
                name="Ops",
                kind="struct",
                size_bits=64,
                fields=[TypeField(name="run", type=spelling, offset_bits=0)],
            )
        ],
    )


@pytest.mark.parametrize("where", ("typedef", "parameter", "result", "member"))
@pytest.mark.parametrize(("old", "new", "same_call"), _CALLABLES)
def test_callable_retype(where: str, old: str, new: str, same_call: bool) -> None:
    result = compare(_callable_sides(where, old, "1"), _callable_sides(where, new, "2"))
    expected = Verdict.API_BREAK if same_call else Verdict.BREAKING
    assert result.verdict is expected, [
        (c.kind.value, c.old_value, c.new_value) for c in result.changes
    ]


def test_a_renamed_symbol_stays_a_binary_break() -> None:
    # Outside extern "C" the parameter's type is in the symbol's name.
    old = _snap(
        "1", functions=[_function("each", "_Z4eachPFiiE", "int", "int (*)(int)")]
    )
    new = _snap(
        "2",
        functions=[_function("each", "_Z4eachPDoFiiE", "int", "int (*)(int) noexcept")],
    )
    assert compare(old, new).verdict is Verdict.BREAKING


# -- handles -----------------------------------------------------------------


def _handle(
    version: str,
    target: str,
    complete: tuple[str, ...] = (),
    users: tuple[str, ...] = (),
) -> AbiSnapshot:
    tags = ("file", "pipe")
    return _snap(
        version,
        typedefs={"stream": target},
        types=[
            RecordType(
                name=tag,
                kind="struct",
                is_opaque=tag not in complete,
                size_bits=32 if tag in complete else None,
                fields=[TypeField(name="fd", type="int", offset_bits=0)]
                if tag in complete
                else [],
            )
            for tag in tags
        ],
        functions=[
            _function("s_open", "s_open", "stream", "int"),
            _function("s_fd", "s_fd", "int", "stream"),
            *(_function(f"use{i}", f"use{i}", "int", t) for i, t in enumerate(users)),
        ],
    )


@pytest.mark.parametrize(
    ("old", "new"),
    (
        ("struct file *", "struct pipe *"),
        ("struct file", "struct pipe"),
        ("file *", "void *"),
    ),
)
def test_retargeted_handle_is_a_source_break(old: str, new: str) -> None:
    result = compare(_handle("1", old), _handle("2", new))
    assert result.verdict is Verdict.API_BREAK, [
        (c.kind.value, c.effective_verdict) for c in result.changes
    ]


@pytest.mark.parametrize(
    ("old", "new"),
    (
        # Clients could look into the old target, or can into the new one.
        (
            _handle("1", "struct file *", complete=("file",)),
            _handle("2", "struct pipe *", complete=("file",)),
        ),
        (
            _handle("1", "struct file *", complete=("pipe",)),
            _handle("2", "struct pipe *", complete=("pipe",)),
        ),
        # The library still takes the old type: a client hands it the new one.
        (
            _handle("1", "struct file *", users=("struct file *",)),
            _handle("2", "struct pipe *", users=("struct file *",)),
        ),
        # Another level of indirection is another value.
        (_handle("1", "struct file *"), _handle("2", "struct pipe **")),
        (_handle("1", "struct file *"), _handle("2", "int")),
    ),
    ids=("old-complete", "new-complete", "still-used", "indirection", "scalar"),
)
def test_other_retargets_stay_binary_breaks(old: AbiSnapshot, new: AbiSnapshot) -> None:
    assert compare(old, new).verdict is Verdict.BREAKING
