# SPDX-License-Identifier: Apache-2.0
"""How far a lost trivial copy reaches a binary built before it.

``std::is_trivially_copyable`` covers more than the calling convention. The
Itanium C++ ABI (1.1, "non-trivial for the purposes of calls") passes a class
by address when a copy constructor, move constructor or destructor is
non-trivial, or all of the constructors are deleted; assignment has no part in
it. So a class that only gained an assignment operator is still passed and
returned as before, and one whose convention did change breaks a caller only
where its value, or an array of it, crosses the library's boundary.

``TRIVIALLY_COPYABLE_LOST`` stays a break unless the headers of both sides
show that no such crossing exists. What remains then is a source risk: a
client that copies the class with ``memcpy`` or asserts the trait.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import TYPE_CHECKING

from ..model.change_catalog.registry import Verdict
from .aggregate_initialization import stands_alone
from .constructor_replacement import constructed_class, copies_or_moves

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Fact, RecordType
    from ..model.change import Change

__all__ = ["grade_trivially_copyable_lost"]

_RULE = "trivially_copyable_lost.no_value_crosses"


def grade_trivially_copyable_lost(
    change: Change,
    records: tuple[RecordType, RecordType],
    sides: tuple[AbiSnapshot, AbiSnapshot],
) -> Change:
    """*change* graded ``COMPATIBLE_WITH_RISK`` when no value or array of the
    record crosses a library call under another convention."""
    # The Microsoft x64 ABI lets a user-provided assignment move a result.
    if any(side.platform == "pe" or not side.from_headers for side in sides):
        return change
    now = _passed_in_registers(records[1], sides[1])
    if now is None:
        return change
    # The old record is trivially copyable: whatever constructor could copy it
    # into a call is trivial, stated or not.
    was = records[0].trivial_for_calls is not False
    if was is now:
        reason = "calls pass it as before: only assignment became non-trivial"
    elif any(
        _crosses(record, side) for record, side in zip(records, sides, strict=True)
    ):
        return change
    else:
        reason = "no declared function takes or returns it by value or as an array"
    change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
    change.modulation_rule = _RULE
    change.modulation_reason = reason
    change.description = (
        f"'{change.symbol}' is no longer trivially copyable; {reason}. A client "
        "that copies it with memcpy or requires std::is_trivially_copyable is affected."
    )
    return change


def _passed_in_registers(
    record: RecordType, side: AbiSnapshot, depth: int = 4
) -> bool | None:
    """``trivial_for_calls``, or what the declarations prove in its place.

    CastXML alone states no calling convention, yet lists implicit members:
    a class whose copy, move and destructor are all the compiler's, and whose
    fields are scalars or such classes, is trivial for calls.
    """
    if record.trivial_for_calls is not None:
        return record.trivial_for_calls
    if record.is_trivially_copyable is True:
        return True
    owner = record.qualified_name or record.name
    copies = destructor = False
    for function in side.declarations.functions:
        is_destructor = function.mangled == f"~{owner}"
        if not is_destructor and not (
            constructed_class(function) == owner and copies_or_moves(function, owner)
        ):
            continue
        if function.is_compiler_generated is not True:
            return None
        destructor, copies = destructor or is_destructor, copies or not is_destructor
    if not (copies and destructor and depth) or not stands_alone(record):
        return None
    others = {t.qualified_name or t.name: t for t in side.declarations.types}
    enums = {e.qualified_name or e.name for e in side.declarations.enums}
    for member in record.fields:
        fact = member.type_identities_fact
        if fact is None or not fact.is_present:
            return None
        for name in fact.value or ():
            part = others.get(name)
            if name in enums or "*" in member.type or "&" in member.type:
                continue
            if part is None or not _passed_in_registers(part, side, depth - 1):
                return None
    return True


def _crosses(record: RecordType, side: AbiSnapshot) -> bool:
    """Whether a function *side* declares may hand over a value of *record*,
    or a pointer that may lead to an array of it."""
    identity = record.qualified_name or record.name
    # With no declarator behind it the name is a value: ``optional<T>`` and
    # ``void (*)(T)`` hold one, ``const T &`` and ``T *`` do not.
    name = re.compile(
        rf"(?<!\w){re.escape(record.name)}(?!\w|::)(\s*(?:const\s*)?[*&])?"
    )

    def held(text: str) -> bool:
        return any(not found[1] for found in name.finditer(text))

    for spelling, depth, identities, returned in _signature_types(side):
        about = name.search(spelling) is not None or (
            identities is not None and identity in (identities.value or ())
        )
        if not about:
            continue
        if held(spelling):
            return True
        # An array this side allocates carries an element count exactly when
        # the destructor is non-trivial (Itanium 2.7).
        if depth > 1 or (returned and depth):
            return True
        if not depth and "&" not in spelling:
            return True
    return any("(" in text and held(text) for text in _other_types(side))


def _signature_types(
    side: AbiSnapshot,
) -> Iterator[tuple[str, int, Fact[tuple[str, ...]] | None, bool]]:
    for function in side.declarations.functions:
        if function.is_compiler_generated is True:
            continue
        for param in function.params:
            yield param.type, param.pointer_depth, param.type_identities_fact, False
        yield (
            function.return_type,
            function.return_pointer_depth,
            function.return_type_identities_fact,
            True,
        )


def _other_types(side: AbiSnapshot) -> Iterator[str]:
    """Types that may name a function taking the record: a callback."""
    declarations = side.declarations
    yield from declarations.typedefs_qualified.values()
    yield from (variable.type for variable in declarations.variables)
    for record in declarations.types:
        yield from (member.type for member in record.fields)
