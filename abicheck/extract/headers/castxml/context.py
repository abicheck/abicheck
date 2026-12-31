# Copyright 2026 Nikolay Petrov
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

"""Shared parser state for the castxml header-AST backend (ADR-061 D9).

Owns exactly the state every castxml entity-parsing module needs to resolve
a node without re-deriving it: the id-to-element map built by one pass over
the XML root, the exported-symbol sets and public-header scoping
visibility/provenance decisions depend on, the tag-grouped element lists
that let each ``parse_*`` entry point iterate only its own node kind, and
the memoization caches the type-resolution helpers in this package share.

This module does not parse a function, record, enum, or template itself —
that is each entity module's job (``enums.py``, ``functions.py``, and
``records.py``; castxml has no separate template-entity module — see
``abicheck/extract/headers/castxml/dumper.py``'s module docstring for why). An entity
module receives a :class:`CastxmlParserContext` instance
explicitly rather than reading instance state off a monolithic parser
class, per D9's "entity modules parse one class of node using shared
context" — they do not independently open input, resolve global
configuration, or create policy findings.

Canonical entry point: construct a :class:`CastxmlParserContext` and call
:meth:`CastxmlParserContext.build_id_map` once, before any entity module
reads it. ``abicheck.extract.headers.castxml.dumper._CastxmlParser`` is this context's one
production caller today; it holds the state below as ``self._ctx`` and
exposes only the fields its own still-unmigrated methods read as read-only
properties. Anything else reads the context directly (``parser._ctx``).
"""

from __future__ import annotations

import json
from typing import NamedTuple
from xml.etree.ElementTree import Element

from ....model.abi_fundamental import FundamentalEncoding
from ....model.header_spelling import SpellingChoice
from ....model.header_surface_inputs import (
    CxxFileEvidence,
    ExportLookup,
    ExportTable,
    SpellingLookup,
)
from ...declaration_provenance import build_public_set
from .clang_semantics import CastxmlClangSemantics, load_clang_semantics
from .hidden_declarations import read_hidden_declarations
from .preprocessed_text import PreprocessedText, read_preprocessed_text
from .typedef_attributes import typedef_attributes
from .typedef_named_tags import name_typedef_owned_records

PACK_CALLBACK_RETURNS_ATTR = "abicheck-pack-callback-returns"


def _pack_callback_returns(root: Element) -> dict[str, str]:
    try:
        rows = json.loads(root.get(PACK_CALLBACK_RETURNS_ATTR, "{}"))
    except ValueError:
        return {}
    if not isinstance(rows, dict):
        return {}
    return {name: value for name, value in rows.items() if isinstance(value, str)}


# castxml tags that represent a callable (free function, method, special
# member, or operator).
FUNCTION_TAGS: tuple[str, ...] = (
    "Function",
    "Method",
    "Constructor",
    "Destructor",
    "Converter",
    "OperatorFunction",
    "OperatorMethod",
)

# CastXML uses separate elements for conversions and overloaded operators.
# Keep vtable indexing and override applicability on the same member kinds.
VIRTUAL_CAPABLE_TAGS = ("Method", "Destructor", "Converter", "OperatorMethod")


class HandedOutScope(NamedTuple):
    """What the members of one class a caller, or a friend, may use refer to."""

    #: The classes among them.
    records: tuple[Element, ...]
    #: Ids of the types the others are made of.
    mentioned: frozenset[str]
    #: Names of the template instances among those, one per line.
    instances: str


class CastxmlParserContext:
    """Mutable state shared across every castxml entity-parsing module."""

    def __init__(
        self,
        root: Element,
        exported_dynamic: set[str],
        exported_static: set[str],
        public_header_paths: list[str] | None = None,
        public_dir_paths: list[str] | None = None,
        no_binary_evidence: bool = False,
        is_cxx: bool = False,
    ) -> None:
        self.root = root
        self.is_cxx = is_cxx
        self.exports = ExportTable.of(
            exported_dynamic, exported_static, no_binary_evidence=no_binary_evidence
        )
        #: ``id(declaration) -> ExportLookup`` for every function and variable
        #: this parse produced: what ``bind()`` re-applies to another table.
        self.export_lookups: dict[int, ExportLookup] = {}
        self.last_export_lookup: ExportLookup | None = None
        self.last_spelling_choice: SpellingChoice | None = None
        # Public-header surface used to scope constant extraction
        # (parse_constants). Seeded from the parsed headers (-H/--header) plus
        # any explicit public-header inputs, and matched with the same
        # provenance segment logic used elsewhere — so constants reached via
        # an umbrella header or a public include dir are kept, while
        # transitively-included system/private-header constants are excluded.
        # Empty → constant extraction is skipped (provenance is opt-in).
        (self.pub_header_segs, self.pub_dir_segs, self.have_public_set) = (
            build_public_set(public_header_paths, public_dir_paths)
        )
        self.id_map: dict[str, Element] = {}
        #: Vector ``Unimplemented`` node id -> clang-derived spelling
        #: (``vector_spellings``); empty when no vector node was resolved.
        self.vector_spellings: dict[str, str] = {}
        self.native_pack_index_types = False
        self.pack_callback_returns = _pack_callback_returns(root)
        #: Schema v69: whether a plain ``char`` is unsigned under the compiler
        #: the header parse used (``abi_fundamental.probe_plain_char_unsigned``);
        #: None when unprobed, which leaves every plain ``char`` without a fact.
        self.plain_char_unsigned: bool | None = None
        self.sysv_long_double_encoding: FundamentalEncoding | None = None
        #: ``FunctionType`` node id -> calling-convention name clang spells on
        #: the declaration reaching it (``ms_abi``); castxml drops it from the
        #: XML (``function_type_cc``). Empty when no convention was joined.
        self.function_type_cc: dict[str, str] = {}
        #: ``noexcept`` and C++20 constraint facts read from the clang AST of
        #: the same header (``clang_semantics_join``); empty when not joined.
        self.clang_semantics: CastxmlClangSemantics = load_clang_semantics(root)
        self.virtual_methods_by_class: dict[str, list[Element]] = {}
        self.source_lines_cache: dict[str, list[str]] = {}
        #: ``_beside_a_public_header`` per header, and the public directories
        #: it reads (with the list they came from, so a new list recomputes).
        self.beside_public_cache: dict[str, bool] = {}
        self.owned_dirs: tuple[object, list[tuple[str, ...]]] | None = None
        #: Whether a member hands out each private nested class (``location``).
        self.handed_out_cache: dict[str, bool] = {}
        self.handed_out_scopes: dict[str, HandedOutScope] = {}
        #: Preprocessed declaration text and the target's default calling
        #: convention (``preprocessed_text``); ``None`` when the document
        #: carries none.
        self.preprocessed: PreprocessedText | None = read_preprocessed_text(root)
        #: ``Typedef`` id -> what kind of attribute its statement spells;
        #: ``None`` when no preprocess run recorded it.
        self.typedef_attributes: dict[str, str] | None = typedef_attributes(root)
        #: ``{guard macro: names}`` the parse's preprocessing excluded
        #: (``hidden_declarations``); ``None`` when the document has no scan.
        self.preprocessor_hidden = read_hidden_declarations(root)
        #: ``record_traits.trivially_copyable`` memo, keyed by element id.
        self.trivially_copyable_cache: dict[str, bool | None] = {}
        #: ``record_traits.standard_layout`` memo, keyed by element id.
        self.standard_layout_cache: dict[str, bool | None] = {}
        # Itanium POD-for-layout and data size (dsize) per record id, and the
        # macro names that spell [[no_unique_address]] (data_size.py).
        self.pod_for_layout_cache: dict[str, bool | None] = {}
        self.data_size_cache: dict[str, int | None] = {}
        #: (query, record id, depth) -> tri-state hierarchy flag (data_size.py).
        self.layout_flag_cache: dict[tuple[str, str, int], bool | None] = {}
        self.nua_spellings: frozenset[str] | None = None
        self.is_cxx_document: bool | None = None
        #: File ids that are provably C++ headers (``cxx_header_evidence``).
        self.cxx_only_files: frozenset[str] | None = None
        self.cxx_file_evidence: CxxFileEvidence | None = None
        # ADR-097 step 3: id(declaration) -> the extern-"C" spelling choice
        # (both outcomes), so bind() can pick one without the AST.
        self.spelling_choices: dict[int, SpellingChoice] = {}
        #: id(function) -> whether it is a dependency declaration, for the
        #: functions a re-spelling could group (the collapse ``bind()`` redoes).
        self.function_dependencies: dict[int, bool] = {}
        #: header -> {linker name: name} of the functions the parse did not build,
        #: because dependency scoping drops them (``dependency_skip``).
        self.skipped_functions: dict[str, dict[str, str]] = {}
        self.skipped_spellings: list[tuple[str, SpellingLookup]] = []
        #: Whether the parse targeted the Itanium C++ ABI (from its manglings).
        self.itanium_abi_target: bool | None = None
        #: The ``-dumpmachine`` triple of the compiler castxml parsed as
        #: (``abi_fundamental.probe_target_triple``); ``None``: not recorded.
        self.target_triple: str | None = None
        # Per-file index / per-directory file list for
        # ``out_of_line_inline.declared_inline_out_of_line``.
        self.out_of_line_inline_index: dict[str, dict[tuple[str, str], set[int]]] = {}
        self.files_by_directory: dict[str, list[str]] | None = None
        # Tag-grouped elements populated by the single pass in build_id_map()
        # below, so parse_functions()/parse_types()/etc. don't each re-scan
        # every top-level element themselves.
        self.function_els: list[Element] = []
        self.variable_els: list[Element] = []
        self.record_els: list[Element] = []
        self.enum_els: list[Element] = []
        self.typedef_els: list[Element] = []
        # Per-id memoization for the recursive type-graph resolvers in
        # ``type_resolution.py``; safe since the XML tree is immutable for
        # this context's lifetime.
        self.type_name_cache: dict[str, str] = {}
        self.pointer_depth_cache: dict[str, int] = {}
        self.type_identity_cache: dict[str, tuple[str, ...]] = {}
        # method element id -> canonical vtable-slot key, resolved through any
        # `overrides` chain. Populated lazily by ``collect_virtual_methods``
        # (still in ``dumper_castxml.py``); see its docstring for why this is
        # needed alongside vtable_index.
        self.vtable_slot_root: dict[str, int | str] = {}
        # method element id -> any ADDITIONAL slot keys beyond the primary one
        # in vtable_slot_root, for a method that itself overrides more than
        # one base slot (non-virtual multiple inheritance). A further-derived
        # override referencing this id by `overrides` must propagate to every
        # one of these, not just the primary -- see collect_virtual_methods.
        self.vtable_slot_extra_roots: dict[str, list[int | str]] = {}

    @property
    def has_pack_index_types(self) -> bool:
        return self.native_pack_index_types or bool(self.vector_spellings)

    def build_id_map(self) -> None:
        """Build the id map, the virtual-method index, and the tag-grouped
        element lists ``parse_functions()``/``parse_types()``/etc. use.

        A declaration local to a function body is left out of every grouped
        list (it stays in ``id_map``, so a signature naming it still
        resolves). castxml emits one whenever an emitted signature refers to
        it -- a deduced ``auto`` return type that is a local alias, enum or
        class (``inline auto f() { struct V {int x;}; return V{}; }``) -- and
        its ``context`` is the function. It has no linkage and cannot be
        named outside that body, and the clang backend never emits one (its
        walk stops at a function). Grouping it would give it a namespace-
        level identity (``scope_path`` has no function segment to offer),
        colliding with a real ``q::V`` and disagreeing with ``SemanticIR``,
        which rejects the whole dump.
        """
        self.native_pack_index_types = self.root.find("PackIndexingType") is not None
        for el in self.root:
            eid = el.get("id")
            if eid:
                self.id_map[eid] = el
        local: dict[str, bool] = {}
        groups = self._groups_by_tag()
        for el in self.root:
            if self._is_function_local(el, local):
                continue
            self._group(el, groups)
        name_typedef_owned_records(self.typedef_els, self.id_map)

    def _group(self, el: Element, groups: dict[str, list[Element]]) -> None:
        """Add *el* to the virtual-method index and its tag's grouped list."""
        tag = el.tag
        if tag in VIRTUAL_CAPABLE_TAGS and el.get("virtual") == "1":
            ctx = el.get("context")
            if ctx:
                self.virtual_methods_by_class.setdefault(ctx, []).append(el)
        group = groups.get(tag)
        if group is not None:
            group.append(el)

    def _groups_by_tag(self) -> dict[str, list[Element]]:
        groups = {tag: self.function_els for tag in FUNCTION_TAGS}
        groups.update(
            Variable=self.variable_els,
            Struct=self.record_els,
            Class=self.record_els,
            Union=self.record_els,
            Enumeration=self.enum_els,
            Typedef=self.typedef_els,
        )
        return groups

    def _is_function_local(self, el: Element, memo: dict[str, bool]) -> bool:
        """Whether *el*'s ``context`` chain reaches a function-like element.

        Memoized per context id, so the whole pass stays linear in the
        document size. A cycle (malformed input) answers ``False``: that is
        the pre-existing behaviour, and :func:`.scope.scope_path` guards the
        same chain the same way.
        """
        chain: list[str] = []
        on_chain: set[str] = set()
        ctx_id = el.get("context", "") or ""
        answer = False
        while ctx_id:
            if ctx_id in memo:
                answer = memo[ctx_id]
                break
            if ctx_id in on_chain:
                break
            parent = self.id_map.get(ctx_id)
            if parent is None:
                break
            chain.append(ctx_id)
            on_chain.add(ctx_id)
            if parent.tag in FUNCTION_TAGS:
                answer = True
                break
            ctx_id = parent.get("context", "") or ""
        for visited in chain:
            memo[visited] = answer
        return answer

    def resolve(self, id_: str) -> Element | None:
        return self.id_map.get(id_)


def member_elements(ctx: CastxmlParserContext, el: Element) -> list[Element]:
    """The resolved elements of *el*'s ``members`` id list, skipping ids the
    id map does not hold."""
    found = (ctx.id_map.get(mid) for mid in el.get("members", "").split())
    return [m for m in found if m is not None]
