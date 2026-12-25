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
"""Whether a C++ client's use of a retyped enumeration slot still compiles.

C++ converts nothing to an enumeration implicitly, and a scoped enumeration to
nothing ([conv.integral], [conv.prom]). So a slot whose type changes between an
enumeration and another type of the same representation keeps its ABI, and
still stops ``Old value = call();`` from compiling.

C converts between enumerations and integers freely, so it has no such rule. A
header is often read as C++ whatever its clients are, so an interface that has
nothing only C++ can use counts as C.
"""

from __future__ import annotations

import re

from ..model import AbiSnapshot, EnumType
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.encoded_type_match import BUILTIN_TYPE_NAMES
from ..model.surface_facts import is_binary_exported
from ..model.vocabulary import AccessLevel

__all__ = ["enum_conversion_lost", "enum_conversion_verdict"]

_FIELDS = frozenset(
    {ChangeKind.TYPE_FIELD_TYPE_CHANGED, ChangeKind.STRUCT_FIELD_TYPE_CHANGED}
)
#: Slots a client also stores into.
_WRITTEN = _FIELDS | {ChangeKind.VAR_TYPE_CHANGED}

_WORD = re.compile(r"[A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*")
_IGNORED = frozenset({"const", "volatile", "enum"})


def _named(spelling: str) -> str | None:
    """The one type name of a by-value spelling, ``""`` for a builtin type."""
    if re.search(r"[^\w\s:]", spelling):
        return None
    names = [n for n in _WORD.findall(spelling) if n not in _IGNORED]
    if names and BUILTIN_TYPE_NAMES.issuperset(names):
        return ""
    return re.sub(r"\s", "", names[0]) if len(names) == 1 else None


def _enums(snapshot: AbiSnapshot, name: str) -> list[EnumType]:
    """Every enumeration *name* can mean: same leaf, and the scopes it spells
    in order (an inline namespace may be missing from the spelling)."""
    scopes = name.split("::")
    found = []
    for enum in snapshot.declarations.enums:
        full = iter((enum.qualified_name or enum.name).split("::"))
        if enum.name.rsplit("::", 1)[-1] == scopes[-1] and all(
            scope in full for scope in scopes
        ):
            found.append(enum)
    return found


def _aliased(snapshot: AbiSnapshot, name: str) -> set[str]:
    """Every type that an alias spelled *name* can mean in some scope."""
    declarations = snapshot.declarations
    leaf = name.rsplit("::", 1)[-1]
    found = {
        target
        for alias, target in declarations.typedefs_qualified.items()
        if alias == name or alias.endswith(f"::{name}")
    }
    if not found and leaf in declarations.typedefs:
        found = {declarations.typedefs[leaf]}
    return found


def _slot_enums(snapshot: AbiSnapshot, name: str) -> list[EnumType]:
    """:func:`_enums`, also through aliases (``sycl::access_mode``)."""
    found = _enums(snapshot, name)
    seen, names = {name}, [] if found else [name]
    while names:
        targets = {_named(t) or "" for t in _aliased(snapshot, names.pop())}
        for target in targets - seen - {""}:
            seen.add(target)
            if enums := _enums(snapshot, target):
                found.extend(enums)
            else:
                names.append(target)
    return found


def _c_interface(snapshot: AbiSnapshot) -> bool:
    """Whether C clients can use all of *snapshot*: no exported C++ name, no
    scoped enumeration, and no name in a namespace or a class."""
    if snapshot.language_profile == "c":
        return True
    declarations = snapshot.declarations
    names = [e.qualified_name or e.name for e in declarations.enums]
    names += [t.qualified_name or t.name for t in declarations.types]
    return not (
        any(e.is_scoped for e in declarations.enums)
        or any("::" in name for name in names)
        or any(
            f.mangled.startswith(("_Z", "?")) and is_binary_exported(f)
            for f in declarations.functions
        )
    )


def enum_conversion_lost(
    old: AbiSnapshot, new: AbiSnapshot, before: str, after: str, *, written: bool
) -> bool:
    """Whether a client of a *before* slot needs a cast once it is *after*.

    The client reads the slot into a *before* object. With *written* it also
    stores a *before* value into the slot, as it does with a field or variable.
    ``False`` when a name is not known to be an enumeration or a builtin type,
    or can mean the same enumeration on both sides.
    """
    if _c_interface(old) and _c_interface(new):
        return False
    names = _named(before), _named(after)
    if None in names:
        return False
    was, now = (
        _slot_enums(side, name) if name else []
        for side, name in zip((old, new), names, strict=True)
    )
    if any(name and not found for name, found in zip(names, (was, now), strict=True)):
        return False
    if {e.qualified_name or e.name for e in was} & {
        e.qualified_name or e.name for e in now
    }:
        return False
    # Reading converts new to old, and writing converts old to new.
    read = bool(was) or any(e.is_scoped for e in now)
    return read or (written and bool(now))


def _private_member(change: Change, old: AbiSnapshot) -> bool:
    """Whether *change* is about a field that no client can name."""
    if change.kind not in _FIELDS:
        return False
    owner, name = change.symbol, change.field_name
    # The DWARF finding's symbol is the field, the header finding's is the class.
    if name is None or change.kind is ChangeKind.STRUCT_FIELD_TYPE_CHANGED:
        owner, _, name = owner.rpartition("::")
    return any(
        field.name == name and field.access is AccessLevel.PRIVATE
        for record in old.declarations.types
        if owner in (record.name, record.qualified_name)
        for field in record.fields
    )


def enum_conversion_verdict(
    change: Change, old: AbiSnapshot, new: AbiSnapshot
) -> Verdict | None:
    """``API_BREAK`` for an ABI-equal retype of a result, field or variable that
    :func:`enum_conversion_lost` stops clients from compiling, else ``None``."""
    if _private_member(change, old):
        return None
    written = change.kind in _WRITTEN
    if not written and change.kind is not ChangeKind.FUNC_RETURN_CHANGED:
        return None
    lost = enum_conversion_lost(
        old,
        new,
        change.old_value or "",
        change.new_value or "",
        # No client stores into a const slot.
        written=written and "const" not in _WORD.findall(change.old_value or ""),
    )
    return Verdict.API_BREAK if lost else None
