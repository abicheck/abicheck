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

"""``observe()`` / ``bind()``: the header surface and its per-binary binding
(ADR-097 D1).

``observe()`` records what a header set declares under one compile
configuration and parse class, with no export table. ``bind()`` decides,
for one binary, which of those declarations it exports and under which
spelling.

Migration step 1 (ADR-097 "Migration"): ``bind()`` is still an identity
over today's parse. The surface wraps the neutral parse, and binding re-runs
the export-bound legacy parser on the same AST. Later steps move each
export-dependent decision out of the parsers and into named rules here,
under the equivalence harness in ``tests/test_header_surface_equivalence.py``.

A backend opts in by attaching a :class:`HeaderRebinding` to its parser as
``_abicheck_rebinding``: the export table the parser was built with and a
factory that builds the same parser, over the same AST, for another table.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from ..model.header_surface_inputs import (
    NO_EXPORTS,
    CxxAbiTarget,
    ExportTable,
    ParseClass,
)
from ..storage.code_identity import abicheck_code_fingerprint
from ..storage.header_ast_cache import ast_acquisition_active, run_ast_acquisition
from ..storage.header_observation_cache import load_or_observe
from ..storage.tu_parse_store import content_key
from . import cache_dep_manifest
from .dependency_exclusion import active_dependency_roots
from .header_ast_fields import (
    AST_SCOPE_ATTRIBUTES,
    HeaderAstFields,
    PrenormalizedHeaderAst,
    _HeaderAstParser,
    _normalize_header_ast_fields,
    _parse_header_ast_legacy,
)
from .header_parse_class import parse_class_of as parse_class_of

REBINDING_ATTRIBUTE = "_abicheck_rebinding"


@dataclass(frozen=True, eq=False)
class HeaderRebinding:
    """How a parser re-reads its own AST under another export table.

    ``factory`` builds the parser over the same AST for *exports*.
    ``template`` is the parser this rebinding is attached to: the state a
    backend stamped onto it after construction (probe results, toolchain
    metadata, recorded limitations) does not depend on exports, so a
    rebuilt parser carries it over: every attribute the constructor does not
    set, plus the ``carried`` ones it sets and the backend then replaces.
    """

    exports: ExportTable
    factory: Callable[[ExportTable], Any]
    template: Any
    #: Attributes the constructor initializes and the backend overwrites
    #: afterwards with export-independent probe results.
    carried: tuple[str, ...] = ()
    #: The backend records all inputs for AST-free binding.
    binds_surface: bool = False
    observation_key: str | None = None
    effective_abi: CxxAbiTarget | None = None
    observation_exports: ExportTable = NO_EXPORTS

    def rebind(self, exports: ExportTable) -> Any:
        parser = self.factory(exports)
        own = vars(parser)
        for name, value in vars(self.template).items():
            if name == REBINDING_ATTRIBUTE:
                continue
            if name not in own or name in self.carried:
                setattr(parser, name, value)
        return parser

    def neutral(self) -> Any:
        return self.rebind(self.observation_exports)


@dataclass(frozen=True, eq=False)
class HeaderSurface:
    """What one header set declares, before any binary is consulted.

    ``fields`` is the neutral observation. ``_rebinding`` is the step-1
    seam that ``bind()`` re-parses through; it disappears once every
    binding rule lives in ``bind()`` (ADR-097 step 7).
    """

    producer: str
    parse_class: ParseClass
    fields: HeaderAstFields
    _rebinding: HeaderRebinding


def attach_rebinding(parser: object, rebinding: HeaderRebinding) -> None:
    # Spelled literally: the parser-interface test finds stamped attributes
    # by their string name.
    setattr(parser, "_abicheck_rebinding", rebinding)


def rebinding_of(parser: object) -> HeaderRebinding | None:
    rebinding = getattr(parser, REBINDING_ATTRIBUTE, None)
    return rebinding if isinstance(rebinding, HeaderRebinding) else None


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


def _observe(parser: object, *, producer: str, publish: bool) -> HeaderSurface:
    rebinding = rebinding_of(parser)
    if rebinding is None:
        raise TypeError(
            f"{type(parser).__name__} has no {REBINDING_ATTRIBUTE}; "
            "its backend does not support observe()/bind()"
        )
    parse_class = parse_class_of(parser, producer, rebinding.exports)
    if rebinding.effective_abi is not None:
        parse_class = replace(parse_class, cxx_abi=rebinding.effective_abi)
    root = getattr(parser, AST_SCOPE_ATTRIBUTES[0], None)

    def read_fields() -> HeaderAstFields:
        return _normalized(rebinding.neutral(), producer)

    scope = (
        parse_class,
        *(tuple(getattr(parser, a, ())) for a in AST_SCOPE_ATTRIBUTES[1:]),
        getattr(parser, "_target_triple", None),
        active_dependency_roots()
        if rebinding.observation_exports.no_binary_evidence
        else None,
    )
    if rebinding.observation_key is not None:
        key = content_key(
            (rebinding.observation_key, repr(scope), abicheck_code_fingerprint())
        )
        fields = run_ast_acquisition(
            f"{producer}-persistent-surface",
            key,
            lambda: load_or_observe(key, read_fields, publish=publish),
        )
    elif root is not None:
        # Carried probe tables can contain Python object IDs. They distinguish
        # local results but are meaningless in a persistent key.
        key = repr(
            (
                id(root),
                scope,
                tuple(getattr(parser, name) for name in rebinding.carried),
            )
        )
        fields = run_ast_acquisition(
            f"{producer}-surface", key, read_fields, group=root
        )
    else:
        fields = read_fields()
    return HeaderSurface(producer, parse_class, fields, rebinding)


def bind(
    surface: HeaderSurface,
    exports: ExportTable,
    *,
    shared_ir: bool = False,
) -> HeaderAstFields:
    """*surface* as the binary with *exports* sees it."""
    if surface._rebinding.binds_surface:
        fields = surface.fields
        # Snapshot consumers may annotate the legacy model instances in place.
        # Keep those mutations out of the observation borrowed by other members.
        member = deepcopy(fields, {id(fields.semantic_ir): fields.semantic_ir})
        if exports == NO_EXPORTS:
            return member
        return _rebind_fields(
            member, exports, surface.producer, normalize=not shared_ir, owned=True
        )
    if exports == NO_EXPORTS:
        return surface.fields
    return _normalized(surface._rebinding.rebind(exports), surface.producer)


def parse_header_ast_fields(
    parser: _HeaderAstParser, *, producer: str
) -> HeaderAstFields:
    """Produce the header facts for the consumer's export table."""
    if isinstance(parser, PrenormalizedHeaderAst):
        return parser.normalized_fields
    rebinding = rebinding_of(parser)
    shared = ast_acquisition_active()
    if rebinding is not None and rebinding.binds_surface:
        # A release can amortize publication across its members. A standalone
        # dump can consume that cache and already has a whole-snapshot cache.
        surface = _observe(parser, producer=producer, publish=shared)
        if shared:
            return bind(surface, rebinding.exports, shared_ir=True)
        # Outside an acquisition scope the observation is freshly built or
        # read from disk. Its mutable declarations can become this member's.
        fields = surface.fields
        if rebinding.exports == NO_EXPORTS:
            return fields
        return _rebind_fields(
            fields, rebinding.exports, producer, normalize=False, owned=True
        )
    legacy = _parse_header_ast_legacy(parser, producer)
    if shared and rebinding is not None:
        semantic_ir = observe(parser, producer=producer).fields.semantic_ir
    else:
        semantic_ir = _normalize_header_ast_fields(legacy, producer=producer)
    return replace(legacy, semantic_ir=semantic_ir)


def _normalized(parser: Any, producer: str) -> HeaderAstFields:
    """The parse with its own ``SemanticIR``: the legacy intermediate's
    placeholder never leaves ``extract/``."""
    fields = _parse_header_ast_legacy(parser, producer)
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
