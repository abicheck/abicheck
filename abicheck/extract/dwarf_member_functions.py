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

"""C++ member functions in a DWARF-only snapshot.

A member function's DWARF is split in two. The class holds its *declaration*
(``DW_AT_declaration``, with the name, linkage name, virtuality, vtable slot
and an artificial ``this`` parameter); the definition sits outside the class
and names it through ``DW_AT_specification`` (a concrete constructor or
destructor instance goes through ``DW_AT_abstract_origin`` first), usually
with no ``DW_AT_name`` of its own. A namespace-scope function declared in a
header has the same split.

This module gives the walker what it needs to record them:

* :class:`MemberScopes` remembers each declaration's scope as the walk
  passes it, so a definition met later resolves its class scope without a
  parent walk; a definition met *before* its declaration is deferred and
  retried at the end of the compile unit.
* :func:`member_declaration` follows a definition to its declaration.
* :func:`member_qualifiers` reads the cv- and ref-qualifiers of the implicit
  object parameter, which the mangled name encodes (``_ZNK``) but the
  declaration carries only as the ``this`` pointer's pointee type.
* :func:`is_pure_virtual_declaration`: a pure virtual has no definition, so
  its declaration is the only DIE there is; it is recognized by
  ``DW_VIRTUALITY_pure_virtual``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Container, Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from ..dwarf_utils import attr_bool, attr_int, attr_str, resolve_die_ref
from ..model.export_index import ExportMatch
from ..model.fact import Fact
from ..model.identity import Record
from ..model.mangled_name import itanium_scope_components
from ..model.name_decoration.itanium_structors import complete_object_spelling
from .dwarf_optimizer_units import written_by_optimizer

__all__ = [
    "MemberQualifiers",
    "MemberScopes",
    "append_virtual_method",
    "class_vtable_symbol",
    "chained_linkage_name",
    "explicit_specifier",
    "producer_records_pure_virtuality",
    "record_is_abstract",
    "slot_is_pure",
    "qualifiers_in_scope",
    "is_member_scope",
    "is_pure_virtual_declaration",
    "is_unemitted_structor",
    "linkage_name",
    "member_declaration",
    "member_pointer_qualifiers",
    "member_qualifiers",
    "parameter_dies",
    "typed_link",
    "vtable_slot",
]

#: ``DW_AT_virtuality`` value of a pure virtual (DWARF ``DW_VIRTUALITY_pure_virtual``).
_PURE_VIRTUAL = 2
_CV_TAGS = {"DW_TAG_const_type": "const", "DW_TAG_volatile_type": "volatile"}
#: Origin/specification links a definition may chain through to its declaration.
_LINKS = ("DW_AT_abstract_origin", "DW_AT_specification")
_MAX_HOPS = 4


def linkage_name(die: Any) -> str:
    """The DIE's own linkage (mangled) name, ``""`` when it carries none."""
    return attr_str(die, "DW_AT_linkage_name") or attr_str(
        die, "DW_AT_MIPS_linkage_name"
    )


def member_declaration(die: Any, CU: Any) -> Any | None:
    """The in-class declaration a nameless member definition refers to, or
    ``None`` when *die* names no declaration (or the chain is broken).

    An abstract instance (``DW_AT_inline``, the out-of-line template a
    concrete constructor instance points at) is not itself a definition,
    whatever the attribute's value: GCC writes ``DW_INL_not_inlined`` on the
    abstract root of a constructor or destructor (``_ZN1SD4Ev``), which DWARF 5
    Table 3.4 would read as no attribute at all.
    """
    if "DW_AT_inline" in die.attributes:
        return None
    current = die
    for _ in range(_MAX_HOPS):
        link = next((a for a in _LINKS if a in current.attributes), None)
        if link is None:
            break
        try:
            current = resolve_die_ref(current, link, CU)
        except Exception:  # noqa: BLE001 -- a broken ref is no declaration
            return None
    if current is die or not attr_bool(current, "DW_AT_declaration"):
        return None
    return current


def chained_linkage_name(die: Any, CU: Any) -> str:
    """*die*'s linkage name, else the nearest one along its origin and
    specification chain (a concrete instance names itself; an out-of-line
    definition usually leaves it on the declaration)."""
    return next(filter(None, map(linkage_name, link_chain(die, CU))), "")


def link_chain(die: Any, CU: Any) -> Iterator[Any]:
    """*die*, then every DIE along its origin and specification links.

    One attribute may sit on any of them: an LTO partition's instance points
    at the abstract instance in another unit, which points at the declaration.
    """
    current = die
    for _ in range(_MAX_HOPS + 1):
        yield current
        link = next((a for a in _LINKS if a in current.attributes), None)
        if link is None:
            return
        try:
            current = resolve_die_ref(current, link, CU)
        except Exception:  # noqa: BLE001 -- the rest of the chain is unknown
            return


def typed_link(die: Any, CU: Any) -> Any:
    """The nearest DIE of *die*'s chain that states a type, else *die*."""
    return next((d for d in link_chain(die, CU) if "DW_AT_type" in d.attributes), die)


def is_unemitted_structor(
    die: Any, mangled: str, match: ExportMatch, exports: Container[str]
) -> bool:
    """Recognize an addressless abstract GCC variant of an exported ctor/dtor.

    The base-object variant may have a DIE without emitted code. Its shared
    demangled name then matches the real complete-object export.
    """
    if (
        match is not ExportMatch.DEMANGLED
        or "DW_AT_abstract_origin" not in die.attributes
    ):
        return False
    # GCC's link-time units also name an instance by the unified C4 or D4.
    head, unified, tail = mangled.rpartition("C4E" if "C4E" in mangled else "D4E")
    complete = complete_object_spelling(mangled) or f"{head}{unified[:1]}1E{tail}"
    return complete in exports and die.attributes.keys().isdisjoint(
        ("DW_AT_low_pc", "DW_AT_entry_pc", "DW_AT_ranges")
    )


#: A DIE's own parameters and whether it takes ``...``, by DIE offset.
ParameterMemo = dict[int, tuple[list[Any], bool]]


def parameters_and_variadic(
    die: Any, CU: Any, memo: ParameterMemo | None = None
) -> tuple[list[Any], bool | None]:
    """*die*'s declared parameters, and whether it takes ``...``
    (a ``DW_TAG_unspecified_parameters`` child); ``None`` when *CU* cannot say.

    GCC's link-time optimizer writes instances with no children beside the one
    that has the code, and an optimized instance may leave out a parameter it
    dropped. The function still takes it: the DIE an instance links to says so.
    An instance's list is therefore read together with its chain's, and the
    longest one is the declaration's. *memo* keeps what a DIE lists, so an
    origin several instances share has its children walked once.
    """
    params: list[Any] = []
    variadic: bool | None = None if written_by_optimizer(CU) else False
    linked = "DW_AT_abstract_origin" in die.attributes
    for source in link_chain(die, CU) if linked else (die,):
        if memo is None:
            listed, takes_more = _listed_parameters(source, CU)
        else:
            if source.offset not in memo:
                memo[source.offset] = _listed_parameters(source, CU)
            listed, takes_more = memo[source.offset]
        variadic = takes_more or variadic
        if len(listed) > len(params):
            params = listed
    return params, variadic


def _listed_parameters(die: Any, CU: Any) -> tuple[list[Any], bool]:
    """What *die* itself lists, in one pass over its children."""
    tags: set[Any] = set()
    listed = list(parameter_dies(die, CU, observe=lambda c: tags.add(c.tag)))
    return listed, "DW_TAG_unspecified_parameters" in tags


def parameter_dies(
    die: Any, CU: Any, observe: Callable[[Any], object] | None = None
) -> Iterator[Any]:
    """*die*'s declared parameters, artificial ones (``this``) left out.

    A concrete instance's parameter usually carries only
    ``DW_AT_abstract_origin``: its name, type and artificial flag are on the
    abstract instance's parameter, which is yielded in its place. The
    artificial flag is read from either DIE, since a concrete parameter may
    repeat its type without repeating the flag.
    """
    for child in die.iter_children():
        if observe is not None:
            observe(child)
        if child.tag != "DW_TAG_formal_parameter":
            continue
        if "DW_AT_abstract_origin" not in child.attributes:
            if not attr_bool(child, "DW_AT_artificial"):
                yield child
        elif not any(attr_bool(d, "DW_AT_artificial") for d in link_chain(child, CU)):
            yield typed_link(child, CU)


#: ``DW_OP_constu``: the one operation GCC and clang write in
#: ``DW_AT_vtable_elem_location`` (``[0x10, <uleb128 slot>]``).
_DW_OP_CONSTU = 0x10
#: Forms that make a location attribute a location-list offset: ``sec_offset``
#: and ``loclistx`` from DWARF 4/5, and ``data4``/``data8`` in DWARF 2/3.
_LOCATION_LIST_FORMS = frozenset(
    {"DW_FORM_sec_offset", "DW_FORM_loclistx", "DW_FORM_data4", "DW_FORM_data8"}
)


def vtable_slot(die: Any) -> int | None:
    """The vtable slot *die*'s ``DW_AT_vtable_elem_location`` names, ``None``
    when absent or written as any expression other than one ``DW_OP_constu``
    (an unknown slot, never slot 0)."""
    attr = die.attributes.get("DW_AT_vtable_elem_location")
    if attr is None:
        return None
    value = attr.value
    if getattr(attr, "form", None) in _LOCATION_LIST_FORMS:  # a list, not a slot
        return None
    if isinstance(value, int):  # a constant form
        return value
    ops = list(value) if isinstance(value, (list, tuple, bytes)) else []
    if len(ops) < 2 or ops[0] != _DW_OP_CONSTU:
        return None
    slot, shift = 0, 0
    for i, byte in enumerate(ops[1:], start=1):
        slot |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return slot if i == len(ops) - 1 else None
    return None


def is_pure_virtual_declaration(die: Any) -> bool:
    """Whether *die* is an in-class declaration the producer marked pure
    virtual (its only DIE: a pure virtual has no definition)."""
    return attr_bool(die, "DW_AT_declaration") and (
        attr_int(die, "DW_AT_virtuality") == _PURE_VIRTUAL
    )


def append_virtual_method(child: Any, vtable: list[str]) -> None:
    """Append the mangled name of a virtual ``DW_TAG_subprogram`` to *vtable*.

    No-op when the subprogram is not virtual or has no usable name.
    """
    if attr_int(child, "DW_AT_virtuality") > 0:
        name = (
            attr_str(child, "DW_AT_linkage_name")
            or attr_str(child, "DW_AT_MIPS_linkage_name")
            or attr_str(child, "DW_AT_name")
        )
        if name:
            vtable.append(name)


def producer_records_pure_virtuality(top_die: Any) -> bool:
    """Whether the compile unit's producer marks a pure virtual
    ``DW_VIRTUALITY_pure_virtual``.

    clang does. GCC writes ``DW_VIRTUALITY_virtual`` for a pure virtual too
    (checked against gcc 13), so from its DWARF the absence of a pure member
    proves nothing -- only its presence would, and it never appears.
    """
    producer = top_die.attributes.get("DW_AT_producer") if top_die is not None else None
    value = getattr(producer, "value", b"") or b""
    text = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
    return "clang" in text


def class_vtable_symbol(scope: list[str] | tuple[str, ...]) -> str | None:
    """``_ZTV<class>`` of the class named by its qualified components, or
    ``None`` unless every component is a plain identifier (no template)."""
    if not scope or not all(c.isidentifier() for c in scope):
        return None
    enc = "".join(f"{len(c)}{c}" for c in scope)
    return f"_ZTV{enc}" if len(scope) == 1 else f"_ZTVN{enc}E"


def _vtable_symbol(member_mangled: str) -> str | None:
    """``_ZTV<class>`` for the class a member's Itanium mangling names."""
    comps = itanium_scope_components(member_mangled) if member_mangled else None
    return class_vtable_symbol(comps[:-1]) if comps and len(comps) > 1 else None


def slot_is_pure(die: Any, pure_slots: Mapping[str, frozenset[int]]) -> bool:
    """Whether *die*'s vtable slot holds ``__cxa_pure_virtual`` in its class's
    emitted vtable (``extract.elf_pure_virtual_slots``): the binary's record
    of a pure virtual, which GCC's DWARF does not carry."""
    if not pure_slots:
        return False
    slot = vtable_slot(die)
    vt = _vtable_symbol(linkage_name(die) or "") if slot is not None else None
    return vt is not None and slot in pure_slots.get(vt, ())


def record_is_abstract(
    die: Any,
    children: Any,
    has_bases: object,
    producer_marks_pure: bool,
    pure_slots: Mapping[str, frozenset[int]] | None = None,
    vtable_emitted: bool = False,
) -> bool | None:
    """The record's ``is_abstract`` fact from its own member DIEs, tri-state.

    ``True`` when a member declaration is marked pure virtual (clang), or
    its vtable slot is a pure slot of the emitted vtable (*pure_slots*, which
    covers GCC).
    ``False`` only when the producer marks pure virtuals (so none here means
    none declared) and the record has no bases (an inherited, un-overridden
    pure virtual would also make it abstract, which this does not walk).
    ``None`` otherwise: unknown, never "not abstract" -- which is why
    ``diff_types`` compares a DWARF-only pair's ``is_abstract`` without the
    header-producer gate. *children* is the
    materialized child list, or ``None`` to iterate *die* on demand.
    """
    children = children if children is not None else die.iter_children()
    slots = pure_slots or {}
    if any(
        c.tag == "DW_TAG_subprogram"
        and (attr_int(c, "DW_AT_virtuality") == _PURE_VIRTUAL or slot_is_pure(c, slots))
        for c in children
    ):
        return True
    # No pure member proves "not abstract" only when the producer marks pure
    # virtuals (clang), or this library emits the class's vtable: an emitted
    # vtable fills every pure slot with __cxa_pure_virtual (GCC).
    proven = producer_marks_pure or vtable_emitted
    return False if proven and not has_bases else None


def is_member_scope(scope_path: tuple[Any, ...]) -> bool:
    """Whether a declaration in *scope_path* is a class member."""
    return bool(scope_path) and isinstance(scope_path[-1], Record)


def explicit_specifier(mangled: str, decl: Any) -> Fact[bool | None]:
    """The ``explicit`` fact of the function declared by *decl*.

    g++/clang++ emit ``DW_AT_explicit`` on a constructor or conversion
    operator whose declaration carries ``explicit`` (C++20 ``explicit(bool)``
    collapses to its resolved bool). An absent attribute reads ``False``, and
    the compiler only ever emits it on a constructor/conversion-operator DIE,
    so absence is evidence of "implicit" there and of nothing anywhere else:
    eligibility comes from the mangled name's own Itanium encoding
    (``{ctor}``/``{op:cv:...}``), since DWARF carries no AST node kind
    (Codex review, PR #982). Ineligible reads ``not_applicable``.
    """
    components = itanium_scope_components(mangled) or []
    last = components[-1] if components else ""
    if not (last == "{ctor}" or last.startswith("{op:cv:")):
        return Fact.not_applicable()
    return Fact.present(attr_bool(decl, "DW_AT_explicit"))


@dataclass(frozen=True)
class MemberQualifiers:
    """What a declaration says about its implicit object parameter, and
    whether it is static (a member without ``this``; a non-member without
    external linkage)."""

    has_this: bool
    is_const: bool = False
    is_volatile: bool = False
    ref_qualifier: str = ""
    is_static: bool = False


def qualifiers_in_scope(
    decl: Any, CU: Any, scope_path: tuple[Any, ...]
) -> MemberQualifiers:
    """:func:`member_qualifiers` for a class member; for any other function
    only its static-ness (no external linkage)."""
    if is_member_scope(scope_path):
        quals = member_qualifiers(decl, CU)
        return MemberQualifiers(
            has_this=quals.has_this,
            is_const=quals.is_const,
            is_volatile=quals.is_volatile,
            ref_qualifier=quals.ref_qualifier,
            is_static=not quals.has_this,
        )
    return MemberQualifiers(
        has_this=False, is_static=not attr_bool(decl, "DW_AT_external")
    )


def _object_parameter(decl: Any, CU: Any) -> Any | None:
    if "DW_AT_object_pointer" in decl.attributes:
        # Broken references still allow the artificial-parameter fallback.
        with suppress(Exception):
            return resolve_die_ref(decl, "DW_AT_object_pointer", CU)
    for child in decl.iter_children():
        if child.tag == "DW_TAG_formal_parameter":
            return child if attr_bool(child, "DW_AT_artificial") else None
    return None


def _strip_cv(die: Any | None, CU: Any) -> tuple[Any | None, set[str]]:
    seen: set[str] = set()
    for _ in range(8):
        if die is None or die.tag not in _CV_TAGS:
            break
        seen.add(_CV_TAGS[die.tag])
        if "DW_AT_type" not in die.attributes:
            return None, seen
        die = resolve_die_ref(die, "DW_AT_type", CU)
    return die, seen


_MANGLED_REF = re.compile(r"_ZN[rVK]*([RO])")


def mangled_ref_qualifier(mangled: str) -> str:
    """The ref-qualifier in a method's Itanium name; strict DWARF omits its own."""
    found = _MANGLED_REF.match(mangled or "")
    return "" if found is None else {"R": "&", "O": "&&"}[found[1]]


def has_explicit_object(mangled: str) -> bool:
    """Whether an Itanium name is of a C++23 ``f(this T&)`` member; DWARF 2 has
    no ``DW_AT_object_pointer`` to say so."""
    return (mangled or "").startswith("_ZNH")


def _ref_qualifier(decl: Any) -> str:
    return (
        "&&"
        if attr_bool(decl, "DW_AT_rvalue_reference")
        else "&"
        if attr_bool(decl, "DW_AT_reference")
        else ""
    )


def _object_cv(this: Any, CU: Any) -> tuple[Any | None, set[str]]:
    try:
        pointer, _ = _strip_cv(resolve_die_ref(this, "DW_AT_type", CU), CU)
        if pointer is None or pointer.tag != "DW_TAG_pointer_type":
            return None, set()
        return _strip_cv(resolve_die_ref(pointer, "DW_AT_type", CU), CU)
    except Exception:  # noqa: BLE001 -- the absence of readable evidence stays unknown
        return None, set()


def member_qualifiers(decl: Any, CU: Any) -> MemberQualifiers:
    """Read cv- and ref-qualifiers of a member declaration's implicit object."""
    this = _object_parameter(decl, CU)
    _, quals = _object_cv(this, CU) if this is not None else (None, set())
    return MemberQualifiers(
        has_this=this is not None,
        is_const="const" in quals,
        is_volatile="volatile" in quals,
        ref_qualifier=_ref_qualifier(decl),
    )


def member_pointer_qualifiers(decl: Any, CU: Any) -> tuple[Any, tuple[str, ...]] | None:
    """The implicit object parameter and established qualifiers of a member type."""
    this = _object_parameter(decl, CU)
    if this is None:
        return None
    pointee, cv = _object_cv(this, CU)
    if pointee is None:
        return None
    words = [word for word in ("const", "volatile") if word in cv]
    if ref := _ref_qualifier(decl):
        words.append(ref)
    return this, tuple(words)


@dataclass(frozen=True)
class _Scope:
    scope: str
    scope_path: tuple[Any, ...]
    default_access: Any


class MemberScopes:
    """Per-compile-unit memory of member declarations' scopes, and the
    definitions whose declaration had not been walked yet."""

    def __init__(self) -> None:
        self._by_offset: dict[int, _Scope] = {}
        self._pending: list[tuple[Any, ...]] = []
        self.parameter_memo: ParameterMemo = {}

    def remember(
        self, decl: Any, scope: str, scope_path: tuple[Any, ...], default_access: Any
    ) -> None:
        self._by_offset[decl.offset] = _Scope(scope, scope_path, default_access)

    def scope_of(self, decl: Any) -> _Scope | None:
        return self._by_offset.get(decl.offset)

    def resolve(
        self,
        die: Any,
        CU: Any,
        scope: str,
        scope_path: tuple[Any, ...],
        default_access: Any,
        *,
        retry: bool,
    ) -> tuple[str, Any, str, tuple[Any, ...], Any] | None:
        """``(name, declaration, scope, scope_path, default_access)`` of the
        subprogram *die*, or ``None`` when it cannot be recorded (yet).

        An in-class declaration answers for itself and is remembered on the
        way. A definition linked to a declaration takes that declaration's
        scope (and its name, when it has none of its own); one whose
        declaration the walk has not passed yet is deferred (unless this is
        the *retry*), and a member one with no linkage name is not a
        concrete function. A named DIE with no declaration link answers for
        itself (its declaration DIE is ``None``).
        """
        name = attr_str(die, "DW_AT_name")
        if attr_bool(die, "DW_AT_declaration"):
            self.remember(die, scope, scope_path, default_access)
            return (name, None, scope, scope_path, default_access) if name else None
        decl = member_declaration(die, CU)
        if decl is None:
            return (name, None, scope, scope_path, default_access) if name else None
        found = self.scope_of(decl)
        if found is None:
            from .dwarf_definition_view import declaration_placement

            # Another unit holds the declaration (LTO, dwz): read its parents.
            elsewhere = getattr(decl, "cu", None) is not getattr(die, "cu", None)
            placed = declaration_placement(decl) if elsewhere else None
            found = None if placed is None else _Scope(*placed)
        if found is None:
            if not retry:
                self.defer((die, CU, scope, scope_path, default_access))
                return None
            # The declaration never came by: a named definition still
            # answers for itself, from where it sits.
            return (name, None, scope, scope_path, default_access) if name else None
        name = name or attr_str(decl, "DW_AT_name")
        # No linkage name anywhere on the chain: an ``extern "C"`` function
        # (its symbol is its name), never a member, which is always mangled.
        if not name or (
            is_member_scope(found.scope_path) and not chained_linkage_name(die, CU)
        ):
            return None
        return name, decl, found.scope, found.scope_path, found.default_access

    def defer(self, args: tuple[Any, ...]) -> None:
        self._pending.append(args)

    def drain(self) -> Iterator[tuple[Any, ...]]:
        """The deferred definitions, once each; the memory is then cleared
        (declarations do not cross compile units)."""
        pending, self._pending = self._pending, []
        yield from pending
        self._by_offset.clear()
