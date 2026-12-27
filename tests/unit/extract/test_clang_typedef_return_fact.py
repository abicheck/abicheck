# SPDX-License-Identifier: Apache-2.0
"""A Clang return type spelled through a typedef takes the nearest typedef's fact.

Clang gives a function's own type no desugared spelling, so the return slot's
ABI fact is looked up by name among the translation unit's typedefs. The
lookup follows C++ name lookup: innermost enclosing scope first, and the
nearest *declared* typedef decides, even when its target (a record) has no
fact. An outer same-named typedef of a builtin must never be borrowed: that
would make a real return retype read as ABI-equivalent.

The oracle is the scope list itself (which declaration is nearest), not the
implementation's helper; ``_LP64`` is the hand-written target layout.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from abicheck.extract.builtin_abi import BuiltinAbi
from abicheck.extract.headers.clang.return_type import return_type, typedef_return_fact
from abicheck.extract.headers.clang.typedefs import (
    declared_typedef_facts,
    typedef_abi_facts,
)
from abicheck.model import Fact
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding

_LP64 = {"int": (4, 4), "long": (8, 8), "unsigned int": (4, 4)}
_ABI = BuiltinAbi(plain_char_unsigned=False, layout=_LP64)
_INT = Fact.present(AbiFundamental(FundamentalEncoding.SIGNED, 4, 4))
_LONG = Fact.present(AbiFundamental(FundamentalEncoding.SIGNED, 8, 8))


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [
        ("typeof_unqual(const volatile int)", "int"),
        ("__typeof__(volatile unsigned long int)", "volatile unsigned long"),
        ("typeof_unqual(1 + 2L)", "typeof_unqual(1 + 2L)"),
        ("typeof_unqual(const int *)", "typeof_unqual(const int *)"),
        ("typeof_unqual(value)", "typeof_unqual(value)"),
    ],
)
def test_c_typeof_return_spelling(spelling: str, expected: str) -> None:
    assert return_type(f"{spelling} (void)") == expected


@dataclass
class _Entry:
    qualified: str
    target: str
    file: str = "/src/api.h"

    @property
    def node(self) -> dict[str, Any]:
        name = self.qualified.rsplit("::", 1)[-1]
        return {"name": name, "type": {"qualType": self.target}}


@dataclass
class _Parser:
    entries: list[_Entry]
    builtin_abi: BuiltinAbi | None = _ABI
    records: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def _typedefs(self) -> list[_Entry]:
        return self.entries

    def _qualified(self, entry: _Entry) -> str:
        return entry.qualified

    def _base_lookup_index(self) -> dict[str, dict[str, Any]]:
        return self.records


_TYPEDEFS = _Parser(
    [
        _Entry("handle_t", "int"),
        _Entry("lib::handle_t", "lib::H"),  # a record: no ABI fact
        _Entry("lib::count_t", "long"),
        _Entry("lib::inner::count_t", "unsigned int"),
        _Entry("size_like", "int", file="<built-in>"),  # never a user typedef
    ]
)


def test_declared_typedefs_keep_the_ones_without_a_fact() -> None:
    declared = declared_typedef_facts(_TYPEDEFS)  # type: ignore[arg-type]
    assert declared == {
        "handle_t": _INT,
        "lib::handle_t": None,
        "lib::count_t": _LONG,
        "lib::inner::count_t": Fact.present(
            AbiFundamental(FundamentalEncoding.UNSIGNED, 4, 4)
        ),
    }
    # typedef_abi_facts, the persisted map, keeps only the ones with a fact.
    assert set(typedef_abi_facts(_TYPEDEFS)) == {  # type: ignore[arg-type]
        "handle_t",
        "lib::count_t",
        "lib::inner::count_t",
    }


@pytest.mark.parametrize("derived_first", [False, True])
@pytest.mark.parametrize("depth", [1, 2, 3000])
def test_a_class_answers_for_the_typedefs_of_its_bases(
    depth: int, derived_first: bool
) -> None:
    """``Num`` is ``int`` outside and ``long`` in the last base. A hidden name
    and a class that is not a base change nothing."""
    chain = [f"C{at}" for at in range(depth + 1)]
    records = {
        name: {"bases": [{"type": {"qualType": base}}]}
        for name, base in zip(chain, chain[1:])
    }
    records |= {chain[-1]: {}, "Other": {}, "Own": records[chain[0]]}
    if not derived_first:
        records = dict(reversed(records.items()))
    entries = [_Entry("Num", "int"), _Entry(f"{chain[-1]}::Num", "long")]
    entries.append(_Entry("Own::Num", "unsigned int"))
    declared = declared_typedef_facts(_Parser(entries, records=records))  # type: ignore[arg-type]
    unsigned = Fact.present(AbiFundamental(FundamentalEncoding.UNSIGNED, 4, 4))
    for scope, expected in {chain[0]: _LONG, "Other": _INT, "Own": unsigned}.items():
        assert typedef_return_fact(None, "Num", (scope,), declared) == expected, scope


@pytest.mark.parametrize(
    ("spelling", "scope", "expected"),
    [
        # The nearest declaration is a record typedef: no fact, never the
        # global int.
        ("handle_t", ("lib",), None),
        ("const handle_t", ("lib",), None),
        # Outside lib only the global typedef is visible.
        ("handle_t", (), _INT),
        ("handle_t", ("other",), _INT),
        ("::handle_t", ("lib",), _INT),
        # Innermost first: lib::inner::count_t shadows lib::count_t.
        (
            "count_t",
            ("lib", "inner"),
            declared_typedef_facts(_TYPEDEFS)["lib::inner::count_t"],
        ),  # type: ignore[arg-type]
        ("count_t", ("lib",), _LONG),
        ("count_t", (), None),
        ("unknown_t", ("lib",), None),
    ],
)
def test_the_nearest_declared_typedef_decides(
    spelling: str, scope: tuple[str, ...], expected: Fact[AbiFundamental] | None
) -> None:
    declared = declared_typedef_facts(_TYPEDEFS)  # type: ignore[arg-type]
    assert typedef_return_fact(None, spelling, scope, declared) == expected


def test_a_template_parameter_hides_every_typedef_of_its_name() -> None:
    # typedef int handle_t; template <class handle_t> handle_t make();
    declared = declared_typedef_facts(_TYPEDEFS)  # type: ignore[arg-type]
    assert typedef_return_fact(None, "handle_t", (), declared, ("handle_t",)) is None
    assert typedef_return_fact(None, "handle_t", (), declared, ("U",)) == _INT


def test_a_builtin_spelling_is_never_overridden() -> None:
    declared = declared_typedef_facts(_TYPEDEFS)  # type: ignore[arg-type]
    assert typedef_return_fact(_LONG, "handle_t", (), declared) == _LONG
    assert typedef_return_fact(None, "handle_t", (), None) is None
    assert typedef_return_fact(None, "handle_t", (), {}) is None


@pytest.mark.parametrize("before", range(len(_TYPEDEFS._typedefs) + 1))
def test_a_later_typedef_does_not_take_the_name_over(before: int) -> None:
    """[basic.lookup.unqual]: only a declaration before the use is found."""
    declared = declared_typedef_facts(_TYPEDEFS)  # type: ignore[arg-type]
    seen = {_TYPEDEFS._qualified(e) for e in _TYPEDEFS._typedefs[:before]}
    scopes = (("lib", "inner"), ("lib",), ())
    for name in ("handle_t", "count_t"):
        for start, scope in enumerate(scopes):
            visible = (
                declared[key]
                for outer in scopes[start:]
                if (key := "::".join((*outer, name))) in seen
            )
            found = typedef_return_fact(None, name, scope, declared, (), before)
            assert found == next(visible, None), (name, scope)
