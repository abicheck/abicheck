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

"""Join a constructor/destructor *export* onto the *declarations* two
snapshots carry, with explicit resolution states.

One question, asked by ``compare/undeclared_exports.py``'s removal half and
answerable only here: **is this lost export already the declaration-aware
diff's business, and is losing it provably no obligation to any already-linked
consumer?** Those are two separate facts and this module keeps them separate
-- ``join`` reports how well the owner resolved, ``covered`` reports whether
both facts held.

Why it is not a predicate inside the detector. The predicate it replaces
asked ``snapshot.type_by_name(components[-2])`` -- the owner's *bare*
rightmost component -- and ``type_by_name`` is keyed by ``RecordType.name``,
which every header backend fills with the **unqualified** spelling
(measured: a real ``g++``/castxml dump of ``namespace api { struct Base; }``
indexes the type as ``"Base"``, never ``"api::Base"``). So the qualified
candidate it tried first could never match anything, the bare one always
decided, and two classes named ``Base`` in different namespaces share one
index entry (first-wins, the loser logged as a dropped duplicate). A lost
``other::Base::Base()`` export was therefore suppressed by the existence of
an unrelated ``api::Base``. Resolving through the *declaration* index
instead -- whose ctor/dtor placeholder keys are fully qualified
(``__abicheck_ctor__api::Base(int)``, ``~api::Base``) -- makes the join exact
and ambiguity-visible rather than silently first-wins.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from ..model.fundamental_type import is_fundamental_type_spelling
from ..model.name_decoration import itanium_structors
from ..model.owner_recovery import itanium_special_member_owner
from ..model.special_member_identity import demangled_params
from .detection_memo import memoized
from .special_member_owner import owner_names

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.declarations import Function

#: The synthetic ``function_map`` key prefix both header backends use for a
#: constructor. One source declaration corresponds to several ABI symbols
#: (C1/C2/C3), so no single Itanium mangling is "the" one and the backends
#: key the declaration under this placeholder instead.
_CTOR_PLACEHOLDER_PREFIX = "__abicheck_ctor__"
#: The destructor counterpart (``~api::Widget``), for the same reason (D0/D1/D2).
_DTOR_PLACEHOLDER_PREFIX = "~"


class OwnerJoin(Enum):
    """How well a ctor/dtor export's owning declaration resolved.

    ``UNSUPPORTED`` and ``UNRESOLVED`` are deliberately distinct: the first
    says this structural parser reached no verdict about the *name*, the
    second says it did and the snapshots declare no such owner. Neither is a
    licence to conclude anything -- both leave the finding reported, per this
    repository's unresolved-coverage semantics.
    """

    UNIQUE = "unique"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class SpecialMemberCoverage:
    """The join's full result, reason code included.

    ``covered`` is the only field a caller may act on to *drop* a finding,
    and it is never true unless ``join`` is :attr:`OwnerJoin.UNIQUE`. The
    remaining fields exist so a per-record classification table can state
    *why* each observed export loss was kept or handed over, rather than
    reporting a bare boolean nobody can audit.
    """

    join: OwnerJoin
    reason: str
    owner: str | None = None
    member: str | None = None
    templated: bool = False
    inherited: bool = False
    covered: bool = False


def _strip_template_arguments(qualified: str) -> str:
    """``api::Box<int>`` -> ``api::Box``; angle-depth aware, so a nested
    ``Box<Pair<int, char>>`` reduces in one pass and an ``operator<``
    spelling (which a ctor/dtor placeholder key can never carry) is simply
    never reached."""
    out: list[str] = []
    depth = 0
    for ch in qualified:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _placeholder_owner(mangled_key: str) -> tuple[str, str] | None:
    """``(member, template-stripped qualified owner)`` for a ctor/dtor
    placeholder key, or ``None`` when *mangled_key* is an ordinary mangling."""
    if mangled_key.startswith(_CTOR_PLACEHOLDER_PREFIX):
        rest = mangled_key[len(_CTOR_PLACEHOLDER_PREFIX) :]
        depth = 0
        for idx, ch in enumerate(rest):
            if ch == "<":
                depth += 1
            elif ch == ">":
                depth = max(0, depth - 1)
            elif ch == "(" and depth == 0:
                rest = rest[:idx]
                break
        return "{ctor}", _strip_template_arguments(rest)
    if mangled_key.startswith(_DTOR_PLACEHOLDER_PREFIX):
        return "{dtor}", _strip_template_arguments(
            mangled_key[len(_DTOR_PLACEHOLDER_PREFIX) :]
        )
    return None


def unexported_private_placeholders(
    functions: list[Function], exports: frozenset[str]
) -> set[str]:
    """Private placeholder keys excluded by the complete ELF export table.

    Constructor arity can distinguish an export from a different overload
    even if parameter types need typedef or scope resolution. Keep candidates
    when signatures are unavailable or compatible by arity.
    """
    from ..demangle import demangle_batch
    from ..model.cxx_artifact_symbols import cxx_class_artifact_kind
    from ..model.vocabulary import AccessLevel

    candidates = {
        key: (member, owner.rpartition("::")[2])
        for fn in functions
        if fn.access == AccessLevel.PRIVATE
        and not fn.is_virtual
        and not fn.is_pure_virtual
        if (key := fn.mangled) and (identity := _placeholder_owner(key)) is not None
        for member, owner in (identity,)
    }
    if not candidates:
        return set()
    # The key leaves ``...`` out, so its arity is not the export's.
    variadic = {fn.mangled for fn in functions if fn.is_variadic}
    owners = set(candidates.values())
    exported: dict[tuple[str, str], list[str]] = {}
    ambiguous = set()
    for symbol in exports:
        if cxx_class_artifact_kind(symbol) not in {"constructor", "destructor"}:
            continue
        owner = itanium_special_member_owner(symbol)
        if owner is None:
            return set()
        identity = (owner.member, owner.owner_components[-1])
        if identity not in owners:
            continue
        if owner.inherited or owner.owner_carries_template_arguments:
            ambiguous.add(identity)
        exported.setdefault(identity, []).append(symbol)
    demangled = demangle_batch(
        sorted(
            symbol
            for identity, symbols in exported.items()
            if identity[0] == "{ctor}" and identity not in ambiguous
            for symbol in symbols
        )
    )
    arities: dict[tuple[str, str], set[int | None]] = {}
    for identity, symbols in exported.items():
        arities[identity] = {
            len(params)
            if (params := demangled_params(demangled.get(s) or "")) is not None
            else None
            for s in symbols
        }
    return {
        key
        for key, identity in candidates.items()
        if identity not in exported
        or (
            identity not in ambiguous
            and identity[0] == "{ctor}"
            and key not in variadic
            and (arity := _constructor_arity(key)) is not None
            and None not in arities[identity]
            and arity not in arities[identity]
        )
    }


_Params = tuple[str, ...]


def _declared_params(declaration: Function) -> _Params | None:
    """The parameters of a placeholder key, with the ``...`` the key leaves out."""
    params = demangled_params(declaration.mangled)
    if params is None or not declaration.is_variadic or params[-1:] == ("...",):
        return params
    return (*params, "...")


def _constructor_arity(key: str) -> int | None:
    scope, paren, params = key.partition("(")
    if not paren or "<" in scope or "..." in params:
        return None
    parsed = demangled_params(key)
    return len(parsed) if parsed is not None else None


def declared_special_members(
    snapshot: AbiSnapshot,
) -> dict[tuple[str, str], list[Function]]:
    """``(member, qualified owner)`` -> the declarations under that key.

    Built from ``function_map``'s placeholder keys, which are the only
    fully-qualified ctor/dtor evidence a header-aware snapshot carries.
    """
    index: dict[tuple[str, str], list[Function]] = {}
    named = owner_names(snapshot)
    for key, declaration in snapshot.function_map.items():
        parsed = _placeholder_owner(key)
        if parsed is None:
            continue
        member, owner = parsed[0], named(parsed[1])
        if not owner:
            continue
        index.setdefault((member, owner), []).append(declaration)
    return index


def _exported_constructors(
    snapshot: AbiSnapshot,
) -> dict[tuple[str, str], dict[object, _Params | None]]:
    """``(member, owner)`` -> each exported constructor overload's parameters."""
    from ..demangle import demangle_batch
    from ..model.cxx_artifact_symbols import cxx_class_artifact_kind

    names = [
        s.name
        for s in (snapshot.elf.symbols if snapshot.elf is not None else ())
        if cxx_class_artifact_kind(s.name) == "constructor"
    ]
    demangled = demangle_batch(sorted(names))
    index: dict[tuple[str, str], dict[object, _Params | None]] = {}
    for name in names:
        owner = itanium_special_member_owner(name)
        structor = itanium_structors.decode(name)
        if owner is None or owner.inherited or structor is None:
            continue
        overloads = index.setdefault((owner.member, owner.qualified_owner), {})
        overloads[structor.family] = demangled_params(demangled.get(name) or "")
    return index


def _may_spell(declared: _Params, exported: _Params) -> bool:
    """Whether *declared* may name *exported* through typedefs.

    A declaration and a symbol write a built-in type the same way. A function
    type may still name a typedef in its parameters.
    """
    if len(declared) != len(exported):
        return False
    if (declared[-1:] == ("...",)) != (exported[-1:] == ("...",)):
        return False
    for own, other in zip(declared, exported, strict=True):
        if own != other and "(" not in own and is_fundamental_type_spelling(own):
            return False
    return True


def _every_overload_declared(
    mangled: str,
    key: tuple[str, str],
    old: AbiSnapshot,
    declared: list[Function],
) -> bool:
    """Whether the declarations account for the overload *mangled* itself.

    An owner is declared by any one of its constructors. A header may still
    hide another one, behind a macro only the library's build defines. Equal
    parameters identify the overload. A typedef is spelled out in the symbol
    only, so what is left over is matched by count: every other export that a
    left-over declaration may name needs a declaration of its own.
    """
    if key[0] != "{ctor}":
        return True
    structor = itanium_structors.decode(mangled)
    exported = memoized(
        "exported_constructors", old, None, lambda: _exported_constructors(old)
    ).get(key, {})
    params = exported.get(structor.family) if structor is not None else None
    if params is None:
        return False
    spelled = {_declared_params(d) for d in declared}
    if params in spelled:
        return True
    leaf = key[1].rpartition("::")[2]
    candidates = [
        d
        for d in spelled - set(exported.values())
        # A copy or move constructor names its own class, never a typedef.
        if d is not None and _may_spell(d, params) and d[0].split()[0] != leaf
    ]
    rivals = [
        e
        for e in exported.values()
        if e not in spelled and (e is None or len(e) == len(params))
    ]
    return len(candidates) >= len(rivals)


def special_member_export_coverage(
    mangled: str, old: AbiSnapshot, new: AbiSnapshot
) -> SpecialMemberCoverage:
    """Whether losing the ctor/dtor export *mangled* is provably covered
    elsewhere, with the evidence that decided it.

    ``covered`` requires **all** of the following, and each one is a fact
    about evidence rather than a convention:

    1. The name parses and its leaf is a ctor/dtor (otherwise ``UNSUPPORTED``
       -- an Itanium special name such as ``_ZTV``/``_ZTI`` never reaches
       here, which is what keeps this disjoint from the vtable/RTTI export
       losses the detector exists to catch).
    2. The owner is **not** a template specialization. A specialization's
       exported definition can be the only one in the program: an
       ``extern template`` consumer deliberately does not instantiate, so an
       already-linked client holds a real undefined reference to a symbol the
       library alone provided. Measured on a native control -- localizing
       ``_ZN3api3BoxIiEC1Ev``, a ``W``/COMDAT symbol, made a client built
       against OLD fail to load against NEW. The owner path this parser
       recovers is template-argument-stripped by construction, so it can name
       only the primary template, and a primary template's declaration is not
       evidence about any one specialization's binary obligation.
    3. Exactly one declaration key matches, and it matches on **both** sides.
       A declaration that changed is the declaration-aware diff's business
       and it will say so under a kind that knows what changed; a declaration
       present on only one side is a declaration change, not emission churn.
    4. Every matching declaration on both sides is ``is_inline`` -- an
       in-class-defined or explicitly inline special member, whose definition
       every consumer's own translation unit can (and does) emit for itself.
       This is the one fact that separates the two shapes that look identical
       in the export table: a rebuild at a higher optimization level drops
       the out-of-line copy of an inline ctor and breaks nobody, while
       localizing an out-of-line ctor defined in the library's own source
       breaks every client that linked against it. Measured on a native
       control for that second shape too: with headers, source and SONAME
       unchanged and only a version script localizing ``_ZN3api6WidgetC1Ev``,
       a client built against OLD failed to load against NEW. ``is_inline``
       is asserted for *all* matching declarations because one mangling does
       not say which overload it belongs to -- requiring the weaker fact of
       every candidate is the direction that keeps a real loss reported.

    5. The declarations account for this very overload
       (:func:`_every_overload_declared`), so a constructor that the header
       hides is not taken for its declared sibling.

    Anything short of all five leaves ``covered`` false, which reports the
    finding and lets public-surface scoping, contract evaluation, suppression
    and policy decide relevance -- the machinery that already owns that
    judgement for every other change.
    """
    owner = itanium_special_member_owner(mangled)
    if owner is None:
        return SpecialMemberCoverage(
            join=OwnerJoin.UNSUPPORTED, reason="not_a_parsed_special_member"
        )
    qualified = owner.qualified_owner

    def answer(
        join: OwnerJoin, reason: str, *, covered: bool = False
    ) -> SpecialMemberCoverage:
        """Every exit below goes through here, with the name-derived fields
        filled once and the two decision fields named explicitly at each
        call.

        Deliberately not ``dataclasses.replace(base, **changes)``: a starred
        ``replace`` is what ``tests/test_fact_bridged_replace_guard.py``
        rejects repo-wide, because a keyword the scan cannot read by name is
        the exact spelling that once hid a silent backfill. Spelling the two
        varying fields out costs nothing here and keeps that guard able to
        see this code.
        """
        return SpecialMemberCoverage(
            join=join,
            reason=reason,
            owner=qualified,
            member=owner.member,
            templated=owner.owner_carries_template_arguments,
            inherited=owner.inherited,
            covered=covered,
        )

    # Once per snapshot per comparison, not once per lost export: each build
    # walks the whole function map (360 builds on a 60-module library).
    old_index = memoized(
        "declared_special_members", old, None, lambda: declared_special_members(old)
    )
    new_index = memoized(
        "declared_special_members", new, None, lambda: declared_special_members(new)
    )
    key = (owner.member, qualified)
    old_decls = old_index.get(key, [])
    new_decls = new_index.get(key, [])
    if not old_decls and not new_decls:
        # Distinguish "no such owner anywhere" from "several owners share
        # this bare tail" -- the second is what the replaced predicate did
        # silently, and it is never a resolution.
        tail = qualified.rpartition("::")[2]
        colliding = {
            declared_owner
            for index in (old_index, new_index)
            for (member, declared_owner) in index
            if member == owner.member and declared_owner.rpartition("::")[2] == tail
        }
        if len(colliding) >= 1:
            return answer(OwnerJoin.AMBIGUOUS, "bare_name_collision_only")
        return answer(OwnerJoin.UNRESOLVED, "owner_not_declared")
    if not old_decls or not new_decls:
        return answer(OwnerJoin.UNIQUE, "owner_declared_on_one_side_only")
    if owner.owner_carries_template_arguments:
        return answer(OwnerJoin.UNIQUE, "template_specialization")
    if not all(d.is_inline for d in (*old_decls, *new_decls)):
        return answer(OwnerJoin.UNIQUE, "out_of_line_definition")
    # The compiler writes an inheriting constructor in every user, so there is
    # no overload a header could hide.
    if not owner.inherited and not all(
        _every_overload_declared(mangled, key, old, side)
        for side in (old_decls, new_decls)
    ):
        return answer(OwnerJoin.UNIQUE, "overload_not_declared")
    return answer(
        OwnerJoin.UNIQUE, "inline_declaration_unchanged_on_both_sides", covered=True
    )
