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

"""Read one header surface and bind it independently for each binary (ADR-097)."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from ..model.header_observation import HeaderSurface
from ..model.header_surface_inputs import (
    NO_EXPORTS,
    CxxAbiTarget,
    ExportTable,
)
from ..storage.ast_size_observer import sole_observer
from ..storage.code_identity import abicheck_code_fingerprint
from ..storage.header_ast_cache import ast_acquisition_active, run_ast_acquisition
from ..storage.header_observation_cache import load_or_observe
from ..storage.persistent_cache import later_reader_possible
from ..storage.tu_parse_store import content_key
from . import cache_dep_manifest
from .header_ast_fields import (
    AST_SCOPE_ATTRIBUTES,
    HeaderAstFields,
    PrenormalizedHeaderAst,
    _HeaderAstParser,
    _normalize_header_ast_fields,
    read_header_ast,
)
from .header_parse_class import parse_class_of as parse_class_of
from .headers.clang.tree_index import tree_index_scope


@dataclass(frozen=True)
class HeaderObservationSource:
    """The inputs to observing the AST and binding it for this dump."""

    exports: ExportTable
    observation_key: str | None = None
    effective_abi: CxxAbiTarget = CxxAbiTarget.NONE
    dependency_scope: tuple[str, ...] | None = None
    #: Optional compiler evidence that is only needed for a fresh observation.
    prepare: Callable[[], None] | None = None


def attach_observation_source(parser: object, source: HeaderObservationSource) -> None:
    setattr(parser, "_abicheck_observation_source", source)


def observation_source(parser: object) -> HeaderObservationSource | None:
    source = getattr(parser, "_abicheck_observation_source", None)
    return source if isinstance(source, HeaderObservationSource) else None


def observation_input_key(
    ast_key: str, manifest: cache_dep_manifest.DepManifest | None, *extra_inputs: str
) -> str | None:
    """A stable AST key and the dependency state it actually read."""
    if manifest is None or not cache_dep_manifest.verify(manifest):
        return None
    return content_key((ast_key, manifest.to_json().decode(), *extra_inputs))


def observe(parser: object, *, producer: str) -> HeaderSurface:
    """The header surface behind *parser*'s AST, parsed with no exports."""
    return _observe(parser, producer=producer, publish=True)


def _observe(
    parser: object, *, producer: str, publish: bool, retain: bool = True
) -> HeaderSurface:
    source = observation_source(parser)
    if source is None:
        raise TypeError(f"{type(parser).__name__} cannot observe a header surface")
    parse_class = parse_class_of(
        parser, producer, source.exports, abi=source.effective_abi
    )
    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)

    def read_fields() -> HeaderAstFields:
        if source.prepare is not None:
            source.prepare()
        return _normalized(parser, producer)

    def read_cached_fields(key: str) -> HeaderAstFields:
        with cache_dep_manifest.recording() as supplementary:
            return load_or_observe(
                key,
                read_fields,
                publish=publish,
                cacheable=lambda: supplementary.manifest() is not None,
            )

    scope = repr(
        (
            parse_class,
            *(tuple(getattr(parser, a, ())) for a in AST_SCOPE_ATTRIBUTES[1:]),
            getattr(parser, "_target_triple", None),
            source.dependency_scope,
        )
    )
    if source.observation_key is not None:
        key = content_key((source.observation_key, scope, abicheck_code_fingerprint()))
        if not retain:
            return HeaderSurface(producer, parse_class, read_cached_fields(key))
        fields = run_ast_acquisition(
            f"{producer}-persistent-surface",
            key,
            lambda: read_cached_fields(key),
            witness=cache_dep_manifest.witnessed,
        )
    elif not retain:
        fields = read_fields()
    elif root is not None:
        key = repr((id(root), scope))
        fields = run_ast_acquisition(
            f"{producer}-surface",
            key,
            read_fields,
            group=root,
            witness=cache_dep_manifest.witnessed,
        )
    else:
        fields = read_fields()
    return HeaderSurface(producer, parse_class, fields)


def bind(
    surface: HeaderSurface,
    exports: ExportTable,
    *,
    shared_ir: bool = False,
) -> HeaderAstFields:
    """*surface* as the binary with *exports* sees it."""
    fields = surface.fields
    # Snapshot consumers may annotate the legacy model instances in place.
    # Keep those mutations out of the observation borrowed by other members.
    member = deepcopy(fields, {id(fields.semantic_ir): fields.semantic_ir})
    if exports == NO_EXPORTS:
        return member
    return _rebind_fields(
        member, exports, surface.producer, normalize=not shared_ir, owned=True
    )


def parse_header_ast_fields(
    parser: _HeaderAstParser, *, producer: str
) -> HeaderAstFields:
    """Produce the header facts for the consumer's export table."""
    if isinstance(parser, PrenormalizedHeaderAst):
        return parser.normalized_fields
    source = observation_source(parser)
    if source is None:
        return _normalized(parser, producer)
    shared = ast_acquisition_active()
    if shared and sole_observer():
        # Published for another binary with these headers, if one can follow.
        # Read past the request's table, so its declarations are ours.
        surface = _observe(
            parser, producer=producer, publish=later_reader_possible(), retain=False
        )
        if source.exports == NO_EXPORTS:
            return surface.fields
        return _rebind_fields(
            surface.fields, source.exports, producer, normalize=False, owned=True
        )
    # A release can amortize publication across its members. A standalone
    # dump can consume that cache and already has a whole-snapshot cache.
    surface = _observe(
        parser, producer=producer, publish=shared and later_reader_possible()
    )
    if shared:
        return bind(surface, source.exports, shared_ir=True)
    # Outside an acquisition scope the observation is freshly built or
    # read from disk. Its mutable declarations can become this member's.
    fields = surface.fields
    if source.exports == NO_EXPORTS:
        return fields
    return _rebind_fields(fields, source.exports, producer, normalize=False, owned=True)


def _normalized(parser: Any, producer: str) -> HeaderAstFields:
    """Read header declarations and their normalized semantic IR."""
    with tree_index_scope():
        fields = read_header_ast(parser, producer)
    return replace(
        fields, semantic_ir=_normalize_header_ast_fields(fields, producer=producer)
    )


def rebind_fields(
    fields: HeaderAstFields,
    exports: ExportTable,
    producer: str,
    *,
    normalize: bool = True,
) -> HeaderAstFields:
    """*fields* re-bound to *exports* without touching the AST (ADR-097 D1).

    Two rules, in order:

    - "B", spelling: each recorded extern-"C" choice is made for *exports*
      (``bind_spelling``) and the declaration takes that outcome's
      spelling-dependent fields;
    - "A", annotation: each recorded export lookup, with its linker spelling
      as just chosen, re-decides ``visibility`` and the export and contract
      facts (``bind_export``).
    """
    return _rebind_fields(fields, exports, producer, normalize=normalize, owned=False)


def _rebind_fields(
    fields: HeaderAstFields,
    exports: ExportTable,
    producer: str,
    *,
    normalize: bool,
    owned: bool,
) -> HeaderAstFields:
    from .header_binding import bind_export, bind_spelling, exported_cxx_files

    cxx_files = (
        exported_cxx_files(fields.cxx_file_evidence, exports)
        if fields.cxx_file_evidence is not None
        else frozenset()
    )
    identity_changed = False

    def rebound(
        declarations: tuple[Any, ...],
        lookups: tuple[Any, ...],
        choices: tuple[Any, ...],
    ) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
        nonlocal identity_changed
        out = []
        rebound_lookups = list(lookups)
        for index, declaration in enumerate(declarations):
            choice = choices[index] if index < len(choices) else None
            lookup = lookups[index] if index < len(lookups) else None
            if choice is not None:
                spelling = choice.pick(bind_spelling(choice.lookup, exports, cxx_files))
                identity_changed |= spelling.entity_id != declaration.entity_id
                declaration = spelling.apply(declaration)
                if lookup is not None:
                    lookup = replace(lookup, linker_spelling=spelling.mangled)
                    rebound_lookups[index] = lookup
            if lookup is not None:
                bound = bind_export(lookup, exports)
                # The producer that recorded the facts: castxml's restored
                # deleted comparisons are clang-produced.
                recorded = getattr(declaration.binary_exported_fact, "producer", None)
                facts = bound.surface_facts(recorded or producer)
                if owned:
                    declaration.visibility = bound.visibility
                    declaration.in_public_contract_fact = facts[
                        "in_public_contract_fact"
                    ]
                    declaration.binary_exported_fact = facts["binary_exported_fact"]
                else:
                    declaration = replace(
                        declaration,
                        visibility=bound.visibility,
                        in_public_contract_fact=facts["in_public_contract_fact"],
                        binary_exported_fact=facts["binary_exported_fact"],
                    )
            out.append(declaration)
        return tuple(out), tuple(rebound_lookups)

    functions, function_lookups = rebound(
        fields.functions,
        fields.function_export_lookups,
        fields.function_spelling_choices,
    )
    variables, variable_lookups = rebound(
        fields.variables,
        fields.variable_export_lookups,
        fields.variable_spelling_choices,
    )
    out = replace(
        fields,
        functions=functions,
        function_export_lookups=function_lookups,
        variables=variables,
        variable_export_lookups=variable_lookups,
        skipped_dependency_functions=_respelled_skipped(fields, exports, cxx_files),
    )
    collapsed = _collapse_respelled_duplicates(out)
    # Visibility and export annotations are absent from SemanticIR. Its
    # occurrence identities and membership must still match the bound fields.
    if not normalize and not identity_changed and collapsed is out:
        return out
    return replace(
        collapsed,
        semantic_ir=_normalize_header_ast_fields(collapsed, producer=producer),
    )


def _respelled_skipped(
    fields: HeaderAstFields, exports: ExportTable, cxx_files: frozenset[str]
) -> dict[str, dict[str, str]] | None:
    """The functions left out, under the linker names *exports* gives them."""
    from .header_binding import bind_spelling

    skipped = fields.skipped_dependency_functions
    if not skipped or not fields.skipped_spelling_lookups:
        return skipped
    out = {header: dict(names) for header, names in skipped.items()}
    for header, lookup in fields.skipped_spelling_lookups:
        names = out[header]
        # An earlier binding may have chosen the other spelling.
        if names.pop(lookup.guessed, None) is None:
            names.pop(lookup.bare_name, None)
        bare = bind_spelling(lookup, exports, cxx_files)
        names[lookup.bare_name if bare else lookup.guessed] = lookup.bare_name
    return out


def _collapse_respelled_duplicates(fields: HeaderAstFields) -> HeaderAstFields:
    """The parse's benign-duplicate collapse, repeated under the chosen
    spellings: two dependency overloads that both took one bare spelling are
    one entity, as the export-bound parse records them."""
    from .headers.castxml.duplicate_declarations import benign_duplicate_drops

    dependencies = fields.function_dependencies
    if not dependencies:
        return fields
    drop = benign_duplicate_drops(fields.functions, lambda i: bool(dependencies[i]))
    if not drop:
        return fields

    def kept(values: tuple[Any, ...]) -> tuple[Any, ...]:
        return tuple(v for i, v in enumerate(values) if i not in drop)

    return replace(
        fields,
        functions=kept(fields.functions),
        function_export_lookups=kept(fields.function_export_lookups),
        function_spelling_choices=kept(fields.function_spelling_choices),
        function_dependencies=kept(dependencies),
    )
