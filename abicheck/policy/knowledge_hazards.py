# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Single-version hazard lint: witnessed build-option hazards in one build (ADR-098 D5).

A ``surface`` rule in the knowledge pack names a predicate over one snapshot
(``conditions.surface_has``). When a public record of the candidate holds a
member the predicate matches, the record's size depends on a build option
that real compiler runs witnessed changing it, and this module reports one
``BUILD_CONFIG_LAYOUT_HAZARD`` per record and rule, marked
``candidate_side_enrichment`` like every other candidate-only finding of a
``compare --no-baseline`` audit.

The predicates read the member's type spelling only through the language's
own vocabulary: the fundamental keywords ``wchar_t`` and ``long double``, and
the ``std`` namespace, which the standard reserves. A member reached through
a typedef or a nested record is not seen, so the lint is a lower bound. An
enum without a fixed underlying type (the ``-fshort-enums`` hazard) is not
linted: a snapshot does not record whether an underlying type was written.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.entities import RecordType, TypeField
from abicheck.model.fundamental_type import (
    CV_QUALIFIER_TOKENS,
    is_fundamental_type_spelling,
)
from abicheck.model.knowledge.rules import KnowledgePack, Rule
from abicheck.model.name_heuristics import (
    NameHeuristicEffect,
    register_name_heuristic,
)
from abicheck.model.qualified_name_split import split_top_level_scopes
from abicheck.model.snapshot import AbiSnapshot
from abicheck.model.specialization_spelling import specialized_template
from abicheck.model.type_spelling_resolve import (
    TypeResolver,
    record_key,
    scope_of as enclosing_scope,
)
from abicheck.policy.knowledge_predictions import (
    Toolchain,
    applies,
    scope_of,
    snapshot_toolchain,
)
from abicheck.policy.public_surface_closure import resolve_public_surface

#: libstdc++ templates whose layout ``-D_GLIBCXX_DEBUG`` was witnessed changing
#: (``abiforge/run/knowledge_witness.py``); ``string`` and ``array`` were
#: witnessed unchanged and are deliberately absent.
LIBSTDCXX_DEBUG_TEMPLATES: frozenset[str] = frozenset(
    {
        "vector",
        "list",
        "forward_list",
        "deque",
        "map",
        "multimap",
        "set",
        "multiset",
        "unordered_map",
        "unordered_multimap",
        "unordered_set",
        "unordered_multiset",
    }
)
#: Inline namespaces libstdc++ places its containers in. libc++'s ``__1`` is
#: not here: ``_GLIBCXX_DEBUG`` does not touch libc++.
_LIBSTDCXX_INLINE_NAMESPACES = frozenset({"__cxx11", "__debug", "__cxx1998"})

#: ``ElfMetadata.machine`` -> the pack's arch vocabulary.
_ELF_ARCH: Mapping[str, str] = {"EM_X86_64": "x86_64", "EM_AARCH64": "aarch64"}


def _value_tokens(spelling: str) -> frozenset[str] | None:
    """The keywords of a by-value fundamental member, or ``None``.

    A pointer or reference member keeps its size whatever the pointee is, so
    it never carries the hazard.
    """
    if not is_fundamental_type_spelling(spelling):
        return None
    if any(ch in spelling for ch in "*&("):
        return None
    words = spelling.replace("[", " ").replace("]", " ").split()
    return frozenset(w for w in words if w not in CV_QUALIFIER_TOKENS)


def wchar_in_layout(spelling: str) -> bool:
    tokens = _value_tokens(spelling)
    return tokens is not None and "wchar_t" in tokens


def long_double_in_layout(spelling: str) -> bool:
    tokens = _value_tokens(spelling)
    return tokens is not None and {"long", "double"} <= tokens


def _drop_array_bounds(text: str) -> str:
    """*text* cut at its first ``[`` outside ``<...>``/``(...)``: the
    declarator's array bounds, never a template argument's."""
    depth = 0
    for index, ch in enumerate(text):
        if ch in "<(":
            depth += 1
        elif ch in ">)":
            depth -= 1
        elif ch == "[" and depth == 0:
            return text[:index].rstrip()
    return text


def _outer_value_type(spelling: str) -> str:
    """*spelling* without top-level ``const``/``volatile`` and array bounds.

    A ``const std::vector<int>`` or ``std::vector<int>[2]`` member embeds the
    container by value just as the bare spelling does.
    """
    text = _drop_array_bounds(spelling.strip())
    words = text.split(" ")
    while words and words[0] in CV_QUALIFIER_TOKENS:
        words.pop(0)
    while words and words[-1] in CV_QUALIFIER_TOKENS:
        words.pop()
    return " ".join(words)


def _libstdcxx_container_spelling(spelling: str) -> bool:
    template = specialized_template(_outer_value_type(spelling))
    if template is None:
        return False
    scopes = split_top_level_scopes(template)
    return (
        len(scopes) >= 2
        and scopes[0] == "std"
        and scopes[-1] in LIBSTDCXX_DEBUG_TEMPLATES
        and all(s in _LIBSTDCXX_INLINE_NAMESPACES for s in scopes[1:-1])
    )


#: The member's spelling names a libstdc++ container: ``std`` and libstdc++'s
#: own inline namespaces are the documented interface, so the name is the
#: evidence. The result only routes a record to review as an advisory risk.
_LIBSTDCXX_CONTAINER = register_name_heuristic(
    "libstdcxx_debug_container",
    owner=__name__,
    effect=NameHeuristicEffect.ROUTE_TO_REVIEW,
    description=(
        "a member spelled as a libstdc++ container whose layout "
        "-D_GLIBCXX_DEBUG was witnessed changing; reported as an advisory "
        "BUILD_CONFIG_LAYOUT_HAZARD only"
    ),
    matcher=_libstdcxx_container_spelling,
    vocabularies=("LIBSTDCXX_DEBUG_TEMPLATES", "_LIBSTDCXX_INLINE_NAMESPACES"),
)


def libstdcxx_debug_container_in_layout(spelling: str) -> bool:
    return _LIBSTDCXX_CONTAINER.matches(spelling)


#: ``conditions.surface_has`` names -> member-type predicates.
SURFACE_PREDICATES: Mapping[str, Callable[[str], bool]] = {
    "wchar_in_layout": wchar_in_layout,
    "long_double_in_layout": long_double_in_layout,
    "libstdcxx_debug_container_in_layout": libstdcxx_debug_container_in_layout,
}


def snapshot_platforms(snapshot: AbiSnapshot) -> frozenset[str]:
    """Binary formats the candidate carries."""
    present = {"elf": snapshot.elf, "pe": snapshot.pe, "macho": snapshot.macho}
    return frozenset(name for name, meta in present.items() if meta is not None)


def snapshot_arch(snapshot: AbiSnapshot) -> str | None:
    """The candidate's architecture in the pack's vocabulary, when known."""
    if snapshot.elf is None:
        return None
    return _ELF_ARCH.get(snapshot.elf.machine)


def _rule_applies(rule: Rule, snapshot: AbiSnapshot, toolchain: Toolchain) -> bool:
    if not applies(rule, snapshot_platforms(snapshot)):
        return False
    if scope_of(rule, toolchain) == "out_of_scope":
        return False
    arches = rule.conditions.get("arch", ())
    return not arches or snapshot_arch(snapshot) in arches


def _field_spellings(
    resolver: TypeResolver, record: RecordType, field: TypeField
) -> tuple[str, ...]:
    """The member's spelling, plus the record it names when that is proven.

    castxml and DWARF spell a member by its bare leaf (``vector<int>``), not
    ``std::vector<int>``; the record the slot names carries the qualified
    identity, so the predicates see both.
    """
    fact = field.type_identities_fact
    identities = (
        tuple(fact.value) if fact is not None and fact.is_present and fact.value else ()
    )
    value = _outer_value_type(field.type)
    resolved = resolver.resolve(value, enclosing_scope(record_key(record)), identities)
    return (field.type,) if resolved == value else (field.type, resolved)


#: ADR-098 D8: a scope other than ``witnessed`` is said in the finding.
_SCOPE_NOTES: Mapping[str, str] = {
    "extrapolated": " This build's compiler version was not among the witnessed ones.",
    "unknown": " The build's compiler or its version is not recorded, so the witnessed toolchains may not cover it.",
}


def hazard_findings(pack: KnowledgePack, snapshot: AbiSnapshot) -> list[Change]:
    """One finding per public record and ``surface`` rule whose predicate matches."""
    out: list[Change] = []
    toolchain = snapshot_toolchain(snapshot)
    surface = resolve_public_surface(snapshot)
    records = [
        r
        for r in snapshot.declarations.types
        if not r.is_opaque
        and (not surface.resolvable or r.name in surface.public_types)
    ]
    resolver = TypeResolver(snapshot.declarations.types)
    for rule in pack.rules:
        if rule.trigger_form != "surface" or not _rule_applies(
            rule, snapshot, toolchain
        ):
            continue
        predicates = [
            SURFACE_PREDICATES[name]
            for name in rule.conditions.get("surface_has", ())
            if name in SURFACE_PREDICATES
        ]
        if not predicates:
            continue
        scope = _SCOPE_NOTES.get(scope_of(rule, toolchain), "")
        for record in records:
            members = [
                f"{f.name} ({f.type})"
                for f in record.fields
                if any(
                    pred(spelling)
                    for spelling in _field_spellings(resolver, record, f)
                    for pred in predicates
                )
            ]
            if not members:
                continue
            change = Change(
                kind=ChangeKind.BUILD_CONFIG_LAYOUT_HAZARD,
                symbol=record.name,
                description=(
                    f"{record.name} holds {', '.join(members)}: a build option "
                    f"real compiler runs witnessed changing such a member can "
                    f"change this record's layout (rule {rule.id}).{scope} "
                    f"{rule.remedy}"
                ),
                old_value=None,
                new_value=rule.id,
            )
            change.candidate_side_enrichment = True
            out.append(change)
    return out
