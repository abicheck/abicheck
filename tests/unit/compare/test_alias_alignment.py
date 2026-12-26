# SPDX-License-Identifier: Apache-2.0
"""An alias's own alignment, from the attribute's text to the finding."""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.extract.headers.castxml.typedef_attributes import _mark, _statement
from abicheck.model import AbiSnapshot, RecordType


@pytest.mark.parametrize(
    ("statement", "mark"),
    [
        ("typedef R t", None),
        ("typedef R t __attribute__((aligned(64)))", "aligned:64"),
        ("typedef R t __attribute__((__aligned__(0x40)))", "aligned:64"),
        ("typedef R t __attribute__ (( aligned ( 16UL ) ))", "aligned:16"),
        ("typedef __declspec(align(32)) R t", "aligned:32"),
        ("using t [[gnu::aligned(8)]] = R", "aligned:8"),
        (
            "typedef R t __attribute__((aligned(8))) __attribute__((aligned(32)))",
            "aligned:32",
        ),
        ("typedef R t __attribute__((aligned(16), unused))", "aligned:16"),
        # The value or the whole effect is not known.
        ("typedef R t __attribute__((aligned))", "other"),
        ("typedef R t __attribute__((aligned(sizeof(long))))", "other"),
        ("typedef R t __attribute__((aligned(1 << 6)))", "other"),
        ("typedef R t __attribute__((aligned(16), may_alias))", "other"),
        (
            "typedef R t __attribute__((aligned(16))) __attribute__((may_alias))",
            "other",
        ),
        ("typedef R t __attribute__((aligned(16), aligned))", "other"),
    ],
)
def test_the_mark_of_a_typedef_statement(statement: str, mark: str | None) -> None:
    assert _mark(statement) == mark


@pytest.mark.parametrize(
    ("line", "name", "statement"),
    [
        ("typedef R t A(1); int f(t *);", "t", None),
        ("typedef struct t t A(1);", "t", None),
        ("typedef struct t { int a; } t A(1); void g(t *, t);", "t", None),
        ("typedef R t A(1); typedef t u A(2);", "t", None),
        ("typedef R t A(1); typedef t u A(2);", "u", "typedef t u B(2)"),
        ("using t = R; typedef t *p A(2);", "t", "using t = R"),
        ("int f(t *);", "t", ""),
    ],
)
def test_the_statement_that_declares_an_alias(
    line: str, name: str, statement: str | None
) -> None:
    """A line may use the alias again after its typedef. ``A(n)`` stands for an
    attribute that aligns to *n*."""
    spelled = line.replace("A(", "__attribute__((aligned)) B(")
    found = _statement({1: spelled}, 1, name)
    if statement == "":
        assert found is None
        return
    assert found is not None
    assert ("B(1)" in found, "B(2)" in found) == (
        (True, False) if statement is None else (False, "B(2)" in statement)
    )


def _side(version: str, slots: dict[str, str] | None, align: int = 64) -> AbiSnapshot:
    return AbiSnapshot(
        library="l.so",
        version=version,
        from_headers=True,
        types=[
            RecordType(name="R", kind="struct", size_bits=128, alignment_bits=align)
        ],
        typedefs={"t": "R"},
        resolved_slot_types=slots,
    )


PLAIN = {"typedef\tt": "R"}


def _aligned(bits: int) -> dict[str, str]:
    return {"alignment\tt": str(bits)}


@pytest.mark.parametrize(
    ("old", "new", "values"),
    [
        (PLAIN, _aligned(512), ("64", "512")),
        (_aligned(512), PLAIN, ("512", "64")),
        (_aligned(512), _aligned(256), ("512", "256")),
        (PLAIN, _aligned(8), ("64", "8")),
    ],
)
def test_a_changed_alias_alignment_is_a_break(
    old: dict[str, str], new: dict[str, str], values: tuple[str, str]
) -> None:
    result = compare(_side("1", old), _side("2", new))
    [change] = [
        c for c in result.changes if c.kind is ChangeKind.TYPE_ALIGNMENT_CHANGED
    ]
    assert (change.symbol, change.old_value, change.new_value) == ("t", *values)
    assert result.verdict is Verdict.BREAKING


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (_aligned(512), _aligned(512)),
        (PLAIN, _aligned(64)),  # restates what R has
        (None, _aligned(512)),  # OLD did not say
        ({}, _aligned(512)),
    ],
)
def test_no_change_and_no_knowledge_give_no_finding(
    old: dict[str, str] | None, new: dict[str, str]
) -> None:
    assert not compare(_side("1", old), _side("2", new)).changes


def test_an_attribute_of_the_record_is_reported_once() -> None:
    """``struct {...} __attribute__((aligned(64))) t`` aligns the struct."""
    result = compare(_side("1", PLAIN), _side("2", _aligned(512), align=512))
    kinds = [c.kind for c in result.changes]
    assert kinds.count(ChangeKind.TYPE_ALIGNMENT_CHANGED) == 1
    assert result.verdict is Verdict.BREAKING
