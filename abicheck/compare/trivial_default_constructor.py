# SPDX-License-Identifier: Apache-2.0
"""A class whose default constructor stops being trivial.

``struct V { int a = 1; };`` still makes a ``V``, but a member initializer makes
the constructor non-trivial, and a union of the client that holds a ``V`` then has
no default constructor ([class.default.ctor]/2). ``= {}`` and a constructor of the
union's own go on working, so the edit is a risk and no break of every caller.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.change_catalog.registry import Verdict
from ..model.source_name_table import OWN_CONSTRUCTORS
from .constructor_replacement import constructed_class
from .trivial_copy_use import contained_records

if TYPE_CHECKING:
    from ..model import AbiSnapshot, RecordType
    from ..model.change import Change

__all__ = ["grade_first_initializer"]


def _has_trivial_default(record: RecordType, side: AbiSnapshot, depth: int = 4) -> bool:
    """Whether the declarations prove that *record* has a trivial default
    constructor."""
    owner = record.qualified_name or record.name
    facts = (record.vtable_fact, record.virtual_bases_fact)
    if (
        not depth
        or any(f is None or not f.is_present or f.value for f in facts)
        or any(field.default is not None for field in record.fields)
    ):
        return False
    declared = any(
        constructed_class(f) == owner and f.is_compiler_generated is not True
        for f in side.declarations.functions
    )
    # ``""``: each of them is ``= default``.
    if declared and (side.cxx_source_names or {}).get(OWN_CONSTRUCTORS + owner) != "":
        return False
    parts = contained_records(record, side)
    return parts is not None and all(
        _has_trivial_default(part, side, depth - 1) for part in parts
    )


def grade_first_initializer(
    change: Change, record: RecordType, side: AbiSnapshot
) -> Change:
    """*change* gave a member of *record* its first initializer."""
    if _has_trivial_default(record, side):
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = "field_default_initializer_changed.trivial_default"
        change.modulation_reason = (
            "The default constructor of the class is not trivial any more: a union "
            "that holds the class has no default constructor of its own."
        )
    return change
