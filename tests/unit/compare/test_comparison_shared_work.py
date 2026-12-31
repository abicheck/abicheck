# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""What one comparison derives from a snapshot is derived once, whatever its size.

Each check doubles the number of askers and expects the same number of
derivations. The results are compared with a direct restatement of the rule."""

from __future__ import annotations

import random
from typing import Any

import pytest

from abicheck.compare import macro_environment, namespace_alias_reach
from abicheck.compare.finding_identity import ctor_respelling
from abicheck.compare.reexported_names import _members_by_scope
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.comparison_memo import (
    comparison_memo_scope,
    comparison_memoized_pair,
)


def _counting(monkeypatch: pytest.MonkeyPatch, module: Any, name: str) -> list[int]:
    calls = [0]
    real = getattr(module, name)

    def counted(*args: Any, **kwargs: Any) -> Any:
        calls[0] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, counted)
    return calls


@pytest.mark.parametrize("removed", [1, 5, 50])
def test_removed_functions_share_one_reading_of_the_name_table(
    monkeypatch: pytest.MonkeyPatch, removed: int
) -> None:
    calls = _counting(monkeypatch, namespace_alias_reach, "family_rows")
    monkeypatch.setattr(
        namespace_alias_reach, "is_export_confirmed_absent", lambda _: True
    )
    new = AbiSnapshot(
        library="l", version="2", functions=[], cxx_source_names={"k": "v"}
    )
    with comparison_memo_scope():
        for i in range(removed):
            old = Function(name=f"f{i}", mangled=f"_ZN2v11{i}Ev", return_type="int")
            assert not namespace_alias_reach.reached_through_alias(
                old.mangled, old, new
            )
    assert calls[0] == 2  # inline namespaces and namespace aliases


@pytest.mark.parametrize("readers", [1, 7])
def test_macro_tables_are_built_once_per_inventory(
    monkeypatch: pytest.MonkeyPatch, readers: int
) -> None:
    built = _counting(monkeypatch, macro_environment, "MacroTable")
    old, new = {"A": "1", "B": "A + 1"}, {"A": "2", "B": "A + 1"}
    with comparison_memo_scope():
        answers = [
            (
                macro_environment.environment_names(old, new),
                macro_environment.differing_through_environment(old, new),
            )
            for _ in range(readers)
        ]
    assert built[0] == 2
    alone = macro_environment.environment_names(old, new)  # no comparison, no memo
    assert all(names == alone for names, _ in answers)


def test_a_pair_is_answered_by_both_of_its_members() -> None:
    a, b, c = object(), object(), object()
    with comparison_memo_scope():
        seen = {
            (i, j): comparison_memoized_pair("t", x, y, lambda i=i, j=j: (i, j))
            for i, x in enumerate((a, b, c))
            for j, y in enumerate((a, b, c))
        }
    assert all(key == value for key, value in seen.items())


@pytest.mark.parametrize("seed", range(20))
def test_members_by_scope_equal_a_prefix_scan(seed: int) -> None:
    rng = random.Random(seed)
    parts = ["a", "b", "ab", "a<b>", ""]
    names = {
        "::".join(rng.choices(parts, k=rng.randrange(1, 5)))
        for _ in range(rng.randrange(40))
    }
    scopes = frozenset(rng.sample(sorted(names | {"a", "a::b"}), k=2))
    found = _members_by_scope(names, scopes)
    for scope in scopes:
        prefix = f"{scope}::"
        assert sorted(found.get(scope, ())) == sorted(
            n[len(prefix) :] for n in names if n.startswith(prefix) and n != prefix
        )


@pytest.mark.parametrize(("mode", "evaluations"), [("0", 1), ("1", 3)])
def test_a_macro_constant_is_kept_except_in_reference_mode(
    monkeypatch: pytest.MonkeyPatch, mode: str, evaluations: int
) -> None:
    from abicheck.model import macro_definitions

    monkeypatch.setenv("ABICHECK_REFERENCE_MODE", mode)
    calls: list[object] = []
    real = macro_definitions.evaluate
    monkeypatch.setattr(
        macro_definitions,
        "evaluate",
        lambda *a, **k: calls.append(a) or real(*a, **k),
    )
    table = macro_definitions.MacroTable({"A": "42"})
    assert len({table.constant("A", cxx=False) for _ in range(3)}) == 1
    assert len(calls) == evaluations


def test_virtual_owners_and_pimpl_holders_are_read_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """However many records ask, one pass over the functions or the records."""
    from abicheck import diff_cpp_patterns
    from abicheck.compare.vtable_evidence import _owned_virtual_signatures
    from abicheck.model import Function, RecordType, TypeField
    from abicheck.model.comparison_memo import comparison_memo_scope

    names = [f"n::C{i}" for i in range(20)]
    functions = {
        f"_Z{n}": Function(name=f"{n}::f", mangled=f"_Z{n}", return_type="void")
        for n in names
    }
    for f in functions.values():
        f.is_virtual = True
    asked: list[str] = []

    def owner(fn: Function) -> str:
        asked.append(fn.name)
        return fn.name.rsplit("::", 1)[0]

    with comparison_memo_scope():
        for n in names:
            assert _owned_virtual_signatures(
                n,
                functions,
                owner_class_of=owner,
                namespace_suffix_spellings=lambda s: {s.rsplit("::", 1)[-1]},
            ) == {f"_Z{n}"}
    assert len(asked) == len(names)

    records = {
        f"H{i}": RecordType(
            name=f"H{i}",
            kind="class",
            fields=[TypeField(name="p", type=f"detail::I{i}*")],
        )
        for i in range(20)
    }
    accessors = [
        Function(name=f"H{i}::get", mangled=f"g{i}", return_type="int", is_inline=True)
        for i in range(20)
    ]
    calls: list[object] = []
    real = diff_cpp_patterns.public_pimpl_holders
    monkeypatch.setattr(
        diff_cpp_patterns,
        "public_pimpl_holders",
        lambda *a: calls.append(a) or real(*a),
    )
    found = diff_cpp_patterns._emit_inline_body_findings(
        [(f"detail::I{i}", "a", "b") for i in range(20)],
        records,
        records,
        accessors,
        ("detail",),
    )
    assert [c.symbol for c in found] == [f"H{i}" for i in range(20)]
    assert len(calls) == 1


class _CountedName(str):
    """A name that counts how often it is taken apart."""

    split = 0

    def rsplit(self, *args: Any, **kwargs: Any) -> list[str]:  # type: ignore[override]
        type(self).split += 1
        return super().rsplit(*args, **kwargs)


@pytest.mark.parametrize("aliases", [1, 40])
def test_handle_aliases_share_one_reading_of_the_records(aliases: int) -> None:
    from abicheck.idioms import _recognise_handle
    from abicheck.model import RecordType
    from abicheck.surface_graph import SurfaceGraph

    names = [_CountedName(f"n{i % 3}::R{i}") for i in range(30)]
    snap = AbiSnapshot(
        library="l",
        version="1",
        functions=[],
        types=[
            RecordType(name=n, kind="struct", is_opaque=i % 2 == 0)
            for i, n in enumerate(names)
        ],
        typedefs={f"H{i}": f"R{i} *" for i in range(aliases)},
    )
    graph = SurfaceGraph(snap, {}, {}, {}, {})
    _CountedName.split = 0
    with comparison_memo_scope():
        tagged = _recognise_handle(graph)
    # An opaque record or an unknown name is a token; a complete record is not.
    assert set(tagged) == {f"H{i}" for i in range(aliases) if i % 2 == 0 or i >= 30}
    assert _CountedName.split <= 2 * len(names)


def _constructors(spelling: str, count: int) -> dict[str, Function]:
    return {
        f"__abicheck_ctor__n::C{i}({spelling})": Function(
            name=f"C{i}",
            mangled=f"__abicheck_ctor__n::C{i}({spelling})",
            return_type="",
            params=[Param(name="x", type=spelling)],
        )
        for i in range(count)
    }


@pytest.mark.parametrize("askers", [1, 5])
@pytest.mark.parametrize("new_spelling", ["unsigned int", "unsigned", "long"])
def test_constructor_pairing_reads_each_side_once(
    monkeypatch: pytest.MonkeyPatch, askers: int, new_spelling: str
) -> None:
    built = _counting(monkeypatch, ctor_respelling, "SlotTypes")
    old_map = _constructors("unsigned int", 3)
    new_map = _constructors(new_spelling, 3)
    old = AbiSnapshot(library="l", version="1", functions=list(old_map.values()))
    new = AbiSnapshot(library="l", version="2", functions=list(new_map.values()))

    def ask() -> list[tuple[str, str]]:
        return ctor_respelling.respelled_constructor_pairs(old_map, new_map, old, new)

    with comparison_memo_scope():
        answers = [ask() for _ in range(askers)]
    assert built[0] == 1
    # Position i on one side is the same constructor as position i on the other.
    expected = (
        [] if new_spelling == "long" else list(zip(old_map, new_map, strict=True))
    )
    assert all(sorted(answer) == expected for answer in answers)
    assert sorted(ask()) == expected
