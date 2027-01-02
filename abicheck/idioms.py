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

"""Idiom & anti-pattern recognition over a :class:`SurfaceGraph` (ADR-025 A2).

Pure, deterministic recognisers that map a declaration to an :class:`IdiomTag`
carrying the idiom, a confidence, the *evidence* that matched, and the
idiom-specific proof fields the A4 anti-hiding guards need
(``layout_signature``, ``hidden_pointee``, ``definition_hidden``).

Recognition is computed on demand from the (already-persisted) declaration
graph, so the evidence the guards rely on is always available — there is no
lossy "tag-name only" persistence (ADR-025 D2.4 concern).

Crucially, ``OPAQUE_POINTER`` requires the type's *definition* to be hidden
from callers — incomplete in the public include closure — not merely that the
exported functions happen to pass it by pointer (ADR-025 D2.1). A complete
public type with private fields is observable (``sizeof``) and is **not**
opaque.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from .compare.vtable_evidence import castxml_operator_polymorphic_types
from .model import ParamKind, RecordType, resolved_fact_value
from .model.castxml_spelling_artifacts import is_castxml_opaque_function_type
from .model.change_catalog.kinds import ChangeKind
from .model.evidence_status import Confidence
from .model.fundamental_type import FUNDAMENTAL_KEYWORDS, is_fundamental_type_spelling
from .model.pointer_declarator import is_pointer_spelling as _is_pointer
from .model.source_graph_query import looks_like_system_name
from .model.source_name_table import TEMPLATE_ALIAS, family_rows
from .model.surface_facts import in_public_surface
from .model.synthetic_key import synthetic_ctor_owner
from .model.vocabulary import NON_PUBLIC_ORIGINS
from .policy.public_use_index import (
    PublicUseIndex,
    build_public_use_index,
    query_public_use,
)
from .policy.std_slot_identity import std_spelling
from .policy.type_spelling import strip_ptr as _strip_ptr
from .surface_graph import SurfaceGraph, records_by_leaf


class Idiom(StrEnum):
    """API idioms recognised from the declaration graph (ADR-025 D2.1)."""

    OPAQUE_POINTER = "opaque_pointer"  # definition hidden; only ever crossed by pointer
    PIMPL = "pimpl"  # complete wrapper holding one pointer to a hidden impl
    HANDLE = "handle"  # typedef of void* / fwd-declared struct ptr used as a token
    FACTORY = "factory"  # exported fn returning a pointer to a polymorphic/base type
    CREATE_DESTROY = "create_destroy"  # paired create_X / destroy_X lifecycle fns
    CALLBACK_ABI = "callback_abi"  # function-pointer-typed parameter (ABI-sensitive)


@dataclass(frozen=True)
class IdiomTag:
    """A recognised idiom plus the evidence that justifies it.

    ``evidence`` lists the matched edges/reasons (→ the A4 ledger's
    ``edges_matched``). The proof fields support the A4 both-snapshots guards:

    - ``definition_hidden`` — the type is incomplete in the public include
      closure (OPAQUE_POINTER load-bearing condition, D2.1).
    - ``layout_signature`` — the PIMPL/opaque wrapper's *own* layout, so a
      change to the wrapper itself is never demoted (D4.1 PIMPL guard).
    - ``hidden_pointee`` — identity of the PIMPL impl pointee.
    """

    idiom: Idiom
    confidence: Confidence
    evidence: list[str] = field(default_factory=list)
    layout_signature: str | None = None
    hidden_pointee: str | None = None
    definition_hidden: bool = False


_FUNC_PTR_RE = re.compile(r"\(\s*\*\s*\)|\(\s*\*[^)]*\)\s*\(")


_STDINT_RE = re.compile(
    r"^(u?int(_least|_fast)?(8|16|32|64|max|ptr)_t|size_t|ssize_t|ptrdiff_t)$"
)


def _is_builtin_type(pointee: str, *, c_profile: bool) -> bool:
    """True when *pointee* names a builtin/primitive (not an opaque user type).

    A typedef like ``int *`` / ``int32_t *`` is a pointer to a primitive, not an
    opaque handle token — so it must not be tagged HANDLE (ADR-027 review).
    """
    name = pointee.strip()
    if _STDINT_RE.fullmatch(name):
        return True
    if c_profile:
        return is_fundamental_type_spelling(name)
    return bool(name) and set(name.split()) <= FUNDAMENTAL_KEYWORDS


def _record_is_incomplete(rec: RecordType | None) -> bool:
    """True when *rec* is unknown or an incomplete (forward-declared) type.

    A type the parser never completed in the public translation unit is hidden
    from callers — they cannot ``sizeof`` or embed it (ADR-025 D2.1 cond. 1).
    An unknown name (no record at all) is likewise not observable here.
    """
    return rec is None or rec.is_opaque


def _layout_signature(rec: RecordType) -> str:
    """A stable string capturing the record's *own* observable layout."""
    fields = ";".join(f"{f.name}:{f.type}@{f.offset_bits}" for f in rec.fields)
    return f"size={rec.size_bits};align={rec.alignment_bits};fields={fields}"


def _record_is_opaque_candidate(rec: RecordType) -> bool:
    """The O(1), record-local half of the OPAQUE_POINTER conditions.

    Both are pre-existing necessary conditions -- a record failing either is
    rejected whatever the signature search would have said -- so evaluating
    them first is outcome-preserving and skips that search for every complete
    or public-field record.
    """
    # Load-bearing: the definition must be hidden in the public include closure.
    if not rec.is_opaque:
        return False
    # Every caller can complete a specialization that nothing instantiated.
    return not (
        rec.name.endswith(">") or any(f.access.name == "PUBLIC" for f in rec.fields)
    )


def _opaque_tag(index: PublicUseIndex, rec: RecordType) -> IdiomTag | None:
    """The OPAQUE_POINTER tag for an *already eligible* record."""
    referenced, only_pointer = query_public_use(index, rec.name)
    if not referenced or not only_pointer:
        return None
    return IdiomTag(
        idiom=Idiom.OPAQUE_POINTER,
        confidence=Confidence.HIGH,
        evidence=[
            f"{rec.name} is incomplete in the public surface",
            f"{rec.name} crossed only by pointer in public API",
        ],
        definition_hidden=True,
    )


def _recognise_pimpl(graph: SurfaceGraph, rec: RecordType) -> IdiomTag | None:
    # A complete wrapper with exactly one data member, a pointer to a hidden impl.
    if rec.is_opaque or len(rec.fields) != 1:
        return None
    field0 = rec.fields[0]
    if not _is_pointer(field0.type):
        return None
    pointee_name = _strip_ptr(field0.type)
    pointee, ambiguous = _resolve_pointee(graph, pointee_name)
    if ambiguous or not _record_is_incomplete(pointee):
        return None
    return IdiomTag(
        idiom=Idiom.PIMPL,
        confidence=Confidence.HIGH,
        evidence=[f"{rec.name} holds a single pointer to hidden impl {pointee_name}"],
        layout_signature=_layout_signature(rec),
        hidden_pointee=pointee_name,
    )


def _resolve_pointee(
    graph: SurfaceGraph, pointee: str
) -> tuple[RecordType | None, bool]:
    """Resolve a pointee type name to a record, flagging short-name ambiguity.

    Exact qualified identity wins. Otherwise the unqualified short name binds
    only when exactly one snapshot type carries it; if several types share the
    short name (e.g. ``ns1::Ctx`` + ``ns2::Ctx``), the reference is ambiguous —
    return ``(None, True)`` so callers never bind to whichever record
    ``types_by_name`` happened to store first (a typedef ``Ctx *`` might point
    at the complete ``ns2::Ctx``, not the incomplete ``ns1::Ctx`` — ADR-027
    review). A name no snapshot type carries is unknown / forward-declared:
    ``(None, False)``.
    """
    exact = graph.types_by_name.get(pointee)
    if exact is not None and (exact.qualified_name or exact.name) == pointee:
        return exact, False
    matches = records_by_leaf(graph.snapshot).get(pointee.rsplit("::", 1)[-1], [])
    qualified_matches = [r for r in matches if (r.qualified_name or r.name) == pointee]
    if len(qualified_matches) == 1:
        return qualified_matches[0], False
    if len(matches) == 1:
        return matches[0], False
    return (None, True) if matches else (None, False)


def _recognise_handle(graph: SurfaceGraph) -> dict[str, IdiomTag]:
    out: dict[str, IdiomTag] = {}
    c_profile = graph.snapshot.language_profile == "c"
    # A pointer to a known enumeration is a scalar pointer. The absence
    # of a record with that name is no evidence of an opaque structure.
    enum_names = {e.qualified_name or e.name for e in graph.snapshot.declarations.enums}
    # ``template <class T> using P = T *`` points to an argument, not a token.
    names = family_rows(graph.snapshot.cxx_source_names or {}, TEMPLATE_ALIAS)
    templates = {*names, *(name.rpartition("::")[2] for name in names)}
    for alias, target in sorted(graph.snapshot.declarations.typedefs.items()):
        if alias in templates:
            continue
        t = target.strip()
        # A function-pointer typedef is a callback, never an opaque token --
        # including castxml's pre-generation-16 ``FunctionType*`` spelling,
        # which would otherwise read as a pointer to an unknown record.
        if not _is_pointer(t) or _is_callback_type(t, {}):
            continue
        pointee = _strip_ptr(t)
        # void* token, or a pointer to a forward-declared / unknown struct.
        # Resolve by qualified identity; an ambiguous short name does not bind.
        rec, ambiguous = _resolve_pointee(graph, pointee)
        # A handle is an opaque *token*: void*, or a pointer to a type that is
        # genuinely incomplete (a known opaque record, or an unknown user type —
        # a forward-declared struct). A pointer to a builtin/primitive (e.g.
        # ``int *``, ``int32_t *``) is NOT an opaque handle, so excluding it
        # avoids a false ``handle_type_changed`` when its pointee width changes
        # (ADR-027 review). A *known but complete* record is likewise not a token,
        # and an ambiguous short-name pointee is not provably opaque so it is not
        # tagged (it may resolve to a complete type — ADR-027 review).
        is_token = pointee in ("void", "") or (
            not ambiguous
            and (rec is not None or pointee not in enum_names)
            and _record_is_incomplete(rec)
            and not _is_builtin_type(pointee, c_profile=c_profile)
        )
        if is_token:
            out[alias] = IdiomTag(
                idiom=Idiom.HANDLE,
                confidence=Confidence.MEDIUM if pointee != "void" else Confidence.HIGH,
                evidence=[f"typedef {alias} = {target} (opaque token)"],
                hidden_pointee=pointee or None,
                definition_hidden=True,
            )
    return out


def _recognise_factory(graph: SurfaceGraph) -> dict[str, IdiomTag]:
    """Tag a public function returning a pointer to a polymorphic type as a
    factory idiom (ADR-027 anti-pattern context, not a finding on its own).

    ADR-063 Phase 5B audit: single-snapshot, no old/new pair to gate --
    an uncollected ``vtable_fact`` on ``rec`` only makes ``rec_vtable`` read
    empty, which can only *withhold* a factory tag (under-detection), never
    fabricate one. Left on the collapsed ``resolved_fact_value`` read
    rather than converted to a direct ``FactStatus`` branch, matching the
    five single-snapshot aids the second 5B PR already closed this same way
    (``diff_stdlib_impl``/``diff_time64``/``idioms._collect_base_targets``/
    ``buildsource/header_graph``/``compare.surface_graph``).
    """
    out: dict[str, IdiomTag] = {}
    for fn in graph.snapshot.declarations.functions:
        if not in_public_surface(fn):
            continue
        if fn.return_pointer_depth < 1 and not _is_pointer(fn.return_type):
            continue
        pointee = _strip_ptr(fn.return_type)
        rec = graph.types_by_name.get(pointee) or graph.types_by_name.get(
            pointee.rsplit("::", 1)[-1]
        )
        rec_vtable = resolved_fact_value(rec.vtable_fact, []) if rec is not None else []
        if rec is not None and rec_vtable:
            out[fn.name] = IdiomTag(
                idiom=Idiom.FACTORY,
                confidence=Confidence.MEDIUM,
                evidence=[
                    f"{fn.name} returns {fn.return_type}* to polymorphic {pointee}"
                ],
                hidden_pointee=pointee,
            )
    return out


_CREATE_RE = re.compile(
    r"^(create|new|make|alloc)_?(?P<base>.+)$|^(?P<base2>.+?)_(new|create|alloc)$"
)
_DESTROY_RE = re.compile(
    r"^(destroy|free|delete|release)_?(?P<base>.+)$|^(?P<base2>.+?)_(free|destroy|delete|release)$"
)


def _lifecycle_base(name: str, pattern: re.Pattern[str]) -> str | None:
    m = pattern.match(name)
    if not m:
        return None
    return (m.group("base") or m.group("base2") or "").strip("_").lower() or None


def _recognise_create_destroy(graph: SurfaceGraph) -> dict[str, IdiomTag]:
    creators: dict[str, str] = {}
    destroyers: dict[str, str] = {}
    for name in graph.public_roots():
        base = _lifecycle_base(name, _CREATE_RE)
        if base:
            creators.setdefault(base, name)
        base = _lifecycle_base(name, _DESTROY_RE)
        if base:
            destroyers.setdefault(base, name)
    out: dict[str, IdiomTag] = {}
    for base, cname in creators.items():
        dname = destroyers.get(base)
        if dname:
            for who, partner in ((cname, dname), (dname, cname)):
                out[who] = IdiomTag(
                    idiom=Idiom.CREATE_DESTROY,
                    confidence=Confidence.MEDIUM,
                    evidence=[f"lifecycle pair: {cname} / {dname}"],
                    hidden_pointee=partner,
                )
    return out


def _is_opaque_callback_tag(spelling: str) -> bool:
    """Whether *spelling* is castxml's opaque ``FunctionType`` tag, possibly
    wrapped in pointer/reference/cv/array syntax.

    Anchored to the whole spelling, not a substring test: a real type such as
    ``MyFunctionTypeWrapper*``, ``FunctionTypeT`` or ``struct FunctionTypeHelper&``
    must not be read as the tag. Delegates to the predicate the semantic
    normalizer uses for the same castxml artifact
    (``model.castxml_spelling_artifacts``). Only castxml emits the tag, so the
    producer is fixed here.
    """
    return is_castxml_opaque_function_type(spelling, "castxml")


def _is_callback_type(type_str: str, typedefs: dict[str, str]) -> bool:
    """True when *type_str* is (or resolves to) a function-pointer parameter.

    Handles three encodings:
    - C declarator text ``void (*)(int)`` (hand-written / non-castxml dumpers),
    - castxml's ``FunctionType*`` rendering (``dumper_castxml._type_name`` emits
      the bare ``FunctionType`` tag for an unnamed function type behind a
      pointer), and
    - a typedef'd callback, where the parameter names an alias whose target is
      itself a function pointer (resolved through the typedef map).
    """
    if _FUNC_PTR_RE.search(type_str) or _is_opaque_callback_tag(type_str):
        return True
    base = _strip_ptr(type_str)
    seen: set[str] = set()
    while base in typedefs and base not in seen:
        seen.add(base)
        target = typedefs[base]
        if _FUNC_PTR_RE.search(target) or _is_opaque_callback_tag(target):
            return True
        base = _strip_ptr(target)
    return False


def _recognise_callbacks(graph: SurfaceGraph) -> dict[str, IdiomTag]:
    out: dict[str, IdiomTag] = {}
    typedefs = graph.snapshot.declarations.typedefs
    # One answer per distinct spelling for this pass: a large C API repeats a
    # few hundred parameter spellings across tens of thousands of functions
    # (MKL: 215 across 27.5k), and each answer walks the typedef chain
    # through the lock-guarded ``strip_ptr`` memo. Local to the call, so it
    # can never outlive *typedefs* or answer for another snapshot.
    is_callback: dict[str, bool] = {}
    for fn in graph.snapshot.declarations.functions:
        if not in_public_surface(fn):
            continue
        for p in fn.params:
            ptype = getattr(p, "type", "") or ""
            answer = is_callback.get(ptype)
            if answer is None:
                answer = is_callback[ptype] = _is_callback_type(ptype, typedefs)
            if answer:
                out.setdefault(
                    fn.name,
                    IdiomTag(
                        idiom=Idiom.CALLBACK_ABI,
                        confidence=Confidence.HIGH,
                        evidence=[
                            f"{fn.name} takes function-pointer parameter '{ptype}'"
                        ],
                    ),
                )
    return out


@dataclass(frozen=True)
class AntiPattern:
    """A single-snapshot anti-pattern finding (ADR-027 D2.2).

    ``kind`` is the :class:`ChangeKind` the finding maps to; ``evidence`` lists
    the graph edges that matched (for ``surface-report`` and the A4 ledger).
    """

    symbol: str
    kind: ChangeKind
    description: str
    evidence: list[str] = field(default_factory=list)


#: ``std::`` names that alias a fundamental type (or are a scoped enum over
#: one), plus ``std::max_align_t`` (``::max_align_t`` from ``<stddef.h>``: a
#: struct on glibc, ``long double`` on libc++, laid out by the platform C ABI
#: either way): passing them by value crosses no C++ library type, so clang's
#: ``std::size_t`` must read like castxml's ``unsigned long``, also in ``Slot<...>``.
_STD_SCALAR_ALIAS_RE = re.compile(
    r"(?<![\w:])(?:::)?std::(?:size_t|ptrdiff_t|nullptr_t|max_align_t|streamsize|streamoff"
    r"|byte|u?int(?:_least|_fast)?(?:8|16|32|64)_t|u?intmax_t|u?intptr_t)(?![\w:])"
)


def _is_std_by_value(type_str: str, pointer_depth: int, kind: ParamKind) -> bool:
    """True when *type_str* names a ``std::`` type crossed **by value**.

    A pointer/reference to a ``std::`` type is fine (only the pointer crosses
    the boundary); it is passing/returning the container itself that is fragile.
    A ``std::`` alias of a fundamental type is not a library type at all.
    """
    if "std::" not in _STD_SCALAR_ALIAS_RE.sub("", type_str):
        return False
    if pointer_depth >= 1 or _is_pointer(type_str) or "&" in type_str:
        return False
    if kind in (ParamKind.POINTER, ParamKind.REFERENCE, ParamKind.RVALUE_REF):
        return False
    return True


def _has_virtual_destructor(rec: RecordType) -> bool:
    """Heuristic: does *rec*'s vtable carry a destructor slot?

    Itanium mangles destructors with ``D0``/``D1``/``D2`` suffixes (GCC's
    DWARF additionally uses the unified ``D4``/``D5`` clones); MSVC uses
    ``??1`` / ``vector deleting destructor``; the castxml dumper falls back
    to a ``~Name`` entry because castxml Destructor elements carry no
    mangled attribute. A polymorphic type whose vtable has no destructor
    slot has a non-virtual destructor — deleting through a base pointer
    is UB.

    ADR-063 Phase 5B audit: single-snapshot, called only from
    ``_detect_non_virtual_dtor`` below, itself already gated on a non-empty
    ``vtable`` before calling here (so this function only ever runs on a
    record whose vtable evidence already read as populated). An uncollected
    ``vtable_fact`` here can only read as "no destructor slot found," which
    that caller already treats as *possible* absence of a virtual
    destructor, not confirmed — see its own note.
    """
    vtable = resolved_fact_value(rec.vtable_fact, [])
    for entry in vtable:
        if entry.startswith("~"):
            return True
        if _MSVC_DTOR_RE.search(entry):
            return True
        if _is_itanium_dtor_symbol(entry):
            return True
    return False


_MSVC_DTOR_RE = re.compile(r"\?\?1|deleting destructor")


def _skip_source_name(entry: str, i: int) -> int:
    """Skip a length-prefixed ``<source-name>`` starting at ``entry[i]``; return the next index."""
    # <source-name> ::= <decimal length> <identifier> — skip whole.
    # Vtable entries can originate from untrusted snapshots or DWARF linkage
    # names.  Accumulate the length incrementally instead of calling int() on
    # the complete digit run, because Python rejects very long decimal strings
    # once the integer-string conversion guard is exceeded.  Any declared name
    # length beyond the remaining mangling consumes the rest of the entry.
    n = len(entry)
    j = i
    name_len = 0
    while j < n and entry[j].isdigit():
        name_len = name_len * 10 + (ord(entry[j]) - ord("0"))
        j += 1
        if name_len >= n - j:
            return n
    return min(n, j + name_len)


def _skip_substitution(entry: str, i: int) -> int:
    """Skip an ``S`` substitution (2-char std abbrev or ``S<seq-id>_``) starting at ``entry[i]``."""
    n = len(entry)
    nxt = entry[i + 1] if i + 1 < n else ""
    if nxt in "abdiost":
        return i + 2
    j = i + 1
    while j < n and entry[j] != "_":
        j += 1
    return j + 1


def _skip_template_args(entry: str, i: int) -> int:
    """Skip the balanced template-argument group opened by the ``I`` at ``entry[i]``."""
    # Template args: skip the balanced group. I (args), N (nested
    # names), and F (function types) all nest and close with E;
    # length-prefixed names, substitutions, and L…E literals are
    # skipped whole so their bytes can't be misread as structural
    # I/N/F/E tokens.
    n = len(entry)
    depth = 1
    j = i + 1
    while j < n and depth:
        cj = entry[j]
        if cj.isdigit():
            j = _skip_source_name(entry, j)
        elif cj == "S":
            j = _skip_substitution(entry, j)
        elif cj == "L":  # literal: L <type> <value> E
            while j < n and entry[j] != "E":
                j += 1
            j += 1
        elif cj in "INF":
            depth += 1
            j += 1
        elif cj == "E":
            depth -= 1
            j += 1
        else:
            j += 1
    return j


def _is_itanium_dtor_symbol(entry: str) -> bool:
    """True when *entry* mangles a destructor clone (``D0``–``D5``).

    Structural walk of the Itanium ``<nested-name>``: length-prefixed source
    names are skipped whole, so a member *named* ``D4`` (``_ZN1C2D4Ev`` —
    the ``D4`` sits behind a ``2`` length prefix) is never mistaken for a
    destructor; the ``D<digit>`` token is only recognised at a real
    production boundary, after the class-name components.
    """
    if not entry.startswith("_ZN"):
        return False
    i, n = 3, len(entry)
    while i < n:
        ch = entry[i]
        if ch.isdigit():
            i = _skip_source_name(entry, i)
            continue
        if ch in "rVKRO":  # CV / ref qualifiers of the nested-name
            i += 1
            continue
        if ch == "B":
            # ABI tag: B <source-name>, may repeat (_ZN1CB1XD1Ev). Step over
            # the marker; the following length-prefixed tag name is skipped
            # by the digit branch on the next iteration.
            i += 1
            continue
        if ch == "S":  # substitution: 2-char std abbrev or S<seq-id>_
            i = _skip_substitution(entry, i)
            continue
        if ch == "I":
            i = _skip_template_args(entry, i)
            continue
        # Structural position: a destructor clone is D<digit> here.
        return ch == "D" and i + 1 < n and entry[i + 1].isdigit()
    return False


def _detect_stl_by_value(graph: SurfaceGraph) -> list[AntiPattern]:
    """Collect PUBLIC_API_EXPOSES_STL_BY_VALUE findings for every public function."""
    found: list[AntiPattern] = []
    for fn in graph.snapshot.declarations.functions:
        if not in_public_surface(fn):
            continue
        if looks_like_system_name(synthetic_ctor_owner(fn.mangled) or fn.mangled):
            continue  # A member of ``std::map`` that a header instantiates.
        hits: list[str] = []
        ret = std_spelling(fn.return_type, fn.return_type_identities_fact)
        if _is_std_by_value(ret, fn.return_pointer_depth, ParamKind.VALUE):
            hits.append(f"returns {ret} by value")
        for p in fn.params:
            ptype = std_spelling(getattr(p, "type", "") or "", p.type_identities_fact)
            if _is_std_by_value(ptype, getattr(p, "pointer_depth", 0), p.kind):
                hits.append(f"parameter {p.name!r} is {ptype} by value")
        if hits:
            found.append(
                AntiPattern(
                    symbol=fn.name,
                    kind=ChangeKind.PUBLIC_API_EXPOSES_STL_BY_VALUE,
                    description=(
                        f"public function {fn.name} crosses the ABI boundary with "
                        f"a std:: type by value ({'; '.join(hits)})"
                    ),
                    evidence=hits,
                )
            )
    return found


def _build_type_name_index(
    graph: SurfaceGraph,
) -> tuple[set[str], dict[str, list[str]]]:
    """Return (all_type_names, by_short) for unambiguous type-name resolution.

    Resolve every base/factory target spelling to a *specific* snapshot type
    (exact qualified name, or short name only when unambiguous), so a factory
    returning ns1::Base* never tags an unrelated ns2::Base that merely shares a
    short name (ADR-027 review). Unresolvable / ambiguous targets are dropped.
    """
    all_type_names = {rec.name for rec in graph.snapshot.declarations.types}
    by_short: dict[str, list[str]] = {}
    for n in all_type_names:
        by_short.setdefault(n.rsplit("::", 1)[-1], []).append(n)
    return all_type_names, by_short


def _resolve_type_name(
    spelling: str,
    all_type_names: set[str],
    by_short: dict[str, list[str]],
) -> str | None:
    """Return the unique qualified name for *spelling*, or ``None`` if ambiguous/unknown."""
    if spelling in all_type_names:
        return spelling
    cands = by_short.get(spelling.rsplit("::", 1)[-1], [])
    return cands[0] if len(cands) == 1 else None


def _collect_base_targets(
    graph: SurfaceGraph,
    all_type_names: set[str],
    by_short: dict[str, list[str]],
) -> set[str]:
    """Gather fully-qualified names of types used as a base by public-surface records.

    Only count a base when the *deriving* type is on the public surface
    (ADR-027 review). A polymorphic Base inherited solely by a private /
    system / generated record is not a public ABI risk; counting it would
    also let that private-inheritance evidence pre-exist in old and wrongly
    suppress a *newly introduced* public factory risk for the same Base in
    _emit_new_antipatterns(). When no public-header set was supplied every
    record is UNKNOWN, which is treated as in-surface (no behaviour change).

    ADR-063 Phase 5B audit note: ``bases_fact`` stays on the plain
    ``resolved_fact_value(..., [])`` bridge deliberately. This is a
    single-snapshot (ADR-027 "surface-report") anti-pattern scan, not an
    old/new comparison — a ``bases_fact`` evidence gap here only shrinks
    ``base_targets``, which can miss a real
    ``POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR`` (a false negative) but can never
    fabricate one, so it carries none of the two-sided fabrication risk
    :func:`~abicheck.compare.fact_comparison.compare_facts` exists to gate.
    """
    base_targets: set[str] = set()
    for rec in graph.snapshot.declarations.types:
        if rec.origin in NON_PUBLIC_ORIGINS:
            continue
        bases = resolved_fact_value(rec.bases_fact, [])
        for b in bases:
            resolved = _resolve_type_name(b, all_type_names, by_short)
            if resolved is not None:
                base_targets.add(resolved)
    return base_targets


def _collect_factory_targets(
    graph: SurfaceGraph,
    all_type_names: set[str],
    by_short: dict[str, list[str]],
) -> set[str]:
    """Gather fully-qualified names of types returned by pointer from public functions."""
    factory_targets: set[str] = set()
    for fn in graph.snapshot.declarations.functions:
        if not in_public_surface(fn):
            continue
        if fn.return_pointer_depth >= 1 or _is_pointer(fn.return_type):
            resolved = _resolve_type_name(
                _strip_ptr(fn.return_type), all_type_names, by_short
            )
            if resolved is not None:
                factory_targets.add(resolved)
    return factory_targets


def _detect_non_virtual_dtor(
    graph: SurfaceGraph,
    base_targets: set[str],
    factory_targets: set[str],
) -> list[AntiPattern]:
    """Collect POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR findings.

    ADR-063 Phase 5B audit: single-snapshot (an ADR-027 anti-pattern scan
    over one already-produced snapshot, not an old/new pair), so an
    uncollected ``vtable_fact`` on ``rec`` can only shrink ``vtable`` to
    ``[]`` and skip this record entirely -- a *missed*
    ``POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR``, never a fabricated one. Same
    under-detection-only shape the second 5B PR already closed for
    ``idioms._collect_base_targets``, left on the collapsed
    ``resolved_fact_value`` read for the same reason.
    """
    found: list[AntiPattern] = []
    operator_types = (
        castxml_operator_polymorphic_types(graph.snapshot)
        if graph.snapshot.ast_producer == "castxml"
        else frozenset()
    )
    for rec in graph.snapshot.declarations.types:
        vtable = resolved_fact_value(rec.vtable_fact, [])
        # A legacy empty CastXML sequence still recorded destructors.
        # A retained virtual operator proves polymorphism independently.
        if not vtable and (rec.qualified_name or rec.name) not in operator_types:
            continue
        used_as_base = rec.name in base_targets
        used_as_factory = rec.name in factory_targets
        if not (used_as_base or used_as_factory):
            continue
        if _has_virtual_destructor(rec):
            continue
        role = "base class" if used_as_base else "factory return"
        found.append(
            AntiPattern(
                symbol=rec.name,
                kind=ChangeKind.POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR,
                description=(
                    f"polymorphic type {rec.name} (used as {role}) has a vtable "
                    f"but no virtual destructor — delete through base is UB"
                ),
                evidence=[f"{rec.name} has vtable, no destructor slot; role={role}"],
            )
        )
    return found


def detect_antipatterns(graph: SurfaceGraph) -> list[AntiPattern]:
    """Recognise single-snapshot anti-patterns over *graph* (ADR-027 D2.2).

    Returns the deterministic, order-stable list of RISK-level anti-patterns:
    public functions exposing ``std::`` types by value, and polymorphic types
    (used as a base or factory return) lacking a virtual destructor.
    """
    found: list[AntiPattern] = _detect_stl_by_value(graph)

    # POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR — build name indexes, collect targets,
    # then flag vtable types with no virtual destructor.
    all_type_names, by_short = _build_type_name_index(graph)
    base_targets = _collect_base_targets(graph, all_type_names, by_short)
    factory_targets = _collect_factory_targets(graph, all_type_names, by_short)
    found += _detect_non_virtual_dtor(graph, base_targets, factory_targets)

    return sorted(found, key=lambda a: (a.kind.value, a.symbol))


def recognise_idioms(graph: SurfaceGraph) -> dict[str, list[IdiomTag]]:
    """Recognise all idioms in *graph*, keyed by declaration name.

    Deterministic and order-stable: the returned dict and every tag list are
    sorted, so identical snapshots always produce identical results.
    """
    tags: dict[str, list[IdiomTag]] = {}

    def add(name: str, tag: IdiomTag | None) -> None:
        if tag is not None:
            tags.setdefault(name, []).append(tag)

    # Built at most once, and only when some record is actually eligible -- a
    # snapshot with no opaque record never pays for it. Local to this call, so
    # it is released with the frame.
    index: PublicUseIndex | None = None
    for rec in graph.snapshot.declarations.types:
        if _record_is_opaque_candidate(rec):
            if index is None:
                index = build_public_use_index(graph.snapshot.declarations.functions)
            add(rec.name, _opaque_tag(index, rec))
        add(rec.name, _recognise_pimpl(graph, rec))

    for collector in (
        _recognise_handle,
        _recognise_factory,
        _recognise_create_destroy,
        _recognise_callbacks,
    ):
        for name, tag in collector(graph).items():
            add(name, tag)

    return {
        name: sorted(tag_list, key=lambda t: t.idiom.value)
        for name, tag_list in sorted(tags.items())
    }
