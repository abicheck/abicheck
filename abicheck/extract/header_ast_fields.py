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

"""Project a frontend's AST into header facts for observation and binding."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol, cast

from ..model import EnumType, Function, RecordType, Variable
from ..model.abi_fundamental import AbiFundamental
from ..model.fact import Fact
from ..model.header_observation import HeaderAstFields as HeaderAstFields
from ..model.identity import EntityId
from ..model.inline_reach import InlineReach
from ..model.lambda_call_kinds import legacy_static_flags
from ..model.semantic_ir import SemanticIR
from ..model.template_default_table import TemplateDefaults
from ..model.vocabulary import ScopeOrigin
from .declaration_provenance import _is_bare_system_dir, classify_origin
from .extraction_limitations import (
    parser_limitations,
    provenance_with_limitations,
    unresolved_spelling_limitation,
)
from .headers.castxml.clang_semantics import (
    castxml_concept_constraints,
    castxml_template_defaults,
    load_clang_semantics,
)
from .headers.clang.callable_alias_types import resolved_callable_alias_targets
from .headers.clang.concept_constraints import collect_cxx_concept_constraints
from .headers.clang.conditional_explicit import (
    conditional_explicit_entries,
    public_conditional_explicit,
)
from .headers.clang.deduction_guides import (
    deduction_guide_entries,
    public_deduction_guides,
)
from .headers.clang.inline_reach import collect_inline_reach
from .headers.clang.module_exports import stamp_module_exports
from .headers.clang.nested_callable_aliases import (
    clang_nested_callable_alias_signatures,
)
from .headers.clang.record_reexports import record_reexports
from .headers.clang.source_names import public_source_names, source_name_entries
from .headers.clang.template_default_entries import (
    public_class_template_arities,
    public_defined_class_templates,
    public_template_defaults,
    template_default_entries,
)
from .headers.clang.typedefs import resolved_record_alias_targets
from .headers.macro_constants import public_macro_constants
from .path_aliases import source_header_alias_segments
from .semantic_normalizer import normalize_header_ast

__all__ = ["AST_SCOPE_ATTRIBUTES", "HeaderAstFields", "PrenormalizedHeaderAst"]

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

    from .headers.clang.literal_constant_probe import VALUES_KEY

    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    if producer == "castxml" and isinstance(root, Element):
        if callable(reader := getattr(parser, "resolved_literal_constants", None)):
            return cast("dict[str, int | str | list[int]]", reader())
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
        if rows is None and callable(
            reader := getattr(parser, "native_lambda_aliases", None)
        ):
            rows = cast("dict[str, tuple[str, str]] | None", reader())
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
        if callable(reader := getattr(parser, "native_enum_using_rows", None)):
            native = reader()
            if native:
                rows = {**(rows or {}), **native}
    elif (
        producer == "clang"
        and isinstance(root, dict)
        and getattr(parser, "_is_cxx", False)
    ):
        rows = enum_using_rows(root, getattr(parser, "_specialization_context", None))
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
        defined = public_defined_class_templates(arities, headers, directories)
        normalize_defined = getattr(parser, "defined_class_templates", None)
        return (
            defaults,
            public_class_template_arities(arities, headers, directories),
            normalize_defined(defined) if normalize_defined is not None else defined,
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


def parser_castxml_source_contracts(parser: object) -> dict[str, str] | None:
    from xml.etree.ElementTree import Element

    reader = getattr(parser, "parse_castxml_source_contracts", None)
    native = cast("dict[str, str] | None", reader()) if callable(reader) else None
    if native is not None or not getattr(parser, "_have_public_set", False):
        return native
    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    if isinstance(root, Element):
        entries = load_clang_semantics(root).conditional_explicit
    elif isinstance(root, dict) and getattr(parser, "_is_cxx", False):
        entries = conditional_explicit_entries(root)
    else:
        return None
    return public_conditional_explicit(
        entries,
        getattr(parser, "_pub_header_segs", []),
        getattr(parser, "_pub_dir_segs", []),
    )


def parser_concept_constraints(parser: object, producer: str) -> dict[str, str] | None:
    """Public concepts and static assertions (``None``: not modelled). The clang
    parser reads it from its own AST; the castxml parser's XML root carries
    the entries its clang join read (``castxml/clang_semantics_join.py``)."""
    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)
    segs = getattr(parser, "_pub_header_segs", [])
    dirs = getattr(parser, "_pub_dir_segs", [])
    have_public_set = bool(getattr(parser, "_have_public_set", False))
    if producer == "castxml":
        constraints = castxml_concept_constraints(root, segs, dirs, have_public_set)
        if constraints is None and callable(
            reader := getattr(parser, "printed_constraints", None)
        ):
            return cast("dict[str, str] | None", reader())
        return constraints
    return collect_cxx_concept_constraints(root, segs, dirs, have_public_set)


def _deduction_guides(parser: object, producer: str) -> dict[str, str] | None:
    from xml.etree.ElementTree import Element

    root = getattr(parser, "_root", None)
    if producer == "castxml" and isinstance(root, Element):
        native_entries = getattr(parser, "deduction_guide_entries", None)
        entries = (
            native_entries()
            if native_entries is not None
            else load_clang_semantics(root).deduction_guides
        )
    elif producer == "clang" and isinstance(root, dict):
        entries = deduction_guide_entries(root)
    else:
        return None
    return public_deduction_guides(
        entries,
        getattr(parser, "_pub_header_segs", []),
        getattr(parser, "_pub_dir_segs", []),
        bool(getattr(parser, "_have_public_set", False)),
    )


def _source_names(parser: object, producer: str) -> dict[str, str] | None:
    from xml.etree.ElementTree import Element

    root = getattr(parser, "_root", None)
    if producer == "castxml" and isinstance(root, Element):
        entries = load_clang_semantics(root).source_names
    elif (
        producer == "clang"
        and isinstance(root, dict)
        and getattr(parser, "_is_cxx", False)
    ):
        entries = source_name_entries(root)
    else:
        return None
    return public_source_names(
        entries,
        getattr(parser, "_pub_header_segs", []),
        getattr(parser, "_pub_dir_segs", []),
        bool(getattr(parser, "_have_public_set", False)),
    )


class PrenormalizedHeaderAst:
    """Base of a header parser whose backend produced :class:`HeaderAstFields`
    directly (``extract/headers/gcc``), so :func:`parse_header_ast_fields`
    returns them instead of walking an AST. Lives here so the backend
    depends on this module, never the reverse."""

    normalized_fields: HeaderAstFields


def _record_reexports(parser: object, producer: str) -> dict[str, str] | None:
    root = getattr(parser, "_root", None)
    if (
        producer != "clang"
        or not isinstance(root, dict)
        or not getattr(parser, "_is_cxx", False)
        or not getattr(parser, "_have_public_set", False)
    ):
        return None
    headers = getattr(parser, "_pub_header_segs", [])
    directories = getattr(parser, "_pub_dir_segs", [])
    return (
        record_reexports(
            root,
            lambda file: (
                classify_origin(file, headers, directories, have_public_set=True)
                is ScopeOrigin.PUBLIC_HEADER
            ),
        )
        or None
    )


def _inline_reach(parser: object, producer: str) -> InlineReach | None:
    """Clang only: the castxml backend sees no function bodies, so its
    snapshot leaves the fact uncollected (``None``), never empty."""
    root = getattr(parser, "_root", None)
    if (
        producer != "clang"
        or not isinstance(root, dict)
        or not getattr(parser, "_is_cxx", False)
        or not getattr(parser, "_have_public_set", False)
    ):
        return None
    headers = getattr(parser, "_pub_header_segs", [])
    directories = getattr(parser, "_pub_dir_segs", [])

    # The library's own tree: a public header's directory or a public
    # directory. A sibling there is the library's even under /usr/include,
    # but a header installed flat in a bare system directory
    # (``/usr/include/api.h``) does not make that directory the library's.
    own_roots = [
        segs[:-1]
        for segs in headers
        if len(segs) > 1 and not _is_bare_system_dir(tuple(segs[:-1]))
    ] + list(directories)

    def origin(file: str) -> ScopeOrigin:
        return classify_origin(file, headers, directories, have_public_set=True)

    def is_dependency(file: str) -> bool:
        return origin(file) is ScopeOrigin.SYSTEM_HEADER and not any(
            alias[: len(root)] == root
            for alias in source_header_alias_segments(file)
            for root in own_roots
        )

    try:
        return collect_inline_reach(
            root, lambda file: origin(file) is ScopeOrigin.PUBLIC_HEADER, is_dependency
        )
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        # A failed collection is an explicit partial fact, never an empty
        # complete one, and never aborts the header parse it rides on.
        return InlineReach(unresolved=(f"<inline-reach collection failed: {exc!r}>",))


def _castxml_witnessed_base_members(
    root: object, producer: str, public_templates: dict[str, bool] | None
) -> dict[str, tuple[str, ...]] | None:
    from xml.etree.ElementTree import Element

    from .headers.castxml.clang_semantics import load_clang_semantics

    if producer != "castxml" or not isinstance(root, Element) or not public_templates:
        return None
    rows = load_clang_semantics(root).witnessed_base_members or {}
    return {
        owner: names for owner, names in rows.items() if public_templates.get(owner)
    } or None


def read_header_ast(parser: _HeaderAstParser, producer: str) -> HeaderAstFields:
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
        public_record_reexports=_record_reexports(parser, producer),
        castxml_source_contracts=parser_castxml_source_contracts(parser),
        public_macro_constants=public_macro_constants(parser, producer),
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
        cxx_concept_constraints=parser_concept_constraints(parser, producer),
        cxx_deduction_guides=_deduction_guides(parser, producer),
        cxx_source_names=_source_names(parser, producer),
        cxx_template_defaults=defaults,
        class_template_min_args=arities,
        class_template_defined=defined,
        cxx_witnessed_base_members=_castxml_witnessed_base_members(
            root, producer, defined
        ),
        std_reexports=_std_reexports(parser, producer),
        cxx_inline_reach=_inline_reach(parser, producer),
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
