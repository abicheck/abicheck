# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Observe and bind one surface under several export tables."""

from __future__ import annotations

import itertools

import pytest

from abicheck.extract import header_surface
from abicheck.extract.header_surface import (
    HeaderObservationSource,
    attach_observation_source,
    bind,
    observe,
    parse_class_of,
    parse_header_ast_fields,
)
from abicheck.model import Function
from abicheck.model.header_surface_inputs import (
    NO_EXPORTS,
    CxxAbiTarget,
    ExportLookup,
    ExportTable,
    HeaderLanguage,
)
from abicheck.model.identity import entity_id_for_function
from abicheck.storage.ast_size_observer import sole_observer_scope
from abicheck.storage.header_ast_cache import ast_acquisition_scope


class _Parser:
    """One header declaration whose export lookup can be bound separately."""

    def __init__(self, *, is_cxx: bool = True) -> None:
        self._is_cxx = is_cxx
        self._root: object | None = None
        self.export_lookups: dict[int, ExportLookup] = {}

    def parse_functions(self) -> list[Function]:
        function = Function(
            name="f",
            mangled="_Z1fv",
            return_type="int",
            entity_id=entity_id_for_function((), "f", mangled_name="_Z1fv"),
        )
        self.export_lookups[id(function)] = ExportLookup(("_Z1fv",), "f")
        return [function]

    def parse_variables(self) -> list[object]:
        return []

    parse_types = parse_enums = parse_variables

    def parse_typedefs(self) -> dict[str, str]:
        return {}

    parse_typedefs_qualified = parse_typedef_entity_ids = parse_typedefs
    parse_constants = parse_constant_entity_ids = parse_typedefs
    parse_typedef_abi_facts = parse_typedefs


def _attached(exports: ExportTable) -> _Parser:
    parser = _Parser()
    attach_observation_source(parser, HeaderObservationSource(exports))
    return parser


def test_observation_is_independent_of_the_parsers_exports() -> None:
    surfaces = [
        observe(_attached(ExportTable.of(names, ())), producer="castxml")
        for names in ((), ("_Z1fv",), ("_Z1fv", "g"))
    ]
    assert all(s.fields == surfaces[0].fields for s in surfaces)
    assert [f.mangled for f in surfaces[0].fields.functions] == ["_Z1fv"]


@pytest.mark.parametrize(
    ("exports", "expected_visibility"),
    [
        (ExportTable.of(["_Z1fv"], ()), "public"),
        (ExportTable.of((), ["_Z1fv"]), "elf_only"),
        (ExportTable.of(["other"], ()), "hidden"),
        (ExportTable(no_binary_evidence=True), "public"),
    ],
)
def test_bind_checks_one_declaration_against_each_export_table(
    exports: ExportTable, expected_visibility: str
) -> None:
    surface = observe(_attached(NO_EXPORTS), producer="castxml")
    bound = bind(surface, exports)
    assert bound.functions[0].visibility == expected_visibility
    assert bound.semantic_ir.occurrences


def test_observe_requires_a_frontend_source() -> None:
    with pytest.raises(TypeError, match="observe"):
        observe(_Parser(), producer="castxml")


def test_observation_without_a_disk_key_shares_only_the_same_ast() -> None:
    first = _attached(NO_EXPORTS)
    first._root = object()
    same_ast = _attached(NO_EXPORTS)
    same_ast._root = first._root
    another = _attached(NO_EXPORTS)
    another._root = object()
    with ast_acquisition_scope():
        initial = observe(first, producer="castxml")
        assert observe(same_ast, producer="castxml").fields is initial.fields
        assert observe(another, producer="castxml").fields is not initial.fields
        member = parse_header_ast_fields(same_ast, producer="castxml")
    assert member.functions == initial.fields.functions
    assert member.functions[0] is not initial.fields.functions[0]


@pytest.mark.parametrize("names", [(), ("_Z1fv",), ("other",)])
def test_a_side_nobody_shares_reads_the_same_without_a_copy(
    monkeypatch: pytest.MonkeyPatch, names: tuple[str, ...]
) -> None:
    def parser() -> _Parser:
        found = _attached(ExportTable.of(names, ()) if names else NO_EXPORTS)
        found._root = object()
        return found

    with ast_acquisition_scope():
        borrowed = parse_header_ast_fields(parser(), producer="castxml")
        monkeypatch.setattr(
            header_surface, "deepcopy", lambda _: pytest.fail("copied a declaration")
        )
        with sole_observer_scope():
            owned = parse_header_ast_fields(parser(), producer="castxml")
    assert owned == borrowed


@pytest.mark.parametrize("attached", [False, True])
def test_standalone_parse_preserves_declarations_without_exports(
    attached: bool,
) -> None:
    parser = _attached(NO_EXPORTS) if attached else _Parser()
    fields = parse_header_ast_fields(parser, producer="castxml")
    assert [function.mangled for function in fields.functions] == ["_Z1fv"]
    assert fields.semantic_ir.occurrences


_ITANIUM = ("_Z1fv", "__Z1gv")
_MSVC = ("?f@@YAXXZ",)
_C = ("plain", "_plain")


@pytest.mark.parametrize(
    "names",
    [
        combo
        for k in range(4)
        for combo in itertools.combinations((*_ITANIUM, *_MSVC, *_C), k)
    ],
)
def test_parse_class_abi_comes_from_the_full_export_table(
    names: tuple[str, ...],
) -> None:
    # Oracle: ADR-097 D2 -- Itanium or MSVC when only one is present, none
    # when both or neither are.
    itanium = any(n in _ITANIUM for n in names)
    msvc = any(n in _MSVC for n in names)
    expected = (
        CxxAbiTarget.ITANIUM
        if itanium and not msvc
        else CxxAbiTarget.MSVC
        if msvc and not itanium
        else CxxAbiTarget.NONE
    )
    half = len(names) // 2
    exports = ExportTable.of(names[:half], names[half:])
    assert parse_class_of(object(), "castxml", exports).cxx_abi is expected


@pytest.mark.parametrize(
    ("recorded", "language"),
    [("c", HeaderLanguage.C), ("c++", HeaderLanguage.CXX)],
)
@pytest.mark.parametrize("is_cxx", [None, True, False])
def test_parse_class_language_prefers_the_recorded_mode(
    recorded: str, language: HeaderLanguage, is_cxx: bool | None
) -> None:
    # castxml parses C headers in C mode and records it; it has no _is_cxx.
    parser = _Parser()
    if is_cxx is None:
        del parser._is_cxx
    else:
        parser._is_cxx = is_cxx
    parser._abicheck_ast_toolchain = {"resolved_lang_mode": recorded}  # type: ignore[attr-defined]
    assert parse_class_of(parser, "castxml", NO_EXPORTS).language is language


@pytest.mark.parametrize(
    ("producer", "is_cxx", "language"),
    [
        ("castxml", None, HeaderLanguage.CXX),
        ("clang", True, HeaderLanguage.CXX),
        ("clang", False, HeaderLanguage.C),
    ],
)
def test_parse_class_language_is_the_mode_the_parse_ran_in(
    producer: str, is_cxx: bool | None, language: HeaderLanguage
) -> None:
    parser = _Parser()
    if is_cxx is None:
        del parser._is_cxx
    else:
        parser._is_cxx = is_cxx
    assert parse_class_of(parser, producer, NO_EXPORTS).language is language
