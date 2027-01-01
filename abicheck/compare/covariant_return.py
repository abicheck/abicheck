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

"""Return types that hand back the same address.

``FUNC_RETURN_CHANGED`` compares the spelled return type. A pointer or
reference return that changes from ``B*`` to ``D*``, where every step of the
derivation from ``D`` to ``B`` is a non-virtual base at offset 0, hands old
callers the very address they expect to treat as a ``B*``: the return type is
not in a non-template function's mangled name, and a virtual overrider with
such a covariant return needs no this-adjusting thunk and gets no new vtable
slot (Itanium C++ ABI 2.5.3). That is not an ABI break, so such a change is
re-kinded ``FUNC_RETURN_COVARIANT_NARROWED`` (compatible with risk: rebuilt
callers see the narrower type).

A function that returns ``T &`` or ``T &&`` and now returns ``T *`` (or the
reverse) also hands back the same address in the same register: the ABI passes a
reference as a pointer (Itanium C++ ABI 3.1.2). An old client keeps working,
and source that uses the result stops compiling, so the finding is graded as an
API break.

It runs once per comparison after the detectors, like
``compare.abi_equivalent_retype``. It never raises a verdict, and it re-kinds
only what the new snapshot proves: an unknown base offset, a virtual base, a
cv or pointer-kind difference, or a class it cannot find keeps the break.
"""

from __future__ import annotations

from collections import Counter

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.entities import RecordType
from ..model.execution_cache import memoized
from ..model.fact import replace_with_fact_sync
from ..model.snapshot import AbiSnapshot
from .slot_types import SlotTypes

__all__ = [
    "narrowed_to_offset_zero_base",
    "plain_class_pointer",
    "refine_covariant_returns",
    "refine_same_address_returns",
]

_CV = frozenset({"const", "volatile"})
_TAGS = frozenset({"struct", "class"})
_SIGILS = frozenset({"*", "&", "&&"})


def _tokens(spelling: str) -> list[str]:
    """*spelling* as words and declarator tokens (``&&`` kept whole)."""
    out: list[str] = []
    for word in spelling.replace("*", " * ").replace("&", " & ").split():
        if word == "&" and out and out[-1] == "&":
            out[-1] = "&&"
        else:
            out.append(word)
    return out


def _is_class_name(token: str) -> bool:
    parts = token.split("::")
    if parts and parts[0] == "":
        parts = parts[1:]
    return bool(parts) and all(p.isidentifier() for p in parts)


@memoized(maxsize=4096)
def _split(spelling: str | None) -> tuple[str, str, str, str] | None:
    """``(leading cv, class name, sigil, trailing cv)`` of a spelling that is
    one class name behind exactly one pointer or reference declarator, else
    None (a template argument list, a function type, a second declarator)."""
    if spelling is None:
        return None
    toks = _tokens(spelling)
    sigils = [i for i, t in enumerate(toks) if t in _SIGILS]
    if len(sigils) != 1:
        return None
    at = sigils[0]
    head, tail = toks[:at], toks[at + 1 :]
    words = [t for t in head if t not in _TAGS]
    names = [t for t in words if t not in _CV]
    if len(names) != 1 or not _is_class_name(names[0]) or len(tail) > 1:
        return None
    if tail and tail[0] not in _CV:
        return None
    pre = " ".join(sorted(t for t in words if t in _CV))
    name = "::".join(part for part in names[0].split("::") if part)
    return pre, name, toks[at], " ".join(tail)


def plain_class_pointer(spelling: str) -> str | None:
    """The bare class in an unqualified, single-level pointer result."""
    parsed = _split(spelling)
    if parsed is None:
        return None
    pre, name, sigil, post = parsed
    if pre or post or sigil != "*" or not name.isidentifier():
        return None
    return name


def _records_named(snap: AbiSnapshot, name: str) -> dict[str, RecordType]:
    """The records that *name*, written with any or no scope, can name."""
    if "::" in name:
        index = snap.type_by_name(name)
        if index is not None and _full_name(index) == name:
            return {name: index}
    return {
        full: record
        for record in snap.declarations.types
        if (full := record.qualified_name or record.name) == name
        or full.endswith(f"::{name}")
    }


def _record(snap: AbiSnapshot, name: str, scope: str = "") -> RecordType | None:
    """The one record *name* means in *scope*, or ``None``."""
    found = _records_named(snap, name.removeprefix("::"))
    if len(found) > 1:
        while scope:
            scope = scope.rpartition("::")[0]
            if near := found.get(f"{scope}::{name}" if scope else name):
                return near
        return None
    return next(iter(found.values()), None)


def _full_name(record: RecordType) -> str:
    return record.qualified_name or record.name


def _class_name(snap: AbiSnapshot, name: str, symbol: str) -> str | None:
    """The full name of the class that a result spelled *name* leads to."""
    function = snap.function_map.get(symbol)
    fact = function.return_type_identities_fact if function is not None else None
    if fact is not None and fact.is_present and len(fact.value or ()) == 1:
        return (fact.value or ("",))[0]
    record = _record(snap, name)
    if record is not None:
        return _full_name(record)
    # Nothing declares the class here: only a name that is written the same way
    # in the base list can be it.
    return None if _records_named(snap, name) else name


def _bases_at_zero(snap: AbiSnapshot, rec: RecordType) -> list[str]:
    """The full names of the non-virtual direct bases at a known offset 0."""
    virtual = set(rec.resolved_virtual_bases())
    bases = rec.resolved_bases()
    fact = rec.cxx_direct_bases_fact
    direct = fact.value if fact.is_present and fact.value else ()
    known = [d.identity for d in direct] if len(direct) == len(bases) else []
    leaves = [b.rpartition("::")[2] for b in bases]
    shared = Counter(leaves)
    found = []
    for at, (base, leaf) in enumerate(zip(bases, leaves, strict=True)):
        offset = rec.base_offsets.get(base)
        if offset is None and shared[leaf] == 1:
            offset = rec.base_offsets.get(leaf)
        if base in virtual or offset != 0:
            continue
        if known:
            found.append(known[at])
        elif parent := _record(snap, base, _full_name(rec)):
            found.append(_full_name(parent))
        elif not _records_named(snap, base):
            found.append(base)
    return found


def narrowed_to_offset_zero_base(
    derived: str, base: str, snap: AbiSnapshot, _depth: int = 0
) -> bool:
    """Whether *base* is reached from *derived* through non-virtual bases each
    at a known offset 0 in *snap*. Both are full names."""
    if _depth > 32:
        return False
    rec = _record(snap, derived)
    if rec is None:
        return False
    return any(
        name == base or narrowed_to_offset_zero_base(name, base, snap, _depth + 1)
        for name in _bases_at_zero(snap, rec)
    )


def _covariant(change: Change, old: AbiSnapshot, new: AbiSnapshot) -> bool:
    old_s = _split(change.old_value)
    new_s = _split(change.new_value)
    if old_s is None or new_s is None:
        return False
    (o_pre, o_name, o_sig, o_post), (n_pre, n_name, n_sig, n_post) = old_s, new_s
    if (o_pre, o_sig, o_post) != (n_pre, n_sig, n_post):
        return False
    base = _class_name(old, o_name, change.symbol)
    derived = _class_name(new, n_name, change.symbol)
    if base is None or derived is None or base == derived:
        return False
    return narrowed_to_offset_zero_base(derived, base, new)


def _same_address(change: Change, types: SlotTypes) -> bool:
    """Whether the result is a reference to a type on one side and a pointer to
    the same type on the other, with every name resolved on its own side."""
    if "&" not in f"{change.old_value}{change.new_value}":
        return False
    returned = types.returned[change.symbol]
    pair = types.types[returned] if returned is not None else None
    if returned is None or pair is None:
        return False
    if {pair[0][0], pair[1][0]} not in ({"*", "&"}, {"*", "&&"}, {"&", "&&"}):
        return False
    # An unscoped spelling can name two entities, which the frontend tells apart.
    entities = {returned.old.entity, returned.new.entity} - {None}
    return pair[0][-1] == pair[1][-1] and len(entities) < 2


def refine_same_address_returns(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    """Grade a result that changed only between a reference and a pointer."""
    types = SlotTypes(old, new)
    graded = {
        change.symbol
        for change in changes
        if change.kind is ChangeKind.FUNC_RETURN_CHANGED
        and _same_address(change, types)
    }
    if not graded:
        return
    for change in changes:
        if (
            change.symbol in graded
            and change.effective_verdict is None
            and change.kind
            in (
                ChangeKind.FUNC_RETURN_CHANGED,
                ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
            )
        ):
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_rule = f"{change.kind.value}.same_address"
            change.modulation_reason = (
                "A reference is returned as a pointer: the same address in the "
                "same register."
            )


def refine_covariant_returns(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* with each provably offset-0 covariant return narrowing
    re-kinded; every other change passes through unchanged and in order."""
    out: list[Change] = []
    for change in changes:
        if change.kind is ChangeKind.FUNC_RETURN_CHANGED and _covariant(
            change, old, new
        ):
            change = replace_with_fact_sync(
                change,
                kind=ChangeKind.FUNC_RETURN_COVARIANT_NARROWED,
                description=(
                    f"Return type narrowed to a derived class at offset 0: "
                    f"{change.symbol} {change.old_value} -> {change.new_value} "
                    "(same address, same mangled name, no new vtable slot)"
                ),
            )
        out.append(change)
    return out
