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

"""Pair a template instantiation's removal with the addition that replaces it
when only its function type changed.

``api::Box<api::Widget>::get(const Widget&, int)`` becoming
``get(const Widget&, long)``, or ``twice<int>(int, int)`` becoming
``twice<int>(int, long)``, removes one export and adds another. Matching is by
exact symbol, so the release read as one removal and one addition of an
undeclared export. Read together they are one change to one instantiation's
signature: ``FUNC_PARAMS_CHANGED``, or ``FUNC_RETURN_CHANGED`` for a function
template whose mangled return type alone moved.

:mod:`.parameter_replacement` covers a non-template function and leaves a
template's instantiations alone. Here the key is the instantiation itself:
the exact Itanium *name* encoding, which carries every template argument
list, the enclosing class's specialization and the member's cv/ref
qualifiers. ``C<int>::f`` and ``C<long>::f`` therefore never share a key.

The pairing is narrow on purpose:

* the symbol must be a template instantiation (some component carries a
  template argument list);
* exactly one export of each side has the key, counted over the whole
  function export table, so an instantiation with overloads never pairs;
* the function type must parse structurally. A form the parser does not
  model makes no claim, and the removal and addition stay as they were.

The parse uses only the mangling, never an external demangler, so the
answer does not depend on the host. The verdict does not change: the old
symbol is gone either way.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.execution_cache import memoized
from ..model.export_entity_name import EntityName, entity_name_components
from ..model.mangled_name_template_args import (
    _skip_balanced as skip_balanced,
    read_length_prefixed_name,
    skip_substitution,
    skip_template_args,
)

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.snapshot import AbiSnapshot

__all__ = [
    "instantiation_keys",
    "instantiation_signature",
    "pair_instantiation_replacements",
    "uniquely_replaced_keys",
]

_REMOVALS = frozenset({ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_REMOVED_ELF_ONLY})
_ADDITIONS = frozenset({ChangeKind.FUNC_ADDED, ChangeKind.FUNC_ADDED_ELF_ONLY})

_BUILTINS = frozenset("vwbcahstijlmxynofdegz")
_QUALIFIERS = frozenset("rVKPROCG")


def _skip_optional_args(s: str, i: int) -> int | None:
    return skip_template_args(s, i) if i < len(s) and s[i] == "I" else i


def _skip_digits(s: str, i: int) -> int:
    while i < len(s) and s[i].isdigit():
        i += 1
    return i


def _skip_d_type(s: str, i: int) -> int | None:
    """``s[i] == 'D'``: the two-letter builtins and the ``D``-led forms."""
    code = s[i + 1 : i + 2]
    if code == "p":  # pack expansion
        return _skip_type(s, i + 2)
    if code in ("t", "T"):  # decltype(expr)
        return skip_balanced(s, i + 2, until_unmatched_e=True)
    if code == "v":  # vector: Dv <n> _ <type>
        j = _skip_digits(s, i + 2)
        return _skip_type(s, j + 1) if s[j : j + 1] == "_" else None
    if code in ("F", "B", "U"):  # _FloatN / _BitInt(N): D? <n> [x] _
        j = _skip_digits(s, i + 2)
        if s[j : j + 1] == "x":
            j += 1
        return j + 1 if s[j : j + 1] == "_" else None
    if code in ("o", "O", "w", "x"):  # exception specs: a prefix, not a type
        return None
    return i + 2 if code else None


def _skip_function_type(s: str, i: int) -> int | None:
    """``s[i] == 'F'``: past the closing ``E`` of ``F [Y] <types> [R|O] E``."""
    i += 1
    if s[i : i + 1] == "Y":
        i += 1
    while i < len(s):
        if s[i] == "E":
            return i + 1
        if s[i] in "RO" and s[i + 1 : i + 2] == "E":
            return i + 2
        nxt = _skip_type(s, i)
        if nxt is None:
            return None
        i = nxt
    return None


def _skip_type(s: str, i: int) -> int | None:  # noqa: PLR0911 - one branch per production
    """Index past one ``<type>`` at ``s[i]``, or ``None`` when not modelled."""
    while i < len(s) and s[i] in _QUALIFIERS:
        i += 1
    if i >= len(s):
        return None
    c = s[i]
    if c in _BUILTINS:
        return i + 1
    if c == "u":
        _name, end = read_length_prefixed_name(s, i + 1)
        return None if _name is None else end
    if c == "D":
        return _skip_d_type(s, i)
    if c.isdigit():
        name, end = read_length_prefixed_name(s, i)
        return None if name is None else _skip_optional_args(s, end)
    if c == "N":
        return skip_balanced(s, i)
    if c == "S" and s[i + 1 : i + 2] == "t":  # ::std:: prefix of a name
        name, end = read_length_prefixed_name(s, i + 2)
        return None if name is None else _skip_optional_args(s, end)
    if c in "ST":
        return _skip_optional_args(s, skip_substitution(s, i))
    if c == "F":
        return _skip_function_type(s, i)
    if c == "A":
        j = _skip_digits(s, i + 1)
        return _skip_type(s, j + 1) if s[j : j + 1] == "_" else None
    if c == "M":
        cls = _skip_type(s, i + 1)
        return None if cls is None else _skip_type(s, cls)
    return None


def _skip_nested_name(s: str, i: int) -> int | None:
    """``s[i] == 'N'``: index past the closing ``E`` of a nested name.

    Walked component by component rather than as a balanced production: a
    constructor or destructor component (``C2``, ``D1``) is not a
    length-prefixed name, and reading its digit as one swallows the ``E``.
    """
    i += 1
    while i < len(s) and s[i] in "rVKRO":
        i += 1
    while i < len(s):
        c = s[i]
        if c == "E":
            return i + 1
        if c.isdigit():
            name, end = read_length_prefixed_name(s, i)
            if name is None:
                return None
            i = end
        elif c in "CD" and s[i + 1 : i + 2] in tuple("012345I"):
            i += 3 if s[i + 1] == "I" else 2
        elif c in "ST":
            i = skip_substitution(s, i)
        elif c == "c" and s[i + 1 : i + 2] == "v":  # conversion operator
            nxt = _skip_type(s, i + 2)
            if nxt is None:
                return None
            i = nxt
        elif c.islower() and s[i + 1 : i + 2].isalpha():  # operator name
            i += 2
        else:
            return None
        nxt = _skip_optional_args(s, i)
        if nxt is None:
            return None
        i = nxt
    return None


@memoized(maxsize=1 << 16)
def _parsed(symbol: str) -> EntityName | None:
    """``entity_name_components`` of *symbol*, parsed once for both the
    signature and the name-key reads."""
    return entity_name_components(symbol)


def _name_end(s: str) -> int | None:
    """End of the ``<name>`` that starts the encoding *s* (``_Z`` stripped)."""
    if s.startswith("N"):
        return _skip_nested_name(s, 0)
    start = 2 if s.startswith("St") else 0
    if s[start : start + 1].isdigit():
        name, end = read_length_prefixed_name(s, start)
        return None if name is None else _skip_optional_args(s, end)
    return None


@memoized(maxsize=1 << 16)
def instantiation_signature(
    symbol: str,
) -> tuple[str, str | None, tuple[str, ...]] | None:
    """``(name encoding, return type, parameter types)`` of a template
    instantiation's mangled *symbol*, each as raw encoding text.

    The return type is present only for a function template specialization
    (the last name component carries the template arguments and is not a
    constructor, destructor or conversion operator), as the Itanium ABI
    mangles it. ``None`` for anything else or anything that does not parse.
    """
    parsed = _parsed(symbol)
    if parsed is None or not parsed.template_positions or not symbol.startswith("_Z"):
        return None
    s = symbol[2:]
    end = _name_end(s)
    if end is None:
        return None
    types: list[str] = []
    i = end
    while i < len(s):
        if s[i] == ".":  # a clone suffix (.cold, .isra.0) is not a type
            break
        nxt = _skip_type(s, i)
        if nxt is None:
            return None
        types.append(s[i:nxt])
        i = nxt
    if not types:
        return None
    last = parsed.components[-1]
    returns = len(parsed.components) - 1 in parsed.template_positions and last not in (
        "{ctor}",
        "{dtor}",
        "{op:cv}",
    )
    ret = types.pop(0) if returns else None
    if not types:
        return None
    return s[:end], ret, tuple(types)


def instantiation_keys(symbols: Iterable[str]) -> set[str]:
    """The instantiation keys (exact name encodings) of *symbols*."""
    return {sig[0] for s in symbols if (sig := instantiation_signature(s))}


@memoized(maxsize=1 << 16)
def _name_key(symbol: str) -> str | None:
    """The name encoding of a template instantiation's *symbol*, even when
    its parameter list does not parse (an ABI tag, an unsupported type)."""
    if not symbol.startswith("_Z"):
        return None
    parsed = _parsed(symbol)
    if parsed is None or not parsed.template_positions:
        return None
    end = _name_end(symbol[2:])
    return None if end is None else symbol[2 : 2 + end]


def _keys(symbols: Iterable[str]) -> Counter[str]:
    """How many symbols carry each name key: an overload whose parameters do
    not parse still counts, so it keeps its key ambiguous."""
    counts: Counter[str] = Counter()
    for symbol in symbols:
        key = _name_key(symbol)
        if key is not None:
            counts[key] += 1
    return counts


def _unique_signatures(
    symbols: Iterable[str],
) -> dict[str, tuple[str, str | None, tuple[str, ...]]]:
    """Each name key carried by exactly one of *symbols*, with that symbol's
    signature (absent when it does not parse)."""
    symbols = list(symbols)
    counts = _keys(symbols)
    return {
        sig[0]: sig
        for s in symbols
        if (sig := instantiation_signature(s)) and counts[sig[0]] == 1
    }


def uniquely_replaced_keys(old: AbiSnapshot, new: AbiSnapshot) -> set[str]:
    """Keys ``pair_instantiation_replacements`` confirms as replaced: one
    declared function carries each on each side, and the two signatures
    form a pair (``replacement_kind``)."""
    olds = _unique_signatures(f.mangled for f in old.declarations.functions)
    news = _unique_signatures(f.mangled for f in new.declarations.functions)
    return {
        k
        for k, sig in olds.items()
        if k in news and replacement_kind(sig, news[k]) is not None
    }


# A back-reference into the substitution table (S_, S0_, SA_), not a
# standard abbreviation (St, Sa, Ss, ...).
_SUBSTITUTION_REF = re.compile(r"S[0-9A-Z]*_")
_BUILTIN = re.compile(r"[a-z]|D[a-z]")


def replacement_kind(
    old_sig: tuple[str, str | None, tuple[str, ...]],
    new_sig: tuple[str, str | None, tuple[str, ...]],
) -> ChangeKind | None:
    """The one signature finding two same-key signatures prove, or ``None``.

    A changed return type renumbers the substitutions the parameters refer
    back to, so when both encodings moved the parameters' own change is not
    established. Equal parameter text means equal types only when no
    back-reference can point into a return type that moved; a builtin
    return is never a substitution candidate.
    """
    _, old_ret, old_params = old_sig
    _, new_ret, new_params = new_sig
    if old_ret != new_ret:
        same = old_params == new_params and (
            all(_BUILTIN.fullmatch(r or "") for r in (old_ret, new_ret))
            or not any(_SUBSTITUTION_REF.search(p) for p in old_params)
        )
        return ChangeKind.FUNC_RETURN_CHANGED if same else None
    return ChangeKind.FUNC_PARAMS_CHANGED if old_params != new_params else None


def pair_instantiation_replacements(
    changes: list[Change],
    old_functions: Iterable[str],
    new_functions: Iterable[str],
) -> list[Change]:
    """*changes* with each provable instantiation removal/addition pair
    replaced by one signature finding. *old_functions*/*new_functions* are
    each side's full set of function symbols (exported or declared), against
    which a key must be unique. Every other change passes through in order.
    """
    removed: dict[str, tuple[Change, tuple[str, str | None, tuple[str, ...]]]] = {}
    added: dict[str, tuple[Change, tuple[str, str | None, tuple[str, ...]]]] = {}
    for change in changes:
        if not change.symbol or (change.kind not in _REMOVALS | _ADDITIONS):
            continue
        if change.modulation_reason == "declaration_removed_export_kept":
            continue  # its export survives: not a replaced instantiation
        sig = instantiation_signature(change.symbol)
        if sig is None:
            continue
        side = removed if change.kind in _REMOVALS else added
        if sig[0] in side:
            side[sig[0]] = (change, ("", None, ()))  # ambiguous: never pairs
        else:
            side[sig[0]] = (change, sig)
    keys = {k for k in removed if k in added and removed[k][1][0] and added[k][1][0]}
    if not keys:
        return changes
    old_counts = _keys(old_functions)
    new_counts = _keys(new_functions)

    replaced: dict[int, Change] = {}
    dropped: set[int] = set()
    for key in keys:
        if old_counts[key] != 1 or new_counts[key] != 1:
            continue
        removal, old_sig = removed[key]
        addition, new_sig = added[key]
        kind = replacement_kind(old_sig, new_sig)
        if kind is None:
            continue
        parsed = entity_name_components(removal.symbol)
        name = "::".join(parsed.components) if parsed else removal.symbol
        replaced[id(removal)] = make_change(
            kind,
            symbol=removal.symbol,
            name=name,
            old=removal.symbol,
            new=addition.symbol,
            description=(
                f"Template instantiation {name}: "
                + (
                    "parameters changed"
                    if kind is ChangeKind.FUNC_PARAMS_CHANGED
                    else "return type changed"
                )
                + f" ({removal.symbol} -> {addition.symbol})"
            ),
            entity_id=removal.entity_id,
            symbol_binding=removal.symbol_binding,
        )
        dropped.add(id(addition))
    if not replaced:
        return changes
    return [replaced.get(id(c), c) for c in changes if id(c) not in dropped]
