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

"""castxml XML → ABI model parser.

Split from ``dumper.py`` to keep that module under the AI-readiness file-size
soft cap. Re-exported from ``abicheck.dumper`` so existing imports of
``_CastxmlParser``, ``_parse_vtable_index``, and ``_vt_sort_key`` from
``abicheck.dumper`` keep working.

The vtable-index, mangled-name, and synthetic-key helpers now live in
``abicheck.extract.headers.castxml.names`` (ADR-061 Phase 5 item 1) and are
re-exported here so every existing import of them from this module keeps
working unchanged. Parser state (the id map, tag-grouped element lists, and
memoization caches) now lives on a shared ``CastxmlParserContext``
(``extract.headers.castxml.context``), with location resolution
(``location.py``), the type-graph walk (``type_resolution.py``), and enum
parsing (``enums.py``) built on top of it as free functions taking that
context explicitly. Function-entity parsing (``functions.py``) is the
second entity module built the same way; ``qualified_name``/
``decl_is_public``/``visibility``/``access_level`` moved into
``location.py`` rather than ``functions.py`` since typedef/variable/
constant parsing (still here) reads them too. Record-entity parsing
(``records.py``), including the vtable/RTTI layout walk, is the third
entity module split out the same way -- ``ctx.vtable_slot_root``/
``ctx.vtable_slot_extra_roots`` already lived on the shared context (put
there during the ``functions.py`` slice, since clang's analogous
``RecordVtableIndex`` needed the same state), so no context-shape change
was needed to move the code that reads and mutates them. This closes
Phase 5 item 1's parser-split work on the castxml backend: there is no
separate ``templates.py`` here, and none is missing -- castxml's XML output
resolves a class-template specialization down to an ordinary ``Struct``/
``Class`` element indistinguishable (at the AST-node level) from a
non-template record, carrying no ``ClassTemplateSpecializationDecl``-shaped
node, no separate specialization-index pass, and no
``RecordType.is_template_pattern`` concept at all (verified: grepping this
module and every module in ``extract/headers/castxml/`` for
"template"/"specialization"/"Specialization" turns up nothing but this
paragraph and an unrelated cross-reference to ``diff_templates.py``, the
compare-layer detector). Every fact a specialization's own record carries
(fields, bases, vtable/RTTI layout) is already produced by the ordinary
record path ``records.py`` owns -- there is no castxml counterpart to
clang's own template-parameter-kind/default/name reconstruction or
specialization-spelling machinery (contrast ``dumper_clang.py``'s module
docstring, and ``extract.headers.clang.templates``, for why clang's JSON
AST needs that reconstruction and castxml's XML does not). Every method
below that has a counterpart in one of those modules is a thin delegating
wrapper, kept for every existing internal and external caller (tests
included) that still reads ``_CastxmlParser``'s private surface directly.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import (
    Element,  # type annotation only; parsing uses defusedxml
)

from ....model import (
    AccessLevel,
    EnumType,
    Fact,
    Function,
    RecordType,
    Variable,
    Visibility,
)
from ....model.abi_fundamental import AbiFundamental, FundamentalEncoding
from ....model.arithmetic_type_spellings import is_arithmetic_spelling
from ....model.declaration_headers import attributed
from ....model.header_spelling import SpellingChoice, VariableSpelling
from ....model.header_surface_inputs import (
    CxxFileEvidence,
    ExportLookup,
    SpellingLookup,
)
from ....model.identity import (
    EntityId,
    ScopePath,
    entity_id_for_constant,
    entity_id_for_typedef,
    entity_id_for_variable,
)
from ....model.name_decoration.macho_underscore import c_label_key
from ...declaration_provenance import header_from_location
from ...header_binding import bind_export, bind_spelling
from ..scope_segments import (
    entity_is_record_member as entity_is_record_member,
)
from ..using_enum import EnumUsingRows
from . import (
    context as _castxml_context,
    enums as _castxml_enums,
    functions as _castxml_functions,
    location as _castxml_location,
    records as _castxml_records,
    scope as _castxml_scope,
    source_contracts,
    template_evidence,
    type_resolution as _castxml_type_resolution,
    typedef_parsing as _typedefs_helpers,
)
from .abi_fundamental import castxml_type_abi_fact
from .cxx_header_evidence import (
    cxx_file_evidence,
    cxx_only_files,
    is_itanium_global_variable_guess,
)
from .declaration_links import ASM_LABEL_ATTR
from .function_type_cc import load_function_type_cc
from .inline_variables import declared_inline
from .names import (
    _SYNTHETIC_DTOR_KEY_PREFIX as _SYNTHETIC_DTOR_KEY_PREFIX,
    SYNTHETIC_CTOR_KEY_PREFIX as SYNTHETIC_CTOR_KEY_PREFIX,
    _mangled_name_is_local_linkage as _mangled_name_is_local_linkage,
    _parse_vtable_index as _parse_vtable_index,
    _ref_qualifier_from_mangled as _ref_qualifier_from_mangled,
    _virtual_method_mangled_name as _virtual_method_mangled_name,
    _vt_sort_key as _vt_sort_key,
    is_synthetic_ctor_key as is_synthetic_ctor_key,
    is_synthetic_dtor_key as is_synthetic_dtor_key,
)
from .typedef_parsing import (
    _deprecation_marker as _deprecation_marker,
    _extract_contract_attributes as _extract_contract_attributes,
)
from .unnamed_records import typedef_target
from .variable_alignment import variable_alignment_fact
from .vector_spellings import load_vector_spellings


class _CastxmlParser:
    """Parse castxml XML into ABI model objects."""

    def __init__(
        self,
        root: Element,
        exported_dynamic: set[str],
        exported_static: set[str],
        public_header_paths: list[str] | None = None,
        public_dir_paths: list[str] | None = None,
        no_binary_evidence: bool = False,
        plain_char_unsigned: bool | None = None,
        target_triple: str | None = None,
        is_cxx: bool = False,
        module_input: Path | None = None,
        *,
        sysv_long_double_encoding: FundamentalEncoding | None = None,
    ):
        # All parser state now lives on a shared context object (ADR-061 D9
        # "context.py") so entity-parsing modules under
        # ``extract.headers.castxml`` can read it without depending on this
        # class. The fields this class's own not-yet-migrated methods read
        # stay reachable as ``self._xxx`` via the read-only properties
        # following this method; anything else reads ``self._ctx`` directly.
        self._ctx = _castxml_context.CastxmlParserContext(
            root,
            exported_dynamic,
            exported_static,
            public_header_paths,
            public_dir_paths,
            no_binary_evidence=no_binary_evidence,
            is_cxx=is_cxx,
        )
        self._ctx.build_id_map()
        self._module_input = module_input
        self._abicheck_module_reexports = (
            source_contracts.module_reexports(self._ctx, module_input)
            if module_input is not None
            else None
        )
        self._ctx.plain_char_unsigned = plain_char_unsigned
        self._ctx.sysv_long_double_encoding = sysv_long_double_encoding
        self._ctx.target_triple = target_triple
        self._ctx.vector_spellings = load_vector_spellings(self._ctx)
        self._ctx.function_type_cc = load_function_type_cc(self._ctx.root)

    # ── shared-context state, exposed for methods not yet migrated ─────────

    # The AST root and public-root segments are part of the parser interface
    # both header parsers share: ``extract/header_ast_fields.py`` keys its
    # shared SemanticIR normalization on them, and ``dumper_toolchain.py``
    # reads ``_root``. ``tests/test_header_ast_parser_interface.py`` checks
    # both parsers carry every attribute those readers ask for.

    @property
    def _root(self) -> Element:
        return self._ctx.root

    @property
    def _pub_header_segs(self) -> Any:
        return self._ctx.pub_header_segs

    @property
    def _pub_dir_segs(self) -> Any:
        return self._ctx.pub_dir_segs

    @property
    def _preprocessor_hidden(self) -> dict[str, tuple[str, ...]] | None:
        return self._ctx.preprocessor_hidden

    @property
    def _have_public_set(self) -> bool:
        return self._ctx.have_public_set

    @property
    def _variable_els(self) -> list[Element]:
        return self._ctx.variable_els

    @property
    def _typedef_els(self) -> list[Element]:
        return self._ctx.typedef_els

    # ── type-graph resolution, delegated to extract.headers.castxml.type_resolution ──
    # (ADR-061 D9 "type_resolution.py": entity modules and the still-unmigrated
    # methods below share one context object rather than reading `self`.)

    def _type_name(self, id_: str, depth: int = 0) -> str:
        return _castxml_type_resolution.type_name(self._ctx, id_, depth)

    def _type_alignment_bits(self, id_: str) -> int | None:
        return _castxml_type_resolution.type_alignment_bits(self._ctx, id_)

    def _resolve_cv_restrict(self, id_: str) -> tuple[bool, bool, bool]:
        return _castxml_type_resolution.resolve_cv_restrict(self._ctx, id_)

    def _is_global_scope(self, el: Any) -> bool:
        return _castxml_type_resolution.is_global_scope(self._ctx, el)

    @staticmethod
    def _access_level(el: Element) -> AccessLevel:
        """Map castxml 'access' attribute to AccessLevel enum."""
        return _castxml_location.access_level(el)

    def _variable_value_eligible(self, el: Element) -> bool:
        """``init`` eligible for ``Variable.value``?

        Public access and header provenance (when configured) gate the value,
        as ``_iter_public_constants`` does, without its ``_have_public_set``
        opt-in. A const variable keeps its value as before (the constant
        channel and the value channel both read it). A non-const variable is
        eligible only when it is declared ``inline`` (``inline int x = 1;``, a
        C++17 definition every TU shares, read by ``castxml/inline_variables``)
        and its type is arithmetic: a pointer, class, or other spelling is not
        a number a consumer observes (``model/arithmetic_type_spellings.py``).
        A non-inline non-const global carries no value, as before.
        """
        if el.get("access") in ("private", "protected"):
            return False
        if self._have_public_set and not self._decl_is_public(el):
            return False
        if self._resolve_cv_restrict(el.get("type", ""))[0]:
            return True
        return is_arithmetic_spelling(
            self._type_name(el.get("type", ""))
        ) and declared_inline(self._source_location(el), el.get("name", ""))

    def _visibility(self, mangled: str, name: str = "") -> Visibility:
        """Determine visibility based on ELF symbol tables."""
        return _castxml_location.visibility(self._ctx, mangled, name)

    def _is_builtin_element(self, el: Element) -> bool:
        """Return True if element originates from a compiler built-in pseudo-file."""
        return _castxml_location.is_builtin_element(self._ctx, el)

    @property
    def export_lookups(self) -> dict[int, ExportLookup]:
        """``id(declaration) -> ExportLookup`` for this parse (ADR-097)."""
        return self._ctx.export_lookups

    @property
    def spelling_choices(self) -> dict[int, SpellingChoice]:
        """``id(declaration) -> SpellingChoice`` (ADR-097 step 3)."""
        return self._ctx.spelling_choices

    @property
    def skipped_dependency_functions(self) -> dict[str, dict[str, str]]:
        """header -> {linker name: name} of the dependency functions not built."""
        return self._ctx.skipped_functions

    @property
    def skipped_spelling_lookups(self) -> list[tuple[str, SpellingLookup]]:
        """What decides the linker name of each global function not built."""
        return self._ctx.skipped_spellings

    @property
    def function_dependencies(self) -> dict[int, bool]:
        """``id(function) -> is a dependency declaration`` (ADR-097 step 3)."""
        return self._ctx.function_dependencies

    @property
    def cxx_file_evidence(self) -> CxxFileEvidence:
        """Which files the header text alone proves C++ (ADR-097 step 3)."""
        return cxx_file_evidence(self._ctx)

    def deduction_guide_entries(self) -> list[tuple[str, str, str]] | None:
        return template_evidence.deduction_guide_entries(self._ctx)

    def defined_class_templates(
        self, public_definitions: dict[str, bool] | None
    ) -> dict[str, bool] | None:
        return template_evidence.defined_class_templates(self._ctx, public_definitions)

    def printed_constraints(self) -> dict[str, str] | None:
        return source_contracts.printed_constraints(self._ctx)

    def resolved_literal_constants(self) -> dict[str, int | str | list[int]]:
        return source_contracts.resolved_literal_constants(self._ctx)

    def parse_castxml_source_contracts(self) -> dict[str, str] | None:
        from .native_contracts import collect_source_contracts

        return collect_source_contracts(self._ctx, self._module_input)

    def native_lambda_aliases(self) -> dict[str, tuple[str, str]] | None:
        return source_contracts.native_lambda_aliases(self._ctx)

    def native_enum_using_rows(self) -> EnumUsingRows:
        from .enum_using import enum_using_rows

        return enum_using_rows(self._ctx)

    def parse_functions(self) -> list[Function]:
        functions = _castxml_functions.parse_functions(self._ctx)
        if self._module_input is not None:
            source_contracts.stamp_module_exports(
                self._ctx, self._module_input, functions
            )
        return functions

    def parse_variables(self) -> list[Variable]:
        variables = []
        for el in self._variable_els:
            name = el.get("name", "")
            if el.get("template") and not el.get("mangled"):
                # A specialization without a linker spelling cannot use the
                # primary template's bare name as its symbol identity.
                continue
            # C-mode castxml does not emit a mangled attribute for C-linkage variables
            # (C has no name mangling); fall back to plain name as the symbol key,
            # mirroring the same pattern in parse_functions(). Deliberately NOT
            # run through `name_decoration.macho.decode_itanium` (see the identical
            # comment in `extract.headers.castxml.functions.
            # parse_function_element`): castxml's own `mangled` attribute never
            # carries Darwin's Itanium double-underscore decoration to begin
            # with, so unconditionally stripping a `"__Z..."`-shaped value
            # here would corrupt the one real case that shape CAN mean for
            # this backend -- a literal, explicit ``asm("__Zfake")`` label,
            # which castxml reports verbatim regardless of target.
            mangled = el.get("mangled", "") or name
            if not mangled:
                continue
            labelled = el.get(ASM_LABEL_ATTR) == "1"
            if labelled and el.get("language_linkage") == "C":
                mangled = c_label_key(mangled, self._ctx.target_triple)
            guessed = mangled
            # Real ELF export evidence overrides castxml's language-mode guess
            # — the same "case141" fallback already applied to functions
            # above (parse_function_element): castxml ALWAYS emits a
            # pseudo-Itanium `mangled` attribute for a Variable too, even
            # when the header is actually a plain C API compiled with a C
            # linkage that never mangles at all (confirmed empirically —
            # Phase 2 castxml↔clang parity gate, PR #582: a `.c`-compiled
            # `extern int g;` got a bogus `_Z1g`-style key from castxml
            # while clang correctly reported the real bare-name export).
            # Restricted to global scope for the same reason as the function
            # override: a namespaced C++ variable's bare leaf could
            # coincidentally match an unrelated global export.
            #
            # Deliberately NOT gated on ``mangled.startswith("_Z")`` (an
            # earlier revision was): that hard-coded the Itanium mangling
            # prefix, so a Windows CI leg's real MSVC-targeting castxml --
            # which decorates a guessed C-linkage variable with its own
            # ``?...@@...`` prefix, never Itanium's ``_Z`` -- silently
            # never matched the condition at all, leaving the bogus
            # MSVC-decorated guess standing even though the real export
            # table already confirmed the bare name (confirmed via a real
            # Windows CI failure, Codex review, PR #943). Nothing else in
            # this condition is ABI-specific: `mangled not in
            # (exported_dynamic|exported_static)` already means "not
            # itself a real observed export" regardless of what guessed
            # prefix produced it, so dropping the prefix check makes this
            # override recognize the identical evidence on every mangling
            # scheme castxml's underlying compiler can guess, not just
            # Itanium's. Mirrors the identical fix to the sibling
            # function-level override in extract.headers.castxml.functions.
            # ADR-097 step 3: the binding rule ``bind_spelling``; both
            # outcomes are recorded below so bind() can choose without the AST.
            spelling_lookup = SpellingLookup(
                guessed=guessed,
                bare_name=name,
                file=el.get("file", ""),
                candidate=self._is_global_scope(el) and not labelled,
                exempt_from_cxx_files=is_itanium_global_variable_guess(guessed, name),
            )
            if bind_spelling(
                spelling_lookup, self._ctx.exports, cxx_only_files(self._ctx)
            ):
                mangled = name
            # Skip compiler built-ins and command-line synthetic declarations
            if self._is_builtin_element(el):
                continue
            type_name = self._type_name(el.get("type", ""))
            # Use castxml structured attribute first; fall back to word-boundary
            # regex on type_name to avoid false positives on names like
            # "constructor_t", "const_iterator", "myconstant".
            is_const = el.get("const") == "1" or bool(
                re.search(r"\bconst\b", type_name)
            )
            # ADR-097: the shared binding rule (``extract/header_binding.py``).
            # A namespace-scope variable with external linkage is public on
            # header evidence even with no symbol: a customisation point
            # object that is never ODR-used emits none (case88). castxml's
            # attributes rule out internal linkage: no ``static="1"``, no
            # anonymous-namespace marker, no Itanium local-linkage marker. The
            # markers are read off the guessed spelling: when the extern-"C"
            # override replaced it, the bare name is exported and the
            # fallback is moot.
            lookup = ExportLookup(
                candidates=(guessed,),
                bare_name="" if labelled else name,
                linker_spelling=mangled,
                public_without_export=not (
                    el.get("static") == "1"
                    or "_GLOBAL__N_1" in guessed
                    or _mangled_name_is_local_linkage(guessed)
                ),
            )
            bound = bind_export(lookup, self._ctx.exports)
            vis = bound.visibility
            variables.append(
                variable := Variable(
                    name=name,
                    mangled=mangled,
                    type=type_name,
                    visibility=vis,
                    **bound.surface_facts("castxml"),
                    is_const=is_const,
                    # G31: reuses `_access_level` (already used for `Field`).
                    access=self._access_level(el),
                    # G31: `init`, gated by `_variable_value_eligible`.
                    value=el.get("init") if self._variable_value_eligible(el) else None,
                    source_location=self._source_location(el),
                    # castxml writes no alignment specifier on a Variable:
                    # the type's natural alignment, declared only where no
                    # specifier can apply, else a lower bound
                    # (castxml/variable_alignment).
                    alignment_bits_fact=variable_alignment_fact(
                        self._ctx, el, self._type_alignment_bits(el.get("type", ""))
                    ),
                    # See RecordType.deprecated for the message-text convention.
                    deprecated=_deprecation_marker(el),
                    # See Variable.is_static's own comment -- mirrors
                    # `parse_function_element`'s identical `el.get("static")
                    # == "1"` read for the same XML attribute castxml emits
                    # on a Variable element too (confirmed empirically).
                    is_static=el.get("static") == "1",
                    embedded_aggregate=_castxml_records.variable_embedded_aggregate(
                        self._ctx, el
                    ),
                    # Schema v54 -- see Param.type_identities_fact.
                    type_identities_fact=Fact.present(
                        _castxml_type_resolution.type_identities(
                            self._ctx, el.get("type", "")
                        )
                    ),
                    # Schema v69 -- see Param.type_abi_fact.
                    type_abi_fact=castxml_type_abi_fact(self._ctx, el.get("type", "")),
                    # ADR-063 Phase 2 -- see `_variable_spelling`.
                    entity_id=self._variable_spelling(el, name, mangled).entity_id,
                )
            )
            self._ctx.export_lookups[id(variable)] = lookup
            if spelling_lookup.candidate and guessed != name:
                self._ctx.spelling_choices[id(variable)] = SpellingChoice(
                    spelling_lookup,
                    self._variable_spelling(el, name, guessed),
                    self._variable_spelling(el, name, name),
                )
        return variables

    def _variable_spelling(
        self, el: Element, name: str, mangled: str
    ) -> VariableSpelling:
        """A variable's identity under one linker spelling (ADR-097 step 3).

        A spelling equal to the bare name is C linkage (ADR-063 Phase 2):
        castxml's pseudo-Itanium guess for a C variable, or the export
        override's bare name, is the symbol itself."""
        bare = mangled == name or el.get("language_linkage") == "C"
        return VariableSpelling(
            mangled,
            entity_id_for_variable(
                self._scope_path(el),
                name,
                mangled_name=None if bare else mangled,
                is_extern_c=bare,
            ),
        )

    def parse_constants(self) -> dict[str, str]:
        """Extract ``const`` / ``constexpr`` constant *values* declared in the
        provided public headers.

        These have a compile-time initializer (castxml emits ``init="..."``) and
        their value is baked into every consumer that ``#include``s the header —
        so a value change is a real source/ABI compatibility hazard. Yet a
        namespace-scope ``const``/``constexpr`` has internal linkage and emits no
        exported symbol, so it is invisible to DWARF/object comparison; only the
        header (castxml) tier can see it.

        Scoped to the public-header surface via provenance: a constant is kept
        only when its declaring header classifies as ``PUBLIC_HEADER`` (the
        parsed ``-H`` headers, plus any other public-header
        inputs — so constants reached through an umbrella header or a public
        include dir are captured, while transitively-included system/private
        headers are excluded). Returns ``name -> value``; empty when no public
        header set is available (e.g. DWARF/symbols-only mode).
        """
        return attributed((n, v, h) for _, n, v, h in self._iter_public_constants())

    def parse_constant_entity_ids(self) -> dict[str, EntityId]:
        """``EntityId`` sidecar for :meth:`parse_constants` (ADR-063 Phase 2),
        keyed identically and built from the same filtering pass so the two
        maps can never disagree. See ``AbiSnapshot.constant_entity_ids``."""
        return {
            name: entity_id_for_constant(self._scope_path(el), el.get("name", ""))
            for el, name, _init, _h in self._iter_public_constants()
        }

    def parse_constant_headers(self) -> dict[str, str]:
        """Map each public constant's qualified name to its declaring header path.

        Same public-header scoping and key qualification as
        :meth:`parse_constants` (they share one filtering pass, so the maps never
        disagree). The L4 source-ABI extractor uses this to mark constants from a
        *generated* public header as ``GENERATED`` — otherwise a constant removed
        from a generated config header produces no L4 finding (the value-change
        case is already covered). The L2 snapshot path does not call this.
        """
        return {name: header for _, name, _i, header in self._iter_public_constants()}

    def _iter_public_constants(self) -> list[tuple[Any, str, str, str]]:
        """Return ``(element, qualified_name, init_value, declaring_header)`` for
        every public ``const``/``constexpr`` — the single source of truth shared
        by :meth:`parse_constants`, :meth:`parse_constant_headers` and
        :meth:`parse_constant_entity_ids`.
        """
        if not self._have_public_set:
            return []
        out: list[tuple[Any, str, str, str]] = []
        for el in self._variable_els:
            init = el.get("init")
            if not init or el.get("template"):
                continue
            if self._is_builtin_element(el):
                continue
            name = el.get("name", "")
            if not name:
                continue
            # Skip private/protected class-scope members: a consumer cannot
            # name them, so a value change to such an implementation detail is
            # not an API contract change. (Namespace-scope constants carry no
            # `access` attribute, so they pass through as public.)
            if el.get("access") in ("private", "protected"):
                continue
            # Only const / constexpr: the initializer is a baked-in contract.
            # (constexpr implies const, so this captures both.)
            type_name = self._type_name(el.get("type", ""))
            is_const = el.get("const") == "1" or bool(
                re.search(r"\bconst\b", type_name)
            )
            if not is_const:
                continue
            if not self._decl_is_public(el):
                continue
            # Qualify the key with its namespace/class context so that
            # constants sharing an unqualified name in different scopes
            # (``A::kLimit`` vs ``B::kLimit``) don't alias and overwrite each
            # other — which would mask or misreport a CONSTANT_CHANGED.
            out.append(
                (
                    el,
                    self._qualified_name(el),
                    init,
                    header_from_location(self._source_location(el)) or "",
                )
            )
        return out

    def _qualified_name(self, el: Any) -> str:
        """Namespace/class-qualified name by walking ``context`` (bare name
        for a global; stops at ``"::"``). See
        :func:`~.extract.headers.castxml.location.qualified_name`, this
        primitive's real home since ADR-061 Phase 5 item 1 — read by more
        than one entity kind's parsing, same as ``is_builtin_element``/
        ``source_location``."""
        return _castxml_location.qualified_name(self._ctx, el)

    def _scope_path(self, el: Any) -> ScopePath:
        """*el*'s containing scope as typed ``model.identity`` segments.

        The structural counterpart of :meth:`_qualified_name` (ADR-063
        Phase 2): the identical ``context``-chain walk, keeping each parent's
        own XML tag and ``access`` attribute instead of discarding them into
        a flat ``"::"``-joined string. Purely additive --
        :meth:`_qualified_name` is unchanged and still what every existing
        consumer reads. Feeds `entity_id_for_*` (a runtime-only carrier on
        the parsed declaration, never persisted to a snapshot -- CodeRabbit
        review, PR #943, on the docstring going stale once that wiring
        landed). See :func:`~.extract.headers.castxml.scope.scope_path`.
        """
        return _castxml_scope.scope_path(self._ctx, el)

    def _decl_is_public(self, el: Any) -> bool:
        """True if *el*'s declaring header classifies as a public header.
        See :func:`~.extract.headers.castxml.location.decl_is_public`."""
        return _castxml_location.decl_is_public(self._ctx, el)

    def parse_types(self) -> list[RecordType]:
        return _castxml_records.parse_types(self._ctx)

    def _source_location(self, el: Any) -> str | None:
        """Resolve a declaration's ``file:line`` source location."""
        return _castxml_location.source_location(self._ctx, el)

    def _optional_int_attr(self, el: Any, attr: str) -> int | None:
        return _castxml_location.optional_int_attr(el, attr)

    def parse_enums(self) -> list[EnumType]:
        return _castxml_enums.parse_enums(self._ctx)

    def _underlying_type_name(self, id_: str, depth: int = 0) -> str:
        """Follow typedef chains to the concrete base type name."""
        return typedef_target(self._ctx, id_, depth)

    def parse_typedefs(self) -> dict[str, str]:
        return _typedefs_helpers.parse_typedefs(
            self._typedef_els,
            self._is_builtin_element,
            self._underlying_type_name,
            self._declaring_header,
        )

    def _declaring_header(self, el: Any) -> str:
        """*el*'s declaring header path, or ``""`` (see ``declaration_headers``)."""
        return header_from_location(self._source_location(el)) or ""

    def parse_typedefs_qualified(self) -> dict[str, str]:
        """Same mapping as :meth:`parse_typedefs`, keyed by qualified name
        (see ``AbiSnapshot.typedefs_qualified``'s docstring for why)."""
        return _typedefs_helpers.parse_typedefs_qualified(
            self._typedef_els,
            self._is_builtin_element,
            self._underlying_type_name,
            self._qualified_name,
            self._declaring_header,
        )

    def parse_typedef_abi_facts(self) -> dict[str, Fact[AbiFundamental]]:
        """Schema v69: each typedef's target ABI fact, keyed like
        :meth:`parse_typedefs_qualified` (a typedef with no fundamental target
        has no entry)."""
        facts: dict[str, Fact[AbiFundamental]] = {}
        for el, _ in _typedefs_helpers.iter_typedef_entries(
            self._typedef_els, self._is_builtin_element, self._underlying_type_name
        ):
            fact = castxml_type_abi_fact(self._ctx, el.get("type", ""))
            if fact is not None:
                facts[self._qualified_name(el)] = fact
        return facts

    def parse_callable_alias_suffixes(self) -> dict[str, str]:
        return self._qualified_alias_evidence(
            self._ctx.clang_semantics.callable_alias_suffixes
        )

    def parse_nested_callable_alias_signatures(self) -> dict[str, str]:
        return self._qualified_alias_evidence(
            self._ctx.clang_semantics.nested_callable_alias_signatures
        )

    def _qualified_alias_evidence(self, evidence: dict[str, str]) -> dict[str, str]:
        if not evidence:
            return {}
        return {
            self._qualified_name(el): evidence[identity]
            for el in self._typedef_els
            if (identity := el.get("id")) is not None and identity in evidence
        }

    def parse_typedef_entity_ids(self) -> dict[str, EntityId]:
        """``EntityId`` sidecar for :meth:`parse_typedefs_qualified` (ADR-063
        Phase 2), keyed identically and built from the same element pass. The
        resolver call stays in this module rather than moving into
        ``dumper_castxml_typedefs`` alongside the two mappings it shares that
        pass with: ``tests/test_entity_id_carrier.py``'s
        ``_ALLOWED_RESOLVER_CALLERS`` confines ``entity_id_for_*`` to the two
        backend front doors. See ``AbiSnapshot.typedef_entity_ids``.
        """
        return {
            self._qualified_name(el): entity_id_for_typedef(
                self._scope_path(el), el.get("name", "")
            )
            for el, _ in _typedefs_helpers.iter_typedef_entries(
                self._typedef_els, self._is_builtin_element, self._underlying_type_name
            )
        }

    def _iter_public_typedefs(self) -> list[tuple[str, str, str]]:
        """``(qualified_name, underlying_type, declaring_header)`` for every
        *public-header* typedef — the provenance-scoped source of truth shared by
        :meth:`parse_public_typedefs` and :meth:`parse_public_typedef_headers`.

        Unlike :meth:`parse_typedefs` (unscoped, used by the L2 snapshot), this is
        filtered to the public surface so the L4 extractor does not pull
        private/system aliases onto the linked source surface (ADR-030 #3).
        """
        if not self._have_public_set:
            return []
        out: list[tuple[str, str, str]] = []
        for el in self._typedef_els:
            name = el.get("name", "")
            if not name:
                continue
            if self._is_builtin_element(el):
                continue
            if el.get("access") in ("private", "protected"):
                continue
            if not self._decl_is_public(el):
                continue
            type_id = el.get("type", "")
            underlying = self._underlying_type_name(type_id) if type_id else "?"
            out.append(
                (
                    self._qualified_name(el),
                    underlying,
                    header_from_location(self._source_location(el)) or "",
                )
            )
        return out

    def parse_public_typedefs(self) -> dict[str, str]:
        """Public-header typedef aliases ``qualified_name → underlying type`` (ADR-030 #3)."""
        return {name: target for name, target, _ in self._iter_public_typedefs()}

    def parse_public_typedef_headers(self) -> dict[str, str]:
        """Public typedef qualified name → declaring header (provenance, ADR-030 #3)."""
        return {name: header for name, _, header in self._iter_public_typedefs()}
