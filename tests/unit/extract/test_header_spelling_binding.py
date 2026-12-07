"""ADR-097 step 3: the extern-"C" spelling rule ("B") as a pure function of
the recorded lookup and the export table, and the clang inline fold keeping
``is_inline`` and its Fact in step (the bridge re-derives the legacy field
from the Fact on every ``replace``)."""

from __future__ import annotations

import dataclasses
import itertools

import pytest

from abicheck.extract.header_binding import bind_spelling, exported_cxx_files
from abicheck.extract.headers.clang.inline_semantics import (
    fold_inline_across_redeclarations,
)
from abicheck.model import AccessLevel, Function, ScopeOrigin
from abicheck.model.header_surface_inputs import (
    CxxFileEvidence,
    ExportTable,
    SpellingLookup,
)

_GUESS, _BARE = "_Z3fooi", "foo"
_SPELLINGS = (_GUESS, _BARE, "other")


def _tables() -> list[ExportTable]:
    subsets = [
        frozenset(c)
        for n in range(len(_SPELLINGS) + 1)
        for c in itertools.combinations(_SPELLINGS, n)
    ]
    return [ExportTable(dynamic=d, static=s) for d in subsets for s in subsets]


@pytest.mark.parametrize("candidate", [True, False])
@pytest.mark.parametrize("exempt", [True, False])
@pytest.mark.parametrize("file_is_cxx", [True, False])
def test_bind_spelling_exhaustive(candidate, exempt, file_is_cxx) -> None:
    lookup = SpellingLookup(_GUESS, _BARE, "a.h", candidate, exempt)
    cxx = frozenset({"a.h"}) if file_is_cxx else frozenset({"b.h"})
    for table in _tables():
        exported = table.dynamic | table.static
        # Oracle, stated over the union: the bare name is the spelling only
        # when the binary has it and not the guess, for a candidate whose
        # file is not proven C++ (unless exempt).
        expected = (
            candidate
            and _GUESS not in exported
            and _BARE in exported
            and (exempt or not file_is_cxx)
        )
        assert bind_spelling(lookup, table, cxx) is expected


def test_exported_cxx_files_exhaustive() -> None:
    guesses = (("a.h", frozenset({"_Z1av"})), ("b.h", frozenset({"_Z1bv", "_Z2bbv"})))
    for header_cxx in (frozenset(), frozenset({"c.h"}), frozenset({"a.h"})):
        evidence = CxxFileEvidence(header_cxx, guesses)
        for table in _tables():
            got = exported_cxx_files(evidence, table)
            assert header_cxx <= got
            exported = table.dynamic | table.static
            for file, names in guesses:
                assert (file in got) is (file in header_cxx or bool(names & exported))
        names = {"_Z1av", "_Z2bbv", "x"}
        for picked in itertools.chain.from_iterable(
            itertools.combinations(names, n) for n in range(4)
        ):
            # Either section of the table proves a C++ file.
            for side in ("dynamic", "static"):
                table = ExportTable(**{side: frozenset(picked)})
                got = exported_cxx_files(evidence, table)
                assert ("a.h" in got) is ("a.h" in header_cxx or "_Z1av" in picked)
                assert ("b.h" in got) is ("_Z2bbv" in picked)


def _fn(mangled: str, inline: bool) -> Function:
    return Function(
        name="f",
        mangled=mangled,
        return_type="void",
        is_inline=inline,
        origin=ScopeOrigin.PUBLIC_HEADER,
        access=AccessLevel.PUBLIC,
    )


@pytest.mark.parametrize("flags", list(itertools.product([True, False], repeat=3)))
def test_inline_fold_keeps_the_fact_and_survives_replace(flags) -> None:
    funcs = [_fn("_ZN1a1fEv", flag) for flag in flags] + [_fn("_ZN1a1gEv", False)]
    fold_inline_across_redeclarations(funcs)
    for f in funcs:
        assert f.is_inline_fact is not None
        assert f.is_inline == f.is_inline_fact.value
        # replace() re-runs the legacy/Fact bridge: a desynced pair reverts.
        assert dataclasses.replace(f).is_inline == f.is_inline
    assert all(f.is_inline is any(flags) for f in funcs[:3])
    assert funcs[3].is_inline is False
