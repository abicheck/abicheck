# SPDX-License-Identifier: Apache-2.0
"""Join declaration facts omitted by CastXML from a matching Clang AST.

The sidecar stores source names, exception specifications, constraints,
template defaults, declaration alignment, call traits and inline reach.
It shares the parsed XML elements without mutating the raw AST cache.
"""

from __future__ import annotations

import gc
import json
import logging
import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

from ...._compiler_options import explicit_target_triple
from ....dumper_clang_errors import _streaming_prune_enabled
from ....errors import SnapshotError
from ....model.callback_noexcept import CallableQualifier
from ....model.execution_cache import memoized
from ....model.file_revision import content_witness
from ....model.inline_reach import InlineReach
from ....model.language_standard import language_standard_year, last_language_standard
from ....storage.ast_cache_location import ast_cache_store
from ....storage.ast_handoff import current_ast_handoff
from ....storage.header_ast_cache import release_ast_root
from ... import cache_dep_manifest
from ...declaration_provenance import build_public_set
from ...dependency_header_roots import dependency_header_predicate
from ..clang.aggregate_designators import designator_orders
from ..clang.ast_inner import ast_inner
from ..clang.backend import clang_header_dump
from ..clang.concept_constraints import concept_constraint_entries
from ..clang.conditional_explicit import conditional_explicit_entries
from ..clang.context import has_explicit_asm_label
from ..clang.deduction_guides import deduction_guide_entries
from ..clang.deleted_comparisons import (
    DeletedDeclarationRows,
    deleted_declaration_rows,
)
from ..clang.friend_template_grants import record_friend_template_grants
from ..clang.functions import _function_qualifiers
from ..clang.inline_reach_scope import scoped_inline_reach
from ..clang.instantiated_bases import WITNESSED_BASE_MEMBERS
from ..clang.lambda_aliases import (
    LambdaAliasRows,
    lambda_alias_rows,
)
from ..clang.literal_constant_probe import VALUES_KEY, LiteralValue
from ..clang.option_tokens import parse_option_tokens
from ..clang.pack_index_values import pack_index_constant_values
from ..clang.qualifiers import clang_noexcept_value, function_cv_ref_qualifiers
from ..clang.source_names import (
    NO_SOURCE_NAMES,
    SourceNameEntry,
    source_name_entries,
)
from ..clang.specialization_arguments import _specialization_spelling
from ..clang.template_default_entries import (
    TemplateDefaultEntry,
    template_default_entries,
)
from ..clang.tree_index import shared_tree_index, tree_index_scope
from ..clang.type_identity import record_call_traits
from ..clang.var_alignment import clang_variable_alignment_map
from ..concept_scan import concept_header_scan
from ..scope_segments import castxml_scope
from ..specialization_nesting import CompletedNames
from ..using_enum import EnumUsingRows, enum_using_rows
from .abi_fundamental import probe_target_triple
from .aggregate_rows import castxml_aggregate_rows
from .callable_alias_suffixes import (
    CallableAliasEvidence,
    callable_alias_candidates,
    resolve_callable_alias_evidence,
)
from .callback_noexcept import has_callback_parameters, resolve_callback_noexcept
from .clang_semantics import SEMANTICS_ATTR, valid_semantics_sidecar
from .declaration_links import declaration_rows, with_declaration_rows
from .deduced_returns import clang_deduced_returns, deduced_return_targets
from .header_code import has_header_code
from .preprocessed_text import (
    PreprocessedText,
    read_preprocessed_text,
    spelled_locally,
)
from .shared_clang_tree import SharedClangTree
from .transfer_constructors import clang_transfer_key
from .variable_alignment import natural_alignment_candidates
from .vector_spellings import deferred_type_spellings, restore_deferred_type_spellings

log = logging.getLogger(__name__)

__all__ = [
    "SEMANTICS_SIDECAR_BACKEND",
    "clang_noexcept_map",
    "function_decl_key",
    "join_clang_semantics",
    "mentions_exception_spec",
    "special_member_key",
]

#: Combines callable alias, qualifier and pack-index evidence.
SEMANTICS_SIDECAR_BACKEND = "castxml-clang-semantics-v121"

#: Text that can introduce an exception specification, directly or through a
#: macro named after it (``noexcept``, ``_NOEXCEPT``, ``Q_DECL_NOTHROW``,
#: glibc's ``__THROW``, a dynamic ``throw()``).
_EXCEPTION_SPEC_TEXT = re.compile(rb"noexcept|nothrow|throw", re.IGNORECASE)

_FUNCTION_KINDS = frozenset(
    {
        "FunctionDecl",
        "CXXMethodDecl",
        "CXXConstructorDecl",
        "CXXDestructorDecl",
        "CXXConversionDecl",
    }
)


@memoized(maxsize=4096, witness=content_witness)
def _file_mentions_exception_spec(path: str) -> bool:
    try:
        return _EXCEPTION_SPEC_TEXT.search(Path(path).read_bytes()) is not None
    except OSError:
        return True  # unreadable: cannot rule a specification out


def mentions_exception_spec(path: str) -> bool:
    """Whether *path*'s text can spell an exception specification (an
    unreadable file counts: the gate may only skip what it can rule out)."""
    return _file_mentions_exception_spec(path)


def _local_roots(headers: Iterable[Path]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    files: list[str] = []
    dirs: list[str] = []
    for header in headers:
        resolved = os.path.realpath(header)
        if os.path.isdir(resolved):
            dirs.append(resolved.rstrip(os.sep) + os.sep)
        else:
            files.append(resolved)
            dirs.append(os.path.dirname(resolved).rstrip(os.sep) + os.sep)
    return tuple(files), tuple(dirs)


def _mention_files(root: Element, headers: Iterable[Path]) -> frozenset[str]:
    """The castxml ``File`` names that are local to *headers* and spell an
    exception specification."""
    files, dirs = _local_roots(headers)
    out: set[str] = set()
    for el in root.iter("File"):
        name = el.get("name") or ""
        if not name or name.startswith("<"):
            continue
        real = os.path.realpath(name)
        local = real in files or any(real.startswith(d) for d in dirs)
        if local and mentions_exception_spec(real):
            out.add(name)
    return frozenset(out)


def _spells_alignment_locally(
    root: Element, headers: Iterable[Path], table: PreprocessedText
) -> bool:
    """Whether a file local to *headers* spells an alignment specifier in its
    preprocessed code (:func:`.preprocessed_text.spelled_locally`)."""
    return spelled_locally(root, *_local_roots(headers), table.alignment_files)


def special_member_key(tag: str, class_name: str, params: Iterable[object]) -> str:
    """The join key of a constructor or destructor, which castxml writes with
    no ``mangled`` attribute: ``ctor:<class>#<arity>`` / ``dtor:<class>``
    (``""`` for any other element)."""
    if tag == "Destructor" and class_name:
        return f"dtor:{class_name}"
    if tag == "Constructor" and class_name:
        return f"ctor:{class_name}#{sum(1 for _ in params)}"
    return ""


def function_decl_key(scope: str, name: str, arity: int, is_const: bool) -> str:
    """A function's join key that does not depend on name mangling:
    ``fn:<scope>::<name>#<arity>`` plus ``c`` for a const member. castxml and
    the clang join may mangle for different targets (Itanium against the
    MSVC default of clang on Windows), so the mangled name alone can miss.
    Same-arity overloads share a key; a key they read differently is left
    out (unknown)."""
    if not name or name.startswith("~"):
        return ""
    qualified = f"{scope}::{name}" if scope else name
    return f"fn:{qualified}#{arity}{'c' if is_const else ''}"


def _noexcept_scope(
    scope: tuple[str, ...] | None, node: dict[str, Any]
) -> tuple[str, ...] | None:
    """Enter the pattern record or its specialization, each a separate owner."""
    if scope is None or not (name := node.get("name")):
        return scope
    kind = node.get("kind")
    # ClassTemplateDecl wraps both its pattern and implicit specializations.
    # Only those children contribute an owner to the CastXML name.
    if kind in ("NamespaceDecl", "CXXRecordDecl"):
        return castxml_scope(scope, node)
    if kind in (
        "ClassTemplateSpecializationDecl",
        "ClassTemplatePartialSpecializationDecl",
    ):
        # An out-of-scope specialization's lexical parents are insufficient.
        # Keep mangled keys alone when the qualified name is uncertain.
        if (
            node.get("parentDeclContextId")
            or kind == "ClassTemplatePartialSpecializationDecl"
        ):
            return None
        spelling = _specialization_spelling(node, name, None)
        return (*scope, spelling) if spelling else None
    return scope


def _clang_special_key(node: dict[str, Any], scope: tuple[str, ...]) -> str:
    kind = node.get("kind")
    owner = "::".join(scope)
    if kind == "CXXDestructorDecl":
        return f"dtor:{owner}" if owner else ""
    if kind == "CXXConstructorDecl" and owner:
        arity = sum(
            1
            for c in ast_inner(node)
            if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
        )
        return f"ctor:{owner}#{arity}"
    return ""


def clang_noexcept_map(
    clang_root: dict[str, Any], *, constexpr: dict[str, bool] | None = None
) -> dict[str, bool]:
    """``{key: is_noexcept}`` for every explicit clang function declaration,
    keyed by its mangled name and also by :func:`special_member_key` (a
    constructor or destructor) or :func:`function_decl_key` (any other). A key two declarations read differently (two
    same-arity constructor overloads, say) is left out: unknown."""
    out: dict[str, bool] = {}
    ambiguous_constexpr: set[str] = set()
    conflicting: set[str] = set()

    def record(key: str, value: bool | None) -> None:
        if value is None:
            conflicting.add(key)
            return
        if out.get(key, value) != value:
            conflicting.add(key)
        out[key] = value

    paths = shared_tree_index(clang_root).paths(_FUNCTION_KINDS)

    pending: list[tuple[int, tuple[str, ...] | None]] = [(0, ())]
    while pending:
        position, scope = pending.pop()
        node = paths.nodes[position]
        kind = node.get("kind")
        if kind in _FUNCTION_KINDS and not node.get("isImplicit"):
            quals = _function_qualifiers(
                str((node.get("type") or {}).get("qualType", ""))
            )
            value = clang_noexcept_value(node, quals)
            mangled = node.get("mangledName")
            if isinstance(mangled, str) and mangled:
                record(mangled, value)
                if constexpr is not None:
                    constexpr[mangled] = (
                        "constexpr" in node and node["constexpr"] is True
                    )
                    if mangled.startswith("__Z") and not has_explicit_asm_label(node):
                        constexpr["darwin:" + mangled[1:]] = constexpr[mangled]
            if scope is None:
                continue
            special = _clang_special_key(node, scope)
            if special:
                record(special, value)
                if transfer := clang_transfer_key(node, scope):
                    record(transfer, value)
            elif kind in ("FunctionDecl", "CXXMethodDecl"):
                arity = sum(
                    1
                    for c in ast_inner(node)
                    if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
                )
                key = function_decl_key(
                    "::".join(scope),
                    str(node.get("name") or ""),
                    arity,
                    function_cv_ref_qualifiers(quals)[0],
                )
                if key:
                    record(key, value)
                    if constexpr is not None and not has_explicit_asm_label(node):
                        params = tuple(
                            c["type"]["qualType"]
                            for c in ast_inner(node)
                            if c.get("kind") == "ParmVarDecl"
                            and c.get("type", {}).get("qualType")
                        )
                        typed = repr((key, params))
                        state = "constexpr" in node and node["constexpr"] is True
                        if typed in constexpr and constexpr[typed] != state:
                            ambiguous_constexpr.add(typed)
                        constexpr[typed] = state
            continue
        child_scope = _noexcept_scope(scope, node)
        pending += [
            (child, child_scope) for child in reversed(paths.children(position))
        ]
    for name in conflicting:
        out.pop(name, None)
    if constexpr is not None:
        for typed in ambiguous_constexpr:
            constexpr.pop(typed, None)
    return out


def _encode_template_defaults(
    entries: list[TemplateDefaultEntry] | None,
) -> list[list[Any]] | None:
    if entries is None:
        return None
    return [
        [key, None if defaults is None else list(defaults), header]
        for key, defaults, header in entries
    ]


def _with_semantics(
    root: Element,
    mention_files: frozenset[str],
    noexcept: dict[str, bool] | None,
    concepts: list[tuple[str, str, str]] | None,
    template_defaults: list[TemplateDefaultEntry] | None,
    variable_alignment: dict[str, int] | None,
    traits: dict[str, bool] | None = None,
    constexpr: dict[str, bool] | None = None,
    arities: list[tuple[str, int, str, bool]] | None = None,
    pack_values: dict[str, str] | None = None,
    enum_using: EnumUsingRows | None = None,
    orders: dict[str, list[str]] | None = None,
    deleted: DeletedDeclarationRows | None = None,
    lambdas: LambdaAliasRows | None = None,
    literal_values: dict[str, LiteralValue] | None = None,
    deduced_returns: dict[str, str] | None = None,
    alias_evidence: CallableAliasEvidence | None = None,
    callback_noexcept: dict[str, CallableQualifier] | None = None,
    deduction_guides: list[tuple[str, str, str]] | None = None,
    witnessed_base_members: dict[str, tuple[str, ...]] | None = None,
    friend_template_grants: dict[str, tuple[str, ...]] | None = None,
    conditional_explicit: list[tuple[str, str, str]] | None = None,
    inline_reach: InlineReach | None = None,
    source_names: list[SourceNameEntry] | None = None,
) -> Element:
    carried = Element(root.tag, dict(root.attrib))
    carried.set(
        SEMANTICS_ATTR,
        json.dumps(
            {
                "noexcept": noexcept,
                "mention_files": sorted(mention_files),
                "concepts": None if concepts is None else [list(e) for e in concepts],
                "deduction_guides": deduction_guides,
                "witnessed_base_members": witnessed_base_members,
                "conditional_explicit": conditional_explicit,
                "source_names": source_names,
                "friend_template_grants": friend_template_grants,
                "template_defaults": _encode_template_defaults(template_defaults),
                "class_template_arities": arities,
                "variable_alignment": variable_alignment,
                "record_call_traits": traits,
                "constexpr": constexpr,
                "pack_index_values": pack_values,
                "enum_using_rows": enum_using,
                "designator_orders": orders,
                "deleted_declarations": deleted,
                "lambda_aliases": lambdas,
                "literal_values": literal_values,
                "deduced_returns": deduced_returns,
                **(alias_evidence or {}),
                "callback_noexcept": callback_noexcept,
                "inline_reach": inline_reach.to_json()
                if inline_reach is not None
                else None,
            },
            sort_keys=True,
        ),
    )
    carried.extend(list(root))
    carried.text = root.text
    carried.tail = root.tail
    return carried


_CPP_JOIN_TEXT = re.compile(
    rb"\b(?:template|auto|delete|using|typedef|thread_local)\b|=\s*default\b"
    rb"|\bnamespace\s+\w+\s*=|~\s*\w+\s*\(|\binline\s+namespace\b|\bfriend\b"
    rb"|\boperator\s*\"\""
    rb"|\(\s*\.\.\.\s*\)"
    # Scope facts: nested access, and C linkage in a namespace.
    rb"|\b(?:private|protected|class)\b|\bextern\s*\"C"
)
#: A contract attribute, or a macro named after one.
_CONTRACT_ATTRIBUTE_TEXT = re.compile(
    rb"(?i:nodiscard|noreturn|may_?alias|address_space|warn_unused|returns_twice|assume_aligned|alloc_(?:size|align))"
    rb"|(?i:_(?:printf|scanf|format|malloc|pure|const|sentinel)_*\b)|\b__wur\b"
    rb"|[(,]\s*_*(?:pure|const|format|format_arg|malloc|sentinel)_*\s*(?:\(|,|\)\s*\))"
)


def _spells(headers: Iterable[Path], *triggers: re.Pattern[bytes]) -> bool:
    """Request a compiler check for what one of *triggers* may introduce.

    A spelling in a comment or an inactive branch only triggers the parse.
    """
    for header in headers:
        try:
            text = Path(header).read_bytes()
            if any(trigger.search(text) for trigger in triggers):
                return True
        except OSError:
            return True
    return False


def _is_cxx_root(root: Element) -> bool:
    """Whether castxml parsed C++ (any C++-only element or a mangled name)."""
    for el in root:
        if el.tag in ("Namespace", "Class", "Method", "Constructor", "Destructor"):
            if el.tag != "Namespace" or el.get("name") not in ("::", None):
                return True
        mangled = el.get("mangled") or ""
        if mangled.startswith(("_Z", "?")):
            return True
    return False


def join_clang_semantics(
    root: Element,
    key: str,
    *,
    headers: list[Path],
    extra_includes: list[Path],
    compiler: str,
    gcc_path: str | None,
    gcc_prefix: str | None,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...],
    sysroot: Path | None,
    nostdinc: bool,
    lang: str | None,
    extra_hash_dirs: tuple[Path, ...],
    resolved_lang_mode: str | None = None,
    completed_names: CompletedNames | None = None,
    clang_tree: SharedClangTree | None = None,
    inline_scope: tuple[tuple[str, ...], tuple[str, ...]] = ((), ()),
) -> Element:
    """Attach Clang's declaration facts. In C++20 and later an observed empty
    concept table can establish that an old concept left the public headers.
    """
    mode = resolved_lang_mode or lang
    cxx = mode == "c++" or (mode is None and _is_cxx_root(root))
    # A variable's alignment specifier is C's too: the parse runs for any root
    # whose preprocessed code spells one (an absent table cannot be ruled out).
    spelled = read_preprocessed_text(root)
    wants_alignment = spelled is not None and _spells_alignment_locally(
        root, headers, spelled
    )
    wants_declaration_facts = spelled is not None and spelled_locally(
        root, *_local_roots(headers), spelled.declaration_fact_files
    )
    mention_files = _mention_files(root, headers) if cxx else frozenset()
    # A template with no constraint is recorded too (the empty set), so the
    # baseline of a requires-clause added later is modelled: any template
    # (abbreviated ones included) counts, not only a constrained one.
    edition = last_language_standard(
        parse_option_tokens(gcc_options, gcc_option_tokens)
    )
    files, dirs = _local_roots(headers)
    local_files = {
        path
        for el in root.iter("File")
        if (path := os.path.realpath(el.get("name") or "")) in files
        or path.startswith(dirs)
    }
    # Every parsed local header, not just the -H files: an umbrella header
    # that only #includes spells no template itself (oneDAL's dal.hpp).
    spelling = [*headers, *map(Path, sorted(local_files))]
    wants_cpp_semantics = cxx and (
        (language_standard_year(edition) or 0) >= 2020
        or concept_header_scan(headers)
        or _spells(spelling, _CPP_JOIN_TEXT)
    )
    wants_attributes = _spells(spelling, _CONTRACT_ATTRIBUTE_TEXT)
    # Record returns, parameters and typed callback arguments need
    # Clang's call-triviality facts even without a template or noexcept clause.
    from .return_by_value import has_record_argument

    # A traditional header constexpr function is implicitly inline. Reuse the
    # compiler join for inline declarations in the supplied public headers.
    local_ids = {
        el.get("id")
        for el in root.iter("File")
        if (path := os.path.realpath(el.get("name") or "")) in files
        or path.startswith(dirs)
    }
    alias_candidates = callable_alias_candidates(root, local_ids) if cxx else {}
    # Lookup through a base (a hidden or re-exposed member) needs Clang's view.
    wants_bases = cxx and any(
        el.get("bases") and el.get("file") in local_ids for el in root
    )
    wants_constexpr = (
        mode != "c"
        and (spelled is None or spelled.has_constexpr is not False)
        and any(
            el.get("inline") == "1"
            and el.get("artificial") != "1"
            and el.get("file") in local_ids
            and el.get("mangled")
            for el in root
        )
    )
    wants_inline_reach = (
        cxx
        and any(inline_scope)
        and (
            wants_cpp_semantics
            or any(
                (el.get("inline") == "1" or el.tag == "Destructor")
                and el.get("artificial") != "1"
                and el.get("file") in local_ids
                for el in root
            )
            or has_header_code(root, [*headers, *map(Path, local_files)], local_ids)
        )
    )
    wants_traits = cxx and has_record_argument(
        root, is_dependency=dependency_header_predicate(headers)
    )
    has_noexcept_types = (language_standard_year(edition) or 2017) >= 2017
    wants_callbacks = cxx and has_callback_parameters(
        root, local_ids, has_noexcept_types
    )
    deduced_targets = deduced_return_targets(root) if cxx else frozenset()
    if (
        not mention_files
        and not wants_cpp_semantics
        and not wants_attributes
        and not wants_alignment
        and not wants_declaration_facts
        and not wants_traits
        and not wants_inline_reach
        and not wants_bases
        and not wants_callbacks
        and not wants_constexpr
        and not deduced_targets
        and not alias_candidates
        # Only the compiler can say what value an initializer has.
        and not any(
            el.get("file") in local_ids and el.get("init")
            for el in root.iter("Variable")
        )
    ):
        # No public header spells ``template`` or ``auto`` (the same gate
        # that skips the join's template scan), so the public headers declare
        # no template: the table is known and empty, not unread. Without this
        # a template added to or removed from a header with none on the other
        # side compared against an unknown table and read as no change.
        names = [*NO_SOURCE_NAMES, *castxml_aggregate_rows(root, local_ids)]
        templates: list[TemplateDefaultEntry] | None = [] if cxx else None
        return _with_semantics(
            root,
            mention_files,
            None,
            None,
            templates,
            None,
            inline_reach=InlineReach() if any(inline_scope) else None,
            source_names=names,
        )
    store = ast_cache_store(key, SEMANTICS_SIDECAR_BACKEND)
    entry = store.path(key)
    payload = store.lookup(key) if cache_dep_manifest.entry_valid(entry) else None
    cached = valid_semantics_sidecar(payload)
    if cached is not None:
        cache_dep_manifest.note(cache_dep_manifest.recall(str(entry), entry))
        assert isinstance(payload, dict)
        root = restore_deferred_type_spellings(root, payload.get("deferred_types"))
        root = with_declaration_rows(
            root, payload.get("declaration_rows"), local_ids=local_ids
        )
        return _with_semantics(root, mention_files, *cached)
    handoff = current_ast_handoff()
    tree = clang_tree or SharedClangTree()
    try:
        with cache_dep_manifest.recording() as clang_parse:
            clang_root, _kind, _force_cpp = tree.acquire(
                clang_header_dump,
                headers,
                extra_includes,
                compiler,
                gcc_path=gcc_path,
                gcc_prefix=gcc_prefix,
                gcc_options=gcc_options,
                gcc_option_tokens=gcc_option_tokens,
                sysroot=sysroot,
                nostdinc=nostdinc,
                lang=lang,
                resolved_lang_mode=resolved_lang_mode,
                extra_hash_dirs=extra_hash_dirs,
                completed_names=completed_names,
                # The sidecar persists the derived facts. Keeping the
                # auxiliary AST in the primary backend's graph handoff
                # retains a second compiler tree through CastXML binding.
                memoize=False,
            )
    except (SnapshotError, OSError) as exc:
        log.warning(
            "clang could not parse the header(s) for noexcept specifications, "
            "deleted methods, C++20 constraints and template-parameter defaults (%s). "
            "Only facts available from the CastXML output can be reported",
            exc,
        )
        cache_dep_manifest.note_uncacheable()
        return _with_semantics(root, mention_files, None, None, None, None)
    with tree_index_scope(own=True):
        constexpr: dict[str, bool] = {}
        noexcept = clang_noexcept_map(clang_root, constexpr=constexpr)
        concepts = concept_constraint_entries(clang_root)
        guides = deduction_guide_entries(clang_root) if cxx else None
        conditional_explicit = conditional_explicit_entries(clang_root) if cxx else None
        is_dependency = dependency_header_predicate(headers)
        source_names = source_name_entries(
            clang_root, (lambda file: not is_dependency(file)) if cxx else None
        )
        arities: list[tuple[str, int, str, bool]] = []
        template_defaults = template_default_entries(clang_root, arities=arities)
        alignment = clang_variable_alignment_map(
            clang_root,
            natural=natural_alignment_candidates(root, local_ids)
            if wants_alignment
            else None,
        )
        traits = record_call_traits(clang_root)
        pack_values = pack_index_constant_values(clang_root)
        literal_values = clang_root.get(VALUES_KEY, {})
        base_members = clang_root.get(WITNESSED_BASE_MEMBERS, {})
        target_triple = None
        if deduced_targets or wants_callbacks:
            target_triple = explicit_target_triple(gcc_options, gcc_option_tokens) or (
                probe_target_triple(compiler, gcc_path, gcc_prefix, ())
            )
        deduced_returns = clang_deduced_returns(
            clang_root, deduced_targets, target_triple
        )
        alias_evidence = resolve_callable_alias_evidence(
            clang_root, alias_candidates, include_plain=cxx
        )
        enum_using = enum_using_rows(clang_root) if cxx else None
        orders = designator_orders(clang_root) if cxx else {}
        grants = (
            record_friend_template_grants(
                clang_root,
                {
                    el.get("name", "")
                    for el in root
                    if el.tag in {"Struct", "Class"} and el.get("file") in local_ids
                },
            )
            if cxx
            else {}
        )
        deleted = deleted_declaration_rows(clang_root) if cxx else []
        lambdas = lambda_alias_rows(clang_root) if cxx else {}
        callback_noexcept = (
            resolve_callback_noexcept(
                root,
                clang_root,
                local_ids,
                target_triple,
                include_functions=has_noexcept_types,
            )
            if wants_callbacks
            else {}
        )
        public_headers, public_dirs, have_scope = build_public_set(
            list(inline_scope[0]), list(inline_scope[1])
        )
        inline_reach = (
            scoped_inline_reach(clang_root, public_headers, public_dirs)
            if wants_inline_reach and have_scope
            else InlineReach()
            if cxx and have_scope
            else None
        )
        deferred_types = deferred_type_spellings(root, clang_root) if cxx else {}
        links = declaration_rows(clang_root, cxx=cxx)
        offered = bool(
            handoff is not None and tree.stored_as and not _streaming_prune_enabled()
        )
        if offered:
            assert handoff is not None and tree.stored_as
            handoff.offer(
                ast_cache_store(tree.stored_as[0], "clang").path(tree.stored_as[0]),
                clang_root,
            )
    if offered:
        # The graph has its projection, so no reader is left for a tree of up
        # to several GB, which the request's table would keep to its end. The
        # scope indexes above point into it and at each other: only the cycle
        # collector frees them, and it seldom runs on a heap of this size.
        tree.drop()
        release_ast_root(clang_root)
        del clang_root
        gc.collect()
    else:
        tree.drop()
        del clang_root
    root = restore_deferred_type_spellings(root, deferred_types)
    root = with_declaration_rows(root, links, local_ids=local_ids)
    deps = clang_parse.manifest()
    if deps is not None and cache_dep_manifest.write_sidecar(entry, deps):
        store.publish(
            key,
            {
                "noexcept": noexcept,
                "deferred_types": deferred_types,
                "declaration_rows": links,
                "concepts": [list(e) for e in concepts],
                "deduction_guides": guides,
                "witnessed_base_members": base_members,
                "conditional_explicit": conditional_explicit,
                "source_names": source_names,
                "friend_template_grants": grants,
                "template_defaults": _encode_template_defaults(template_defaults),
                "class_template_arities": arities,
                "variable_alignment": alignment,
                "record_call_traits": traits,
                "constexpr": constexpr,
                "pack_index_values": pack_values,
                "enum_using_rows": enum_using,
                "designator_orders": orders,
                "deleted_declarations": deleted,
                "lambda_aliases": lambdas,
                "literal_values": literal_values,
                "deduced_returns": deduced_returns,
                **alias_evidence,
                "callback_noexcept": callback_noexcept,
                "inline_reach": inline_reach.to_json()
                if inline_reach is not None
                else None,
            },
            (),
        )
    return _with_semantics(
        root,
        mention_files,
        noexcept,
        concepts,
        template_defaults,
        alignment,
        traits,
        constexpr,
        arities,
        pack_values,
        enum_using,
        orders,
        deleted,
        lambdas,
        literal_values,
        deduced_returns,
        alias_evidence,
        callback_noexcept,
        guides,
        base_members,
        grants,
        conditional_explicit,
        inline_reach,
        source_names,
    )
