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

"""``parse_header_ast_fields`` -- the single-parser (non-manifest) choke
point for a header-AST parser's own ``parse_*()`` methods, feeding both the
legacy ``AbiSnapshot`` field shapes and a real :class:`~abicheck.model.
semantic_ir.SemanticIR` (ADR-063 Phase 6, third and fourth slices).

``dumper.py``'s ``_dump_pe``/``_dump_macho`` have no ``--dump-manifest``
support (ADR-050 D3 is ELF-scoped) and so never go through
``dumper_manifest.resolve_header_ast_result``'s manifest-aware merge -- this
module is their equivalent. Split out as its own leaf module, rather than
living alongside ``resolve_header_ast_result`` in ``dumper_manifest.py`` or
inlined at either PE/Mach-O construction site in ``dumper.py``, because
both of those files are already at (or, for ``dumper.py``, very near) their
own ``architecture/debt.yaml`` size baseline/cap -- this module absorbs the
actual parse-and-normalize logic so each construction site needs only one
function call plus one new ``semantic_ir=`` keyword instead of a second,
inline ``normalize_header_ast()`` call.

Leaf module: imports only ``model``/``extract.semantic_normalizer`` (ADR-061
D10) -- *parser* is typed structurally (:class:`_HeaderAstParser`, a
``Protocol``) rather than by importing ``dumper_castxml._CastxmlParser``/
``dumper_clang._ClangAstParser`` directly, which would be an ``extract ->``
(unclassified flat root module) edge the architecture gate forbids for a
migrated package -- both concrete parser classes already satisfy this
Protocol structurally, so no change is needed on their side.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any, Protocol, cast

from ..model import EnumType, Function, RecordType, Variable
from ..model.abi_fundamental import AbiFundamental
from ..model.fact import Fact
from ..model.header_surface_inputs import CxxFileEvidence, ExportLookup
from ..model.identity import EntityId
from ..model.lambda_call_kinds import legacy_static_flags
from ..model.semantic_ir import SemanticIR
from ..model.template_default_table import TemplateDefaults
from ..model.vocabulary import ScopeOrigin
from ..storage.header_ast_cache import (
    ast_acquisition_active,
    retain_ast_context_object,
    run_ast_acquisition,
)
from .declaration_provenance import classify_origin
from .extraction_limitations import (
    parser_limitations,
    provenance_with_limitations,
    unresolved_spelling_limitation,
)
from .header_parse_class import parse_class_of
from .headers.castxml.clang_semantics import (
    castxml_concept_constraints,
    castxml_template_defaults,
)
from .headers.clang.callable_alias_types import resolved_callable_alias_targets
from .headers.clang.concept_constraints import collect_cxx_concept_constraints
from .headers.clang.module_exports import stamp_module_exports
from .headers.clang.nested_callable_aliases import (
    clang_nested_callable_alias_signatures,
)
from .headers.clang.template_default_entries import (
    public_class_template_arities,
    public_defined_class_templates,
    public_template_defaults,
    template_default_entries,
)
from .headers.clang.typedefs import resolved_record_alias_targets
from .semantic_normalizer import normalize_header_ast

__all__ = ["AST_SCOPE_ATTRIBUTES", "HeaderAstFields", "parse_header_ast_fields"]

#: The parser attributes the shared normalization's scope key reads. Both
#: header parsers carry all of them; ``_root`` first, since without it no
#: key can tell two parses apart.
AST_SCOPE_ATTRIBUTES = ("_root", "_pub_header_segs", "_pub_dir_segs")


class _HeaderAstParser(Protocol):
    """The subset of ``dumper_castxml._CastxmlParser``'s/
    ``dumper_clang._ClangAstParser``'s public surface this module needs --
    both already satisfy this structurally, with no import of either
    concrete class (see this module's own docstring)."""

    def parse_functions(self) -> Iterable[Function]: ...
    def parse_variables(self) -> Iterable[Variable]: ...
    def parse_types(self) -> Iterable[RecordType]: ...
    def parse_enums(self) -> Iterable[EnumType]: ...
    def parse_typedefs(self) -> dict[str, str]: ...
    def parse_typedefs_qualified(self) -> dict[str, str]: ...
    def parse_constants(self) -> dict[str, str]: ...
    def parse_typedef_entity_ids(self) -> dict[str, EntityId]: ...
    def parse_typedef_abi_facts(self) -> dict[str, Fact[AbiFundamental]]: ...
    def parse_constant_entity_ids(self) -> dict[str, EntityId]: ...


@dataclass(frozen=True, kw_only=True)
class ClangAstTables:
    """Supplemental evidence shared by single-TU and manifest results."""

    pack_index_constant_values: dict[str, str] | None = None
    lambda_call_static: dict[str, bool] | None = None
    lambda_call_kinds: dict[str, str] | None = None
    #: The clang parse's C++20 concept/template-constraint table; ``None`` for
    #: castxml, a C parse, or no declared public set (not modelled).
    cxx_concept_constraints: dict[str, str] | None = None
    #: The public headers' template-parameter defaults (ADR-085 D1), read from
    #: the clang AST by both backends; ``None`` when not modelled.
    class_template_min_args: dict[str, int] | None = None
    #: ``{name: True}`` for each class template a public header defines.
    class_template_defined: dict[str, bool] | None = None
    cxx_template_defaults: dict[str, TemplateDefaults] | None = None
    #: The public headers' ``using std::X;`` re-exports
    #: (``extract/headers/std_reexports.py``); ``None`` when not modelled.
    std_reexports: dict[str, str] | None = None

    extraction_provenance: dict[str, Any] | None = None
    enum_using_bindings: dict[str, dict[str, str] | None] | None = None
    module_reexports: dict[str, tuple[str, ...] | None] | None = None

    def clang_ast_tables(self) -> dict[str, Any]:
        """Project supplemental header evidence to snapshot constructor keywords."""
        return {
            **(
                {"dump_provenance": self.extraction_provenance}
                if self.extraction_provenance is not None
                else {}
            ),
            "cxx_concept_constraints": self.cxx_concept_constraints,
            "cxx_template_defaults": self.cxx_template_defaults,
            "class_template_min_args": self.class_template_min_args,
            "class_template_defined": self.class_template_defined,
            "std_reexports": self.std_reexports,
            "pack_index_constant_values": self.pack_index_constant_values,
            "lambda_call_static": self.lambda_call_static,
            "lambda_call_kinds": self.lambda_call_kinds,
            "enum_using_bindings": self.enum_using_bindings,
            "module_reexports": self.module_reexports,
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
    function_spelling_choices: tuple[Any, ...] = field(default=(), kw_only=True)
    variable_spelling_choices: tuple[Any, ...] = field(default=(), kw_only=True)
    #: Whether each function a re-spelling could group with another is a
    #: dependency declaration (``None``: not recorded), so binding can repeat
    #: the benign-duplicate collapse under the chosen spellings.
    function_dependencies: tuple[bool | None, ...] = field(default=(), kw_only=True)
    #: The header evidence the spelling rule reads (castxml only).
    cxx_file_evidence: CxxFileEvidence | None = field(default=None, kw_only=True)


def _aligned(
    recorded: object, declarations: tuple[Function, ...] | tuple[Variable, ...]
) -> tuple[Any, ...]:
    """*recorded* (``id(declaration) -> value``) in declaration order."""
    if not isinstance(recorded, dict):
        return ()
    return tuple(recorded.get(id(d)) for d in declarations)


def _std_reexports(parser: object, producer: str) -> dict[str, str] | None:
    """The re-export table of a C++ parse (``None``: not modelled)."""
    from .headers.std_reexports import castxml_std_reexports, clang_std_reexports

    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    segs = getattr(parser, "_pub_header_segs", [])
    dirs = getattr(parser, "_pub_dir_segs", [])
    have_public_set = bool(getattr(parser, "_have_public_set", False))
    if producer == "castxml":
        return castxml_std_reexports(root, segs, dirs, have_public_set)
    if not getattr(parser, "_is_cxx", False):
        return None
    return clang_std_reexports(root, segs, dirs, have_public_set)


def _pack_index_values(
    parser: object, producer: str, constants: dict[str, str]
) -> dict[str, str] | None:
    from xml.etree.ElementTree import Element

    from .headers.castxml.clang_semantics import load_clang_semantics
    from .headers.clang.pack_index_values import pack_index_constant_values

    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    if not constants:
        return None
    if producer == "castxml" and isinstance(root, Element):
        values = load_clang_semantics(root).pack_index_values
    elif producer == "clang" and isinstance(root, dict):
        values = pack_index_constant_values(root)
    else:
        return None
    return {name: value for name, value in values.items() if name in constants} or None


def _resolved_literal_constants(
    parser: object, producer: str
) -> dict[str, int | str | list[int]]:
    from xml.etree.ElementTree import Element

    from .headers.castxml.clang_semantics import load_clang_semantics
    from .headers.clang.literal_constant_probe import VALUES_KEY

    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    if producer == "castxml" and isinstance(root, Element):
        return load_clang_semantics(root).literal_values
    if producer == "clang" and isinstance(root, dict):
        return cast("dict[str, int | str | list[int]]", root.get(VALUES_KEY, {}))
    return {}


def _lambda_call_kinds(
    parser: object, producer: str, aliases: dict[str, str]
) -> dict[str, str] | None:
    from xml.etree.ElementTree import Element

    from .headers.castxml.clang_semantics import load_clang_semantics
    from .headers.clang.lambda_aliases import lambda_alias_rows

    if not getattr(parser, "_have_public_set", False):
        return None
    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    if producer == "castxml" and isinstance(root, Element):
        rows = load_clang_semantics(root).lambda_aliases
    elif (
        producer == "clang"
        and isinstance(root, dict)
        and getattr(parser, "_is_cxx", False)
    ):
        rows = lambda_alias_rows(root)
    else:
        return None
    if rows is None:
        return None
    headers = getattr(parser, "_pub_header_segs", [])
    directories = getattr(parser, "_pub_dir_segs", [])
    return {
        name: kind
        for name, (file, kind) in rows.items()
        if name in aliases
        and classify_origin(file, headers, directories, have_public_set=True)
        is ScopeOrigin.PUBLIC_HEADER
    }


def _enum_using_bindings(
    parser: object, producer: str
) -> dict[str, dict[str, str] | None] | None:
    from xml.etree.ElementTree import Element

    from .headers.castxml.clang_semantics import load_clang_semantics
    from .headers.using_enum import enum_using_rows, public_enum_using_table

    if not getattr(parser, "_have_public_set", False):
        return None
    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    if producer == "castxml" and isinstance(root, Element):
        rows = load_clang_semantics(root).enum_using_rows
    elif (
        producer == "clang"
        and isinstance(root, dict)
        and getattr(parser, "_is_cxx", False)
    ):
        rows = enum_using_rows(root)
    else:
        return None
    if rows is None:
        return None
    return public_enum_using_table(
        rows,
        getattr(parser, "_pub_header_segs", []),
        getattr(parser, "_pub_dir_segs", []),
    )


def _template_tables(
    parser: object, producer: str
) -> tuple[
    dict[str, TemplateDefaults] | None, dict[str, int] | None, dict[str, bool] | None
]:
    from xml.etree.ElementTree import Element

    from .headers.castxml.clang_semantics import load_clang_semantics

    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    headers = getattr(parser, "_pub_header_segs", [])
    directories = getattr(parser, "_pub_dir_segs", [])
    if not getattr(parser, "_have_public_set", False):
        return None, None, None
    if producer == "castxml":
        defaults = castxml_template_defaults(root, headers, directories, True)
        arities = (
            load_clang_semantics(root).class_template_arities
            if isinstance(root, Element)
            else None
        )
        if arities is None:
            return defaults, None, None
        return (
            defaults,
            public_class_template_arities(arities, headers, directories),
            public_defined_class_templates(arities, headers, directories),
        )
    if not isinstance(root, dict) or not getattr(parser, "_is_cxx", False):
        return None, None, None
    entries: list[tuple[str, int, str, bool]] = []
    defaults = public_template_defaults(
        template_default_entries(root, arities=entries), headers, directories
    )
    return (
        defaults,
        public_class_template_arities(entries, headers, directories),
        public_defined_class_templates(entries, headers, directories),
    )


def _concept_constraints(parser: object, producer: str) -> dict[str, str] | None:
    """The concept table of a C++ parse (``None``: not modelled). The clang
    parser reads it from its own AST; the castxml parser's XML root carries
    the entries its clang join read (``castxml/clang_semantics_join.py``)."""
    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    segs = getattr(parser, "_pub_header_segs", [])
    dirs = getattr(parser, "_pub_dir_segs", [])
    have_public_set = bool(getattr(parser, "_have_public_set", False))
    if producer == "castxml":
        return castxml_concept_constraints(root, segs, dirs, have_public_set)
    if not getattr(parser, "_is_cxx", False):
        return None
    return collect_cxx_concept_constraints(root, segs, dirs, have_public_set)


class PrenormalizedHeaderAst:
    """Base of a header parser whose backend produced :class:`HeaderAstFields`
    directly (``extract/headers/gcc``), so :func:`parse_header_ast_fields`
    returns them instead of walking an AST. Lives here so the backend
    depends on this module, never the reverse."""

    normalized_fields: HeaderAstFields


def parse_header_ast_fields(
    parser: _HeaderAstParser, *, producer: str
) -> HeaderAstFields:
    """Parse member facts once and share only member-independent normalization.

    The concrete parsers deliberately use export evidence while constructing
    their legacy declarations (including constructor/destructor fallbacks and
    surface facts).  Reconstructing those decisions after a neutral parse is
    both slower and lossy.  Keep that established per-member binding path, and
    single-flight only the canonical ``SemanticIR`` derived from it.
    """
    # A backend that already normalized its facts (native GCC) has no AST to
    # re-walk. Matched by type, not by probing every parser for an attribute
    # only that one provides.
    if isinstance(parser, PrenormalizedHeaderAst):
        return parser.normalized_fields
    legacy = _parse_header_ast_legacy(parser, producer)
    # The shared normalization is keyed on the parsed AST's identity. A
    # parser that does not expose its root cannot be keyed: every such
    # parse would share ``id(None)`` and receive the first one's IR, so it
    # normalizes its own fields instead.
    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    if not ast_acquisition_active() or root is None:
        semantic_ir = _normalize_header_ast_fields(legacy, producer=producer)
    else:
        retain_ast_context_object(root)
        # The parser interface is structural. Only the two backends with a
        # rebinding can publish an observation for a typed parse class.
        rebinding = getattr(parser, "_abicheck_rebinding", None)
        neutral_factory = None if rebinding is None else rebinding.neutral
        scope_key = repr(
            (
                id(root),
                *(tuple(getattr(parser, a, ())) for a in AST_SCOPE_ATTRIBUTES[1:]),
                getattr(parser, "_target_triple", None),
                getattr(parser, "_is_cxx", None),
                parse_class_of(parser, producer, rebinding.exports)
                if rebinding is not None
                else None,
            )
        )

        def _normalize_context() -> SemanticIR:
            if neutral_factory is None:
                # A structural parser without a neutral factory cannot prove
                # that export evidence did not affect its occurrences. Keep
                # its normalization member-local rather than publishing the
                # first binary's view under a shared context key.
                return _normalize_header_ast_fields(legacy, producer=producer)
            neutral = _parse_header_ast_legacy(neutral_factory(), producer)
            return _normalize_header_ast_fields(neutral, producer=producer)

        if neutral_factory is None:
            semantic_ir = _normalize_context()
        else:
            semantic_ir = run_ast_acquisition(
                f"{producer}-normalized",
                scope_key,
                _normalize_context,
                # `scope_key` embeds `id(root)`, so this entry is only
                # meaningful while that exact root is alive.
                group=root,
            )
    return replace(legacy, semantic_ir=semantic_ir)


def _parse_header_ast_legacy(
    parser: _HeaderAstParser, producer: str
) -> HeaderAstFields:
    functions = tuple(parser.parse_functions())
    root = getattr(parser, "_root", None)
    if producer == "clang":
        stamp_module_exports(root, functions)
    variables = tuple(parser.parse_variables())
    types = tuple(parser.parse_types())
    enums = tuple(parser.parse_enums())
    typedefs_qualified = parser.parse_typedefs_qualified()
    typedef_entity_ids = parser.parse_typedef_entity_ids()
    constants = parser.parse_constants()
    constant_entity_ids = parser.parse_constant_entity_ids()
    defaults, arities, defined = _template_tables(parser, producer)
    lambda_calls = _lambda_call_kinds(parser, producer, typedefs_qualified)
    return HeaderAstFields(
        functions=functions,
        variables=variables,
        types=types,
        enums=enums,
        typedefs=parser.parse_typedefs(),
        typedefs_qualified=typedefs_qualified,
        constants=constants,
        pack_index_constant_values=_pack_index_values(parser, producer, constants),
        resolved_literal_constants=_resolved_literal_constants(parser, producer),
        lambda_call_static=legacy_static_flags(lambda_calls),
        lambda_call_kinds=lambda_calls,
        enum_using_bindings=_enum_using_bindings(parser, producer),
        module_reexports=getattr(parser, "_abicheck_module_reexports", None),
        typedef_entity_ids=typedef_entity_ids,
        callable_alias_targets=(
            resolved_callable_alias_targets(root)
            if producer == "clang" and isinstance(root, dict)
            else {}
        ),
        record_alias_targets=(
            resolved_record_alias_targets(root)
            if producer == "clang"
            and isinstance(root, dict)
            and getattr(parser, "_is_cxx", False)
            else {}
        ),
        callable_alias_suffixes=getattr(
            parser, "parse_callable_alias_suffixes", dict
        )(),
        nested_callable_alias_signatures=(
            clang_nested_callable_alias_signatures(
                root, include_plain=getattr(parser, "_is_cxx", False)
            )
            if producer == "clang" and isinstance(root, dict)
            else getattr(parser, "parse_nested_callable_alias_signatures", dict)()
        ),
        typedef_abi_facts=parser.parse_typedef_abi_facts(),
        # Read by literal name: the parser-interface test finds every
        # attribute read off a parser by its string.
        function_export_lookups=_aligned(
            getattr(parser, "export_lookups", None), functions
        ),
        variable_export_lookups=_aligned(
            getattr(parser, "export_lookups", None), variables
        ),
        function_spelling_choices=_aligned(
            getattr(parser, "spelling_choices", None), functions
        ),
        variable_spelling_choices=_aligned(
            getattr(parser, "spelling_choices", None), variables
        ),
        function_dependencies=_aligned(
            getattr(parser, "function_dependencies", None), functions
        ),
        cxx_file_evidence=getattr(parser, "cxx_file_evidence", None),
        constant_entity_ids=constant_entity_ids,
        # Replaced before this private intermediate leaves this module.
        semantic_ir=SemanticIR(),
        cxx_concept_constraints=_concept_constraints(parser, producer),
        cxx_template_defaults=defaults,
        class_template_min_args=arities,
        class_template_defined=defined,
        std_reexports=_std_reexports(parser, producer),
        # What the parse could not read stays visible (ADR-063/064): its own
        # failed optional passes, and type spellings it left unresolved.
        extraction_provenance=provenance_with_limitations(
            None,
            [
                *parser_limitations(parser),
                unresolved_spelling_limitation(
                    functions, variables, types, typedefs_qualified
                )
                or "",
            ],
        ),
    )


def _normalize_header_ast_fields(
    fields: HeaderAstFields, *, producer: str
) -> SemanticIR:
    return normalize_header_ast(
        types=fields.types,
        enums=fields.enums,
        typedefs_qualified=fields.typedefs_qualified,
        typedef_entity_ids=fields.typedef_entity_ids,
        producer=producer,
        functions=fields.functions,
        variables=fields.variables,
        constants=fields.constants,
        constant_entity_ids=fields.constant_entity_ids,
        resolved_literal_constants=fields.resolved_literal_constants,
        callable_alias_suffixes=fields.callable_alias_suffixes,
        callable_alias_targets=fields.callable_alias_targets,
        record_alias_targets=fields.record_alias_targets,
        nested_callable_alias_signatures=fields.nested_callable_alias_signatures,
    )
