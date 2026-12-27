# SPDX-License-Identifier: Apache-2.0
"""Whether a type the new header only declares was still compared.

Hiding a definition breaks source and changes no built client by itself. The
library may have changed the type in the same release, which is why most types
are hidden, and then a client that holds one by value, or reads a member,
breaks. Only debug information on both sides compares the hidden definition.
"""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import EnumType, RecordType
from ..model.snapshot import AbiSnapshot
from .debug_layout_view import debug_layout_view

_Declared = RecordType | EnumType

__all__ = ["hidden_definition_compared", "not_compared"]


def not_compared(
    name: str, old: _Declared, new: _Declared, *, debug_only: bool = False
) -> Change:
    """The finding that a hidden definition may have changed unseen.

    *debug_only*: no header was read, and the new debug information only
    declares the type."""
    held, risk = (
        ("values", "the library may have renumbered them")
        if isinstance(new, EnumType)
        else ("size and offsets", "the library may have changed them")
    )
    cause = (
        "the new debug information only declares the type"
        if debug_only
        else "the new header only declares the type, and no debug information on "
        "both sides defines it"
    )
    return make_change(
        ChangeKind.LAYOUT_UNVERIFIABLE,
        symbol=name,
        name=name,
        description=(
            f"'{name}' {held} could not be verified: {cause}. A built "
            f"client keeps the old {held}, and {risk}. Rebuild both with debug "
            "info to confirm."
        ),
        qualified_name=new.qualified_name or new.name,
        entity_id=old.entity_id or new.entity_id,
    )


def hidden_definition_compared(
    old: AbiSnapshot, new: AbiSnapshot, declared: _Declared
) -> bool:
    """Whether the debug information of both sides defines *declared* once, so
    the debug detectors compare its layout or its values."""
    name = declared.qualified_name or declared.name
    for side in (old, new):
        view = debug_layout_view(side)
        layout = view.layout
        if not view.present:
            return False
        if isinstance(declared, EnumType):
            once = name in view.enums and not layout.enum_odr_conflicts.get(name)
        else:
            once = name in view.records and not layout.struct_odr_conflicts.get(name)
        if not once:
            return False
    return True
