# SPDX-License-Identifier: Apache-2.0
"""An alignment attribute that an alias gained, lost or changed.

``typedef struct {...} t __attribute__((aligned(64)))`` aligns ``t`` and leaves
the struct as it was, so no record comparison can see it. A client that
allocates a ``t`` or embeds one in its own struct uses the alignment of the
header it was built with.

An alias with an entry in ``TYPEDEF_SLOT`` is proven to be a plain name. One
with neither entry is unknown and is not compared.
"""

from __future__ import annotations

import re

from ..diff_helpers import make_change
from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.resolved_type import ALIGNMENT_SLOT, TYPEDEF_SLOT, slot_key

__all__ = ["alias_alignment_changes"]

_TAG = re.compile(r"\b(?:struct|class|union|enum|const|volatile)\b\s*")


def _type_alignment(side: AbiSnapshot, alias: str) -> int | None:
    """Alignment in bits of the type *alias* names, without its attribute."""
    fact = (side.typedef_abi_facts or {}).get(alias)
    if fact is not None and fact.value is not None:
        return fact.value.align * 8
    declared = side.declarations
    name = alias
    for _ in range(16):
        target = declared.typedefs_qualified.get(name, declared.typedefs.get(name))
        target = None if target is None else _TAG.sub("", target).strip()
        # An unnamed record goes by the alias that its definition declares.
        if target is None or target == name or target.startswith("<"):
            break
        name = target
    record = side.type_by_name(name)
    return None if record is None else record.alignment_bits


def _own_alignment(side: AbiSnapshot, alias: str) -> int | None:
    """What the attribute of *alias* adds to its type: ``None`` for nothing."""
    text = (side.resolved_slot_types or {}).get(slot_key(ALIGNMENT_SLOT, alias))
    if text is None or not text.isdigit() or int(text) == _type_alignment(side, alias):
        return None
    return int(text)


def alias_alignment_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    tables = [side.resolved_slot_types or {} for side in (old, new)]
    prefix = slot_key(ALIGNMENT_SLOT, "")
    aliases = {
        key[len(prefix) :] for t in tables for key in t if key.startswith(prefix)
    }
    changes = []
    for alias in sorted(aliases):
        keys = {slot_key(ALIGNMENT_SLOT, alias), slot_key(TYPEDEF_SLOT, alias)}
        if any(keys.isdisjoint(table) for table in tables):
            continue
        before, after = _own_alignment(old, alias), _own_alignment(new, alias)
        if before == after:
            continue
        name = alias.rpartition("::")[2]
        changes.append(
            make_change(
                ChangeKind.TYPE_ALIGNMENT_CHANGED,
                symbol=name,
                name=name,
                old=str(before or _type_alignment(old, alias) or "natural"),
                new=str(after or _type_alignment(new, alias) or "natural"),
                qualified_name=alias,
                entity_id=old.declarations.typedef_entity_ids.get(alias),
            )
        )
    return changes
