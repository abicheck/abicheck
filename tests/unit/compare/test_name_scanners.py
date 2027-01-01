# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The name scanners that jump from bracket to bracket answer what a walk over
every character answers, and the alias index what a search of every spelling
answers."""

from __future__ import annotations

import random
import re
from types import SimpleNamespace
from typing import Any

import pytest

from abicheck import diff_types_abicc_parity as parity
from abicheck.compare import retargeted_template_use as use
from abicheck.compare.template_surface import strip_template_args
from abicheck.compare.type_name_boundary import (
    identifiers,
    is_identifier,
    occurs_as_identifier,
)
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.export_entity_name import strip_template_args as strip_every_angle
from abicheck.model.qualified_name_split import split_top_level_scopes
from abicheck.model.specialization_spelling import split_top_level

_PIECES = [
    *("<", ">", "<", ">", "::", "::", ":", " ", ",", "(", ")", "[", "]"),
    *('"', "'", "\\", "operator", "operator ", "<<", ">>=", "->", "<=>", "*"),
    *("a", "B_", "1", "é", "\n"),
]
_OPERATOR = re.compile(r"\boperator\s*(?:<=>|<<=|>>=|<<|>>|<=|>=|->\*?|<|>)")


def _names(seed: int, count: int = 4000) -> list[str]:
    rng = random.Random(seed)
    return ["".join(rng.choices(_PIECES, k=rng.randrange(16))) for _ in range(count)]


def _walk_strip(name: str, *, operators: bool) -> str:
    out, depth, i = "", 0, 0
    while i < len(name):
        if operators and depth == 0 and (m := _OPERATOR.match(name, i)):
            out += m.group()
            i = m.end()
            continue
        if name[i] == "<":
            depth += 1
        elif name[i] == ">":
            depth = max(depth - 1, 0)
        elif depth == 0:
            out += name[i]
        i += 1
    return out


def _walk_split(text: str, sep: str) -> list[str]:
    parts, depth, i = [""], 0, 0
    while i < len(text):
        char = text[i]
        if char in "\"'":
            end = i + 1
            while end < len(text) and text[end] != char:
                end += 2 if text[end] == "\\" else 1
            parts[-1] += text[i : end + 1]
            i = end + 1
            continue
        if char in "<([":
            depth += 1
        elif char in ">)]":
            depth = max(depth - 1, 0)
        elif depth == 0 and text.startswith(sep, i):
            parts.append("")
            i += len(sep)
            continue
        parts[-1] += char
        i += 1
    return parts


def _walk_scopes(text: str) -> list[str]:
    if "::" not in text and "<" not in text:
        return [text] if text else []
    parts, depth, i = [""], 0, 0
    while i < len(text):
        if depth == 0 and text.startswith("::", i):
            parts.append("")
            i += 2
            continue
        depth = max(depth + (text[i] == "<") - (text[i] == ">"), 0)
        parts[-1] += text[i]
        i += 1
    return [p.strip() for p in parts if p.strip()]


@pytest.mark.parametrize("seed", range(3))
def test_scanners_equal_a_walk_over_every_character(seed: int) -> None:
    for name in _names(seed):
        assert strip_template_args(name) == (
            _walk_strip(name, operators=True).rstrip() if "<" in name else name
        ), name
        assert strip_every_angle(name) == _walk_strip(name, operators=False).strip()
        assert split_top_level_scopes(name) == _walk_scopes(name), name
        for sep in ("::", ",", " "):
            assert split_top_level(name, sep) == _walk_split(name, sep), (name, sep)


def test_identifiers_answer_the_boundary_question() -> None:
    words = ["a", "B_", "1", "é", "operator", "aB_", "a1"]
    assert all(map(is_identifier, words)) and not is_identifier("a>")
    for text in [*_names(7), " ".join(_names(8, 200))]:
        for word in words:
            assert (word in identifiers(text)) == occurs_as_identifier(word, text)


@pytest.mark.parametrize("seed", range(40))
def test_alias_words_equal_a_search_of_every_spelling(seed: int) -> None:
    rng = random.Random(seed)
    leaves = [f"T{i}" for i in range(8)]
    scopes = ["", "ns::", "Tr<int>::", "Tr<a::b>::"]
    typedefs = {
        rng.choice(scopes) + rng.choice(leaves): rng.choice(
            ["int", "{0}", "Box<{0}>", "{0}x", "P<{0}, {1}>", "ns::{0}"]
        ).format(*rng.sample(leaves, 2))
        for _ in range(12)
    } | {"Tr<a::b>": "b>", "ns::Z": "Q<a::b>"}
    side: Any = SimpleNamespace(typedefs=typedefs, rows=lambda family: {})
    for alias in [*typedefs, "absent"]:
        words = {alias.rpartition("::")[2]}
        while new := {
            leaf
            for name, text in typedefs.items()
            if (leaf := name.rpartition("::")[2]) not in words
            and any(occurs_as_identifier(w, text) for w in words)
        }:
            words |= new
        assert use._words(side, alias) == words
        for text in typedefs.values():
            named = use._names(frozenset(words))
            assert named(text) == any(occurs_as_identifier(w, text) for w in words)
            assert not named(None)


def _overloads(*members: tuple[str, str, bool]) -> AbiSnapshot:
    return AbiSnapshot(
        library="l",
        version="1",
        functions=[
            Function(
                name=name,
                mangled=symbol,
                return_type="int",
                is_const=const,
                params=[Param(name="x", type="int")] if symbol.endswith("i") else [],
            )
            for name, symbol, const in members
        ],
    )


def test_overload_sets_are_keyed_only_when_a_const_member_is_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    keyed: list[str] = []
    real = parity.function_overload_set_key

    def counted(function: Function, name: str) -> str:
        keyed.append(name)
        return real(function, name)

    monkeypatch.setattr(parity, "function_overload_set_key", counted)
    both = [("C::f", "_ZN1C1fEv", False), ("C::f", "_ZNK1C1fEv", True)]
    other = ("C::g", "_ZNK1C1gEv", True)
    assert parity._diff_const_overloads(_overloads(*both), _overloads(*both)) == []
    assert keyed == []
    for pair in (both, [(n, s[:-1] + "i", c) for n, s, c in both]):
        lost = parity._diff_const_overloads(
            _overloads(*pair, other), _overloads(pair[0], other)
        )
        assert [c.symbol for c in lost] == [pair[1][1]]
    assert keyed
