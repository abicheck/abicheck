# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""A public slot keeps the dependency record its type was resolved to.

Bug class ``extraction.slot_spelling_differs_from_its_record``: a type slot is
written as the source has it (``vector<int>``), while the record's own name
states its defaulted template arguments (``std::vector<int, std::allocator<int>>``).
Dependency scoping searched the slot's text for the record's name only, so it
dropped the record a public declaration embeds.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.model import (
    EnumType,
    Fact,
    Function,
    Param,
    RecordType,
    TypeField,
    Variable,
)
from abicheck.workflows.dump.dependency_retention import (
    directly_referenced_dependency_names,
)
from tests._abicheck_subprocess import abicheck_command

_RECORDS = {
    "std::vector<int, std::allocator<int>>": "vector<int>",
    "dep::ring<char, 16, dep::pool<char>>": "ring<char, 16>",
    "dep::handle<dep::closer>": "handle<>",
}


def _dependency(identity: str) -> RecordType:
    return RecordType(
        name=identity.split("::", 1)[1], qualified_name=identity, kind="class"
    )


def _slot(position: str, spelling: str, fact: Fact[tuple[str, ...]] | None) -> dict:
    """The three declaration lists with *spelling* in one public slot."""
    fn = Function(name="f", mangled="_Z1fv", return_type="void")
    if position == "return":
        fn.return_type, fn.return_type_identities_fact = spelling, fact
    elif position == "parameter":
        fn.params = [Param(name="p", type=spelling, type_identities_fact=fact)]
    var = Variable(name="v", mangled="v", type="int")
    if position == "variable":
        var.type, var.type_identities_fact = spelling, fact
    fields = [TypeField(name="x", type="int")]
    if position == "field":
        fields.append(TypeField(name="m", type=spelling, type_identities_fact=fact))
    own = RecordType(name="Own", kind="struct", fields=fields)
    return {"kept_functions": [fn], "kept_variables": [var], "kept_types": [own]}


def _retained(slot: dict, *, kept_enums: tuple[EnumType, ...] = ()) -> set[str]:
    return directly_referenced_dependency_names(
        **slot,
        kept_enums=list(kept_enums),
        dep_candidates=[_dependency(identity) for identity in _RECORDS],
    )


@pytest.mark.parametrize("position", ["return", "parameter", "variable", "field"])
@pytest.mark.parametrize(("identity", "spelling"), _RECORDS.items())
def test_a_slot_keeps_exactly_the_record_it_resolves_to(
    position: str, identity: str, spelling: str
) -> None:
    slot = _slot(position, f"const {spelling} &", Fact.present((identity,)))
    assert _retained(slot) == {identity}


@pytest.mark.parametrize("position", ["return", "parameter", "variable", "field"])
@pytest.mark.parametrize(
    "fact",
    [None, Fact.not_collected(), Fact.present(()), Fact.present(("other::vector",))],
)
def test_a_slot_that_resolves_elsewhere_keeps_nothing(
    position: str, fact: Fact[tuple[str, ...]] | None
) -> None:
    assert _retained(_slot(position, "vector<int>", fact)) == set()


def test_an_identity_a_kept_declaration_also_has_is_ambiguous() -> None:
    identity = "dep::handle<dep::closer>"
    slot = _slot("field", "handle<>", Fact.present((identity,)))
    slot["kept_types"].append(_dependency(identity))
    assert _retained(slot) == set()
    enum = EnumType(name="handle", qualified_name=identity)
    slot = _slot("field", "handle<>", Fact.present((identity,)))
    assert _retained(slot, kept_enums=(enum,)) == set()


@pytest.mark.integration
def test_a_dump_keeps_every_standard_record_a_public_slot_names(
    tmp_path: Path,
) -> None:
    """``<map>`` makes the reader spell ``std::vector``'s default allocator in
    the record name; the slots keep the source spelling either way."""
    for tool in ("castxml", "g++"):
        if shutil.which(tool) is None:
            pytest.skip(f"missing tool: {tool}")
    header = tmp_path / "api.hpp"
    header.write_text(
        "#pragma once\n#include <vector>\n#include <map>\n"
        "struct Holder { std::vector<int> v; };\n"
        "void take(const std::vector<char>& p);\n"
        "std::vector<short> give();\n"
        "extern std::vector<double> table;\n"
        "extern std::map<int, int> lookup;\n"
        "struct Derived : std::vector<long> {};\n"
    )
    source = tmp_path / "api.cpp"
    source.write_text(
        '#include "api.hpp"\nvoid take(const std::vector<char>&) {}\n'
        "std::vector<short> give() { return {}; }\nstd::vector<double> table;\n"
        "std::map<int, int> lookup;\nvoid use(Holder, Derived) {}\n"
    )
    lib = tmp_path / "libapi.so"
    subprocess.run(["g++", "-shared", "-fPIC", "-o", str(lib), str(source)], check=True)
    out = tmp_path / "api.json"
    proc = subprocess.run(
        abicheck_command("dump", str(lib), "-H", str(header), "-o", str(out)),
        env={**os.environ, "ABICHECK_AST_FRONTEND": "castxml"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    types = json.loads(out.read_text())["sections"]["types"]["payload"]["types"]
    elements = {
        found[1]
        for t in types
        # libc++'s own ``vector`` is in the inline namespace ``std::__1``.
        if (
            found := re.match(
                r"std::(?:__1::)?vector<(\w+)", t.get("qualified_name") or ""
            )
        )
    }
    assert elements == {"int", "char", "short", "double", "long"}
