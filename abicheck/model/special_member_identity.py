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

"""Resolve a constructor/destructor's linker identity from the export table
(evidence-entity-model plan, Phase 1 gap: castxml ctor/dtor placeholders).

**Why castxml has no linker name here.** castxml 0.7.0 emits a ``mangled``
attribute on every ``Function``/``Method``/``OperatorMethod`` but never on a
``Constructor`` or ``Destructor`` element -- in ``--castxml-output=1`` and in
gccxml mode alike -- because one source declaration corresponds to several
Itanium symbols (``C1`` complete-object, ``C2`` base-object, ``C3``
allocating; ``D0`` deleting, ``D1`` complete-object, ``D2`` base-object). The
castxml parser therefore keys such a declaration on a synthetic placeholder
(``__abicheck_ctor__ns::W(int)``, ``~ns::W``). clang's AST reports the
complete-object variant (``C1``/``D1``) as ``mangledName``; an ELF/Mach-O
export table commonly carries ``C1`` *and* ``C2`` (plus ``D0`` for a virtual
destructor) as separate entries.

**The rule.** An exported Itanium ctor/dtor symbol is grouped into its
*variant family* by substituting its structurally-located variant code
(:func:`~abicheck.model.name_decoration.itanium_structors.decode`, never a
substring search) with the complete-object code. A placeholder resolves to a
family when the evidence pairs them one-to-one:

* the family's owner (the mangled scope components before the marker) is
  spelled exactly the castxml placeholder's qualified scope -- a templated
  owner never is (the mangling keeps the raw ``I...E`` encoding), so a
  template's special members stay unresolved;
* a destructor needs nothing more: a class has one destructor;
* a constructor's parameter list must equal the family's demangled one after
  both are canonicalized (:func:`canonicalize_type_name`) and reduced to
  unqualified leaf spellings -- castxml spells a parameter type relative to
  its scope (``const Argument&``) while the demangler fully qualifies it;
* and the pairing is a bijection per owner: a placeholder matching two
  families, or a family matched by two placeholders (two overloads that
  differ only in a namespace the leaf reduction erased), resolves neither.

The resolved node id is the complete-object spelling (``C1``/``D1``, the one
clang itself reports, so a castxml and a clang dump of one declaration share a
node); the *observed* sibling variants are its aliases. A constructor with no
exported family (``inline``, implicitly declared and never ODR-used, a
template) keeps its ``unresolved`` identity -- no evidence, no merge.

Parameter matching needs a demangler (``abicheck.demangle``: ``cxxfilt`` or
``c++filt``); without one no constructor resolves and each stays
``unresolved``, never guessed. Destructors are resolved structurally.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import abicheck.name_classification as _name_classification

from ..demangle import demangle, demangle_batch
from .encoded_type_match import SpellingMatch, spelling_match
from .mangled_name import itanium_scope_components
from .name_decoration import itanium_structors
from .specialization_spelling import (
    canonical_specialization_spelling,
    split_top_level as split_scopes,
)
from .synthetic_key import (
    SYNTHETIC_CTOR_KEY_PREFIX,
    is_synthetic_ctor_key,
    is_synthetic_dtor_key,
    synthetic_ctor_owner,
)

if TYPE_CHECKING:
    from .declarations import Function

__all__ = [
    "SpecialMemberLinkerNames",
    "member_scope",
    "resolve_special_member_linker_names",
    "scope_of_demangled",
    "special_member_variant_aliases",
]

_CTOR = "{ctor}"
_DTOR = "{dtor}"
_QUALIFIER = re.compile(r"(?:[A-Za-z_]\w*::)+")


@dataclass(frozen=True)
class SpecialMemberLinkerNames:
    """The linker spellings a placeholder resolved to."""

    #: The complete-object (``C1``/``D1``) spelling -- the canonical key.
    canonical: str
    #: The other variants of the family actually present in an export table.
    variants: tuple[str, ...]


@dataclass(frozen=True)
class _Family:
    marker: str
    owner: str
    canonical: str
    members: frozenset[str]


def _family_key(symbol: str) -> tuple[str, str] | None:
    """``(marker, complete-object spelling)`` of an exported ctor/dtor
    variant, or ``None`` when *symbol* is not one this rule models (an
    inherited ``CI1`` constructor, a GCC-internal ``C4``/``D4`` unified
    variant, anything that is not a ctor/dtor)."""
    decoded = itanium_structors.decode(symbol)
    if decoded is None:
        return None
    canonical = itanium_structors.complete_object_spelling(symbol)
    assert canonical is not None
    return (_CTOR if decoded.kind == "C" else _DTOR), canonical


def _families(export_names: Collection[str]) -> list[_Family]:
    grouped: dict[tuple[str, str], set[str]] = {}
    for sym in export_names:
        key = _family_key(sym)
        if key is not None:
            grouped.setdefault(key, set()).add(sym)
    out: list[_Family] = []
    for (marker, canonical), members in grouped.items():
        comps = itanium_scope_components(canonical)
        if not comps or comps[-1] != marker or len(comps) < 2:
            continue
        out.append(
            _Family(marker, "::".join(comps[:-1]), canonical, frozenset(members))
        )
    return out


def split_top_level(text: str) -> list[str]:
    """*text* split on ``,`` at bracket depth 0 (a ``pair<int, int>``
    parameter stays one parameter)."""
    if not text.strip():
        return []
    parts: list[str] = []
    depth = 0
    start = 0
    for i, ch in enumerate(text):
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


_INTEGER_WORDS = frozenset({"signed", "unsigned", "short", "long", "int", "char"})
_INTEGER_RUN = re.compile(r"\b(?:(?:signed|unsigned|short|long|int|char)\b\s*)+")


def _integer_spelling(words: Sequence[str]) -> str:
    """One spelling per builtin integer type, whatever the specifier order
    (``long unsigned int`` -> ``unsigned long``, the demangler's form)."""
    unsigned = "unsigned" in words
    if "char" in words:
        if unsigned:
            return "unsigned char"
        return "signed char" if "signed" in words else "char"
    longs = words.count("long")
    base = "short" if "short" in words else ("long " * longs).strip() or "int"
    return f"unsigned {base}" if unsigned else base


def _normalize_integers(spelling: str) -> str:
    return _INTEGER_RUN.sub(
        lambda m: _integer_spelling(m.group(0).split()) + " ", spelling
    )


def _param_signature(params: Sequence[str]) -> tuple[str, ...]:
    """The comparison form of a parameter list: canonical, unqualified."""
    return tuple(
        _name_classification.canonicalize_type_name(
            _normalize_integers(_QUALIFIER.sub("", p.strip()))
        )
        for p in params
    )


_TYPE_KEYWORDS = frozenset({"const", "volatile", "class", "struct", "union"})
_NAME = re.compile(r"(?:[A-Za-z_]\w*::)*[A-Za-z_]\w*")
#: Expansion rounds for a typedef whose target is itself a typedef.
_TYPEDEF_DEPTH = 4


def _expand_typedefs(param: str, scope: str, typedefs: Mapping[str, str]) -> str:
    """*param* with every name that ordinary lookup from *scope* finds in
    *typedefs* (qualified alias -> target) replaced by its target: the
    mangling names the underlying type, castxml the alias. Lookup is the
    enclosing-scope chain, innermost first, and stops at the first hit --
    a name it cannot find (a using-declaration, a base-class member) is left
    as spelled, so the parameter simply fails to match."""
    if not typedefs:
        return param
    chain = scope.split("::")

    def _lookup(m: re.Match[str]) -> str:
        name = m.group(0)
        for depth in range(len(chain), -1, -1):
            qualified = "::".join((*chain[:depth], name))
            target = typedefs.get(qualified)
            if target:
                return f"{target} "
        return name

    for _ in range(_TYPEDEF_DEPTH):
        expanded = _NAME.sub(_lookup, param)
        if expanded == param:
            break
        param = expanded
    return param


#: A member function's own qualifiers, after its parameter list.
_MEMBER_QUALIFIERS = re.compile(r"(?<=\))(?:\s*\b(?:const|volatile)\b)*(?:\s*&&?)?$")


def split_demangled_signature(demangled: str) -> tuple[str, list[str]] | None:
    """``(callable name, raw parameter spellings)`` of a demangled function,
    or ``None`` when its shape is not ``name(<params>)``. A member function's own
    ``const``, ``volatile`` and reference qualifiers are dropped."""
    text = _MEMBER_QUALIFIERS.sub("", demangled.strip())
    if not text.endswith(")"):
        return None
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        ch = text[i]
        if ch in ")>]":
            depth += 1
        elif ch in "(<[":
            depth -= 1
            if depth == 0:
                if ch != "(":
                    return None
                params = split_top_level(text[i + 1 : -1])
                if params == ["void"]:
                    params = []
                return text[:i].strip(), params
    return None


def scope_of_demangled(demangled: str) -> str:
    """The class or namespace of a demangled function, canonically spelled and
    without the return type a function template's name starts with."""
    split = split_demangled_signature(demangled)
    name = split[0] if split else demangled
    scope, operator, _ = name.partition("::operator")
    if not operator:
        scope = "::".join(split_scopes(name, "::")[:-1])
    return canonical_specialization_spelling(split_scopes(scope, " ")[-1])


def member_scope(key: str) -> str:
    """The class or namespace a function's key puts it in: its Itanium linker
    name, or the placeholder of a constructor or destructor. Empty if neither."""
    owner = synthetic_ctor_owner(key)
    if owner is None and is_synthetic_dtor_key(key):
        owner = key[1:]
    if owner is None:
        owner = scope_of_demangled(demangle(key, accept_macho_prefix=True) or "")
    return owner


def demangled_params(demangled: str) -> tuple[str, ...] | None:
    """The parameter list of a demangled function (canonical, scope-unqualified
    comparison form), or ``None`` when its shape is not ``...(<params>)``."""
    split = split_demangled_signature(demangled)
    return None if split is None else _param_signature(split[1])


def _placeholder(
    key: str, typedefs: Mapping[str, str]
) -> tuple[str, str, tuple[str, ...], frozenset[int]] | None:
    """``(marker, qualified scope, parameter signature, positions that take the
    class itself)`` of a castxml placeholder key, or ``None`` for any other
    spelling and for a member of a specialization, whose owner the mangling
    spells differently."""
    if is_synthetic_ctor_key(key):
        body = key[len(SYNTHETIC_CTOR_KEY_PREFIX) :]
        paren = body.find("(")
        if paren <= 0 or not body.endswith(")"):
            return None
        scope = body[:paren]
        if "<" in scope:
            return None
        params = [
            _expand_typedefs(p, scope, typedefs)
            for p in split_top_level(body[paren + 1 : -1])
        ]
        own = frozenset(i for i, p in enumerate(params) if _is_class(p, scope))
        return _CTOR, scope, _param_signature(params), own
    if is_synthetic_dtor_key(key) and len(key) > 1 and "<" not in key:
        return _DTOR, key[1:], (), frozenset()
    return None


def _is_class(param: str, owner: str) -> bool:
    """Whether *param*, with its scopes, is the class *owner* or an indirection
    to it. Another scope's type of the same name is not, and neither is a
    template argument."""
    names = [n for n in _NAME.findall(param) if n not in _TYPE_KEYWORDS]
    return "<" not in param and names in ([owner], [owner.rsplit("::", 1)[-1]])


def _may_name(
    declared: tuple[str, ...], own: frozenset[int], encoded: tuple[str, ...]
) -> bool:
    """Whether some reading of the declared parameters is the encoded types: an
    alias can name anything, the class itself (at *own*) only itself."""
    return len(declared) == len(encoded) and all(
        a == b or (i not in own and spelling_match(a, b) is not None)
        for i, (a, b) in enumerate(zip(declared, encoded))
    )


def _names_encoded(declared: tuple[str, ...], encoded: tuple[str, ...]) -> bool:
    """Whether every declared parameter names the encoded type."""
    return len(declared) == len(encoded) and all(
        a == b or spelling_match(a, b) in (SpellingMatch.NAMED, SpellingMatch.CONSTANT)
        for a, b in zip(declared, encoded)
    )


def resolve_special_member_linker_names(
    functions: Sequence[Function],
    export_names: Collection[str],
    typedefs: Mapping[str, str] | None = None,
) -> dict[int, SpecialMemberLinkerNames]:
    """Index into *functions* -> the linker names its placeholder resolved
    to, for every placeholder the export evidence pairs one-to-one (see the
    module docstring). Pure function of its inputs and independent of their
    order."""
    declared: dict[tuple[str, str], list[tuple[int, tuple[str, ...]]]] = {}
    takes_class: dict[int, frozenset[int]] = {}
    for idx, fn in enumerate(functions):
        parsed = _placeholder(fn.mangled, typedefs or {})
        if parsed is None:
            continue
        marker, scope, decl_sig, takes_class[idx] = parsed
        declared.setdefault((marker, scope), []).append((idx, decl_sig))
    if not declared:
        return {}
    families = [f for f in _families(export_names) if (f.marker, f.owner) in declared]
    ctor_names = [f.canonical for f in families if f.marker == _CTOR]
    demangled = demangle_batch(sorted(ctor_names)) if ctor_names else {}

    by_owner: dict[tuple[str, str], list[tuple[_Family, tuple[str, ...] | None]]] = {}
    for fam in families:
        sig: tuple[str, ...] | None = ()
        if fam.marker == _CTOR:
            text = demangled.get(fam.canonical)
            sig = demangled_params(text) if text else None
        by_owner.setdefault((fam.marker, fam.owner), []).append((fam, sig))

    out: dict[int, SpecialMemberLinkerNames] = {}
    for owner_key, decls in declared.items():
        fams = by_owner.get(owner_key, [])
        edges = [
            (idx, fam)
            for idx, dsig in decls
            for fam, fsig in fams
            if fsig is not None and fsig == dsig
        ]
        paired = {idx for idx, _ in edges} | {f.canonical for _, f in edges}
        # A template argument the header leaves out, or writes as a named
        # constant, reads differently in the mangled name. The text alone does
        # not say which value it has. The class does: it declares each of its
        # constructors, so the only declaration that can name an export is its own.
        edges += [
            (idx, fam)
            for idx, dsig in decls
            for fam, fsig in fams
            if fsig is not None
            and idx not in paired
            and fam.canonical not in paired
            and _names_encoded(dsig, fsig)
            and not any(
                other != idx
                and other not in paired
                and _may_name(osig, takes_class[other], fsig)
                for other, osig in decls
            )
        ]
        decl_degree: dict[int, int] = {}
        fam_degree: dict[str, int] = {}
        for idx, fam in edges:
            decl_degree[idx] = decl_degree.get(idx, 0) + 1
            fam_degree[fam.canonical] = fam_degree.get(fam.canonical, 0) + 1
        for idx, fam in edges:
            if decl_degree[idx] == 1 and fam_degree[fam.canonical] == 1:
                out[idx] = SpecialMemberLinkerNames(
                    fam.canonical,
                    tuple(sorted(fam.members - {fam.canonical})),
                )
    return out


def special_member_variant_aliases(
    linker_name: str, export_names: Collection[str]
) -> tuple[str, ...]:
    """The observed sibling variants of a *real* ctor/dtor linker name
    (clang's ``C1``/``D1``): every other member of its variant family that
    an export table carries. ``()`` for anything else."""
    return tuple(
        sorted(
            s
            for s in itanium_structors.sibling_spellings(linker_name)
            if s in export_names
        )
    )


def dynamic_exception_types(spec: str) -> set[str] | None:
    """Parse the type list of a C++ dynamic exception specification."""
    if spec.startswith("throw(") and spec.endswith(")"):
        return {part.strip() for part in split_top_level(spec[6:-1])}
    return None
