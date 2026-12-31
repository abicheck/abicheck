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

"""Header facts and per-declaration binding inputs (ADR-097)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .abi_fundamental import AbiFundamental
from .declarations import Function, Variable
from .entities import EnumType, RecordType
from .fact import Fact
from .header_spelling import SpellingChoice
from .header_surface_inputs import (
    CxxFileEvidence,
    ExportLookup,
    ParseClass,
    SpellingLookup,
)
from .identity import EntityId
from .inline_reach import InlineReach
from .semantic_ir import SemanticIR
from .template_default_table import TemplateDefaults


@dataclass(frozen=True, kw_only=True)
class ClangAstTables:
    """Supplemental evidence shared by single-TU and manifest results."""

    pack_index_constant_values: dict[str, str] | None = None
    lambda_call_static: dict[str, bool] | None = None
    lambda_call_kinds: dict[str, str] | None = None
    #: The clang parse's C++20 concept/template-constraint table; ``None`` for
    #: castxml, a C parse, or no declared public set (not modelled).
    cxx_concept_constraints: dict[str, str] | None = None
    cxx_deduction_guides: dict[str, str] | None = None
    cxx_source_names: dict[str, str] | None = None
    #: The public headers' template-parameter defaults (ADR-085 D1), read from
    #: the clang AST by both backends; ``None`` when not modelled.
    class_template_min_args: dict[str, int] | None = None
    #: ``{name: True}`` for each class template a public header defines.
    class_template_defined: dict[str, bool] | None = None
    cxx_witnessed_base_members: dict[str, tuple[str, ...]] | None = None
    cxx_template_defaults: dict[str, TemplateDefaults] | None = None
    #: Entities the public headers' inline/template bodies reach (ADR-049
    #: 2026-12-12, ``model/inline_reach.py``); ``None`` when not modelled
    #: (castxml, a C parse, or no declared public set).
    cxx_inline_reach: InlineReach | None = None
    #: The public headers' ``using std::X;`` re-exports
    #: (``extract/headers/std_reexports.py``); ``None`` when not modelled.
    std_reexports: dict[str, str] | None = None

    extraction_provenance: dict[str, Any] | None = None
    enum_using_bindings: dict[str, dict[str, str] | None] | None = None
    castxml_source_contracts: dict[str, str] | None = None
    public_macro_constants: dict[str, str] | None = None
    module_reexports: dict[str, tuple[str, ...] | None] | None = None
    public_record_reexports: dict[str, str] | None = None
    resolved_slot_types: dict[str, str] | None = None
    #: header -> {linker name: name} of dependency functions the parse left out.
    skipped_dependency_functions: dict[str, dict[str, str]] | None = None

    def clang_ast_tables(self) -> dict[str, Any]:
        """Project supplemental header evidence to snapshot constructor keywords."""
        return {
            **(
                {"dump_provenance": self.extraction_provenance}
                if self.extraction_provenance is not None
                else {}
            ),
            "cxx_concept_constraints": self.cxx_concept_constraints,
            "cxx_deduction_guides": self.cxx_deduction_guides,
            "cxx_source_names": self.cxx_source_names,
            "cxx_witnessed_base_members": self.cxx_witnessed_base_members,
            "cxx_template_defaults": self.cxx_template_defaults,
            "cxx_inline_reach": self.cxx_inline_reach,
            "class_template_min_args": self.class_template_min_args,
            "class_template_defined": self.class_template_defined,
            "std_reexports": self.std_reexports,
            "pack_index_constant_values": self.pack_index_constant_values,
            "lambda_call_static": self.lambda_call_static,
            "lambda_call_kinds": self.lambda_call_kinds,
            "enum_using_bindings": self.enum_using_bindings,
            "castxml_source_contracts": self.castxml_source_contracts,
            "public_macro_constants": self.public_macro_constants,
            "module_reexports": self.module_reexports,
            "public_record_reexports": self.public_record_reexports,
            "resolved_slot_types": self.resolved_slot_types,
            "skipped_dependency_functions": self.skipped_dependency_functions,
        }


@dataclass(frozen=True)
class HeaderAstFields(ClangAstTables):
    """The already-parsed-object fields one header-AST *parser* feeds into a
    single-TU ``AbiSnapshot`` construction, plus the ``SemanticIR``
    normalized from them.
    """

    functions: tuple[Function, ...]
    variables: tuple[Variable, ...]
    types: tuple[RecordType, ...]
    enums: tuple[EnumType, ...]
    typedefs: dict[str, str]
    typedefs_qualified: dict[str, str]
    constants: dict[str, str]
    resolved_literal_constants: dict[str, int | str | list[int]] = field(
        default_factory=dict, kw_only=True
    )
    callable_alias_suffixes: dict[str, str] = field(default_factory=dict, kw_only=True)
    callable_alias_targets: dict[str, str] = field(default_factory=dict, kw_only=True)
    record_alias_targets: dict[str, str] = field(default_factory=dict, kw_only=True)
    nested_callable_alias_signatures: dict[str, str] = field(
        default_factory=dict, kw_only=True
    )
    typedef_entity_ids: dict[str, EntityId]
    constant_entity_ids: dict[str, EntityId]
    semantic_ir: SemanticIR
    #: Schema v69: each typedef's target ABI fact (see AbiSnapshot.typedef_abi_facts).
    typedef_abi_facts: dict[str, Fact[AbiFundamental]] = field(
        default_factory=dict, kw_only=True
    )
    #: ADR-097: what binding reads for each function/variable, aligned with
    #: ``functions``/``variables`` (``None`` where the parser recorded none;
    #: empty for a producer that records none at all).
    function_export_lookups: tuple[ExportLookup | None, ...] = field(
        default=(), kw_only=True
    )
    variable_export_lookups: tuple[ExportLookup | None, ...] = field(
        default=(), kw_only=True
    )
    #: ADR-097 step 3: each declaration's extern-"C" spelling choice (both
    #: outcomes), aligned the same way; ``None`` where the spelling is fixed.
    function_spelling_choices: tuple[SpellingChoice | None, ...] = field(
        default=(), kw_only=True
    )
    variable_spelling_choices: tuple[SpellingChoice | None, ...] = field(
        default=(), kw_only=True
    )
    #: Whether each function a re-spelling could group with another is a
    #: dependency declaration (``None``: not recorded), so binding can repeat
    #: the benign-duplicate collapse under the chosen spellings.
    function_dependencies: tuple[bool | None, ...] = field(default=(), kw_only=True)
    #: The header evidence the spelling rule reads (castxml only).
    cxx_file_evidence: CxxFileEvidence | None = field(default=None, kw_only=True)
    #: ``(header, lookup)`` for each entry of ``skipped_dependency_functions``
    #: whose linker name binding has yet to choose.
    skipped_spelling_lookups: tuple[tuple[str, SpellingLookup], ...] = field(
        default=(), kw_only=True
    )


@dataclass(frozen=True)
class HeaderSurface:
    """A header set observed under a single parse class."""

    producer: str
    parse_class: ParseClass
    fields: HeaderAstFields
