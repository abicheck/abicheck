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

"""``observe()``/``bind()`` mechanics (ADR-097 step 1), without a compiler.

The compiler-backed equivalence check is
``tests/test_header_surface_equivalence.py``.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.extract.header_surface import (
    HeaderRebinding,
    attach_rebinding,
    bind,
    observe,
    parse_class_of,
)
from abicheck.model import Function
from abicheck.model.header_surface_inputs import (
    NO_EXPORTS,
    CxxAbiTarget,
    ExportTable,
    HeaderLanguage,
)
from abicheck.model.identity import entity_id_for_function


class _Parser:
    """Reports one function per exported spelling, so any leak of the
    binding into the observation is visible in the output."""

    def __init__(self, exports: ExportTable, *, is_cxx: bool = True) -> None:
        self._exports = exports
        self._is_cxx = is_cxx
        self.probe = "default"

    def parse_functions(self) -> list[Function]:
        names = sorted(self._exports.dynamic | self._exports.static)
        return [
            Function(
                name=n,
                mangled=n,
                return_type=self.probe,
                entity_id=entity_id_for_function((), n, mangled_name=n),
            )
            for n in names
        ]

    def parse_variables(self) -> list[object]:
        return []

    parse_types = parse_enums = parse_variables

    def parse_typedefs(self) -> dict[str, str]:
        return {}

    parse_typedefs_qualified = parse_typedef_entity_ids = parse_typedefs
    parse_constants = parse_constant_entity_ids = parse_typedefs
    parse_typedef_abi_facts = parse_typedefs


def _attached(exports: ExportTable, **kwargs: bool) -> _Parser:
    parser = _Parser(exports, **kwargs)
    attach_rebinding(
        parser,
        HeaderRebinding(
            exports,
            lambda e: _Parser(e, **kwargs),
            parser,
            carried=("probe",),
        ),
    )
    return parser


def test_observation_is_independent_of_the_parsers_exports() -> None:
    surfaces = [
        observe(_attached(ExportTable.of(names, ())), producer="castxml")
        for names in ((), ("_Z1fv",), ("_Z1fv", "g"))
    ]
    assert all(s.fields == surfaces[0].fields for s in surfaces)
    assert surfaces[0].fields.functions == ()


@pytest.mark.parametrize(
    "exports",
    [
        NO_EXPORTS,
        ExportTable.of(["_Z1fv"], []),
        ExportTable.of([], ["g"]),
        ExportTable.of(["a", "b"], ["c"]),
        ExportTable(no_binary_evidence=True),
    ],
)
def test_bind_equals_the_parse_built_with_those_exports(exports: ExportTable) -> None:
    surface = observe(_attached(ExportTable.of(["x"], [])), producer="castxml")
    bound = bind(surface, exports)
    assert bound.functions == tuple(_Parser(exports).parse_functions())
    # The bound fields carry their own normalized IR, not the empty placeholder.
    assert bool(bound.semantic_ir.occurrences) == bool(bound.functions)


def test_rebinding_carries_state_stamped_after_construction() -> None:
    parser = _attached(ExportTable.of(["f"], []))
    parser.probe = "probed"  # replaced by the backend after construction
    parser.stamped = "toolchain"  # type: ignore[attr-defined]
    rebound = parser._abicheck_rebinding.rebind(ExportTable.of(["h"], []))  # type: ignore[attr-defined]
    assert (rebound.probe, rebound.stamped) == ("probed", "toolchain")
    assert rebound._exports == ExportTable.of(["h"], [])
    assert (
        bind(observe(parser, producer="castxml"), ExportTable.of(["h"], []))
        .functions[0]
        .return_type
        == "probed"
    )


def test_observe_refuses_a_parser_without_a_rebinding() -> None:
    with pytest.raises(TypeError, match="observe"):
        observe(_Parser(NO_EXPORTS), producer="castxml")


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
    parser = _Parser(NO_EXPORTS)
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
    parser = _Parser(NO_EXPORTS)
    if is_cxx is None:
        del parser._is_cxx
    else:
        parser._is_cxx = is_cxx
    assert parse_class_of(parser, producer, NO_EXPORTS).language is language
