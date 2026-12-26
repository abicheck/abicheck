# SPDX-License-Identifier: Apache-2.0
"""An attribute that a typedef gained or lost under the same name.

``typedef struct rec rec_t __attribute__((aligned(16)));`` is a type of its own
alignment, and no slot that names ``rec_t`` shows it. A library built with the
stricter one may store through a ``rec_t *`` with an aligned move, which traps on
the object an old client allocated. The other way round the client is the one that
relies on an alignment the library no longer gives.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.surface_facts import is_binary_exported
from .declaration_equality import renamer
from .member_types import INTEGER_BITS
from .scope_names import finding
from .typedef_type_identity import TAGS

if TYPE_CHECKING:
    from ..model.change import Change
    from .source_name_side import SourceNameSide

__all__ = ["typedef_attribute_changes"]


def _attributes(rows: Mapping[str, str]) -> dict[str, dict[str, int]]:
    return dict(zip(rows, map(json.loads, rows.values()), strict=True))


def _natural(side: SourceNameSide, name: str) -> int | None:
    """The alignment in bytes of the type *name* names, where it is known."""
    for _ in range(8):
        target = side.typedefs.get(name) or side.typedefs.get(name.rpartition("::")[2])
        if target is None:
            break
        name = target.split()[-1] if target.split()[0] in TAGS else target
    record = side.types.get(name)
    if record is not None:
        return record.alignment_bits // 8 if record.alignment_bits else None
    bits = {"float": 32, "double": 64}.get(name) or INTEGER_BITS.get(name)
    return bits // 8 if bits else None


def _crosses(name: str, sides: Iterable[SourceNameSide]) -> bool:
    """Whether an exported function or variable names the typedef."""
    leaf = name.rpartition("::")[2]
    without = renamer({name: "", leaf: ""})
    return any(
        without(spelled) != spelled
        for side in sides
        for spelled in (
            *(v.type for v in side.variables if is_binary_exported(v)),
            *(
                text
                for f in side.functions.values()
                if is_binary_exported(f)
                for text in (f.return_type, *(p.type for p in f.params))
            ),
        )
    )


def typedef_attribute_changes(
    old: SourceNameSide, new: SourceNameSide
) -> Iterator[Change]:
    if any(
        keys.TYPEDEF_ATTRIBUTES_MODELLED not in keys.attribute_vocabulary(side.table)
        for side in (old, new)
    ):
        return
    before, after = (side.rows(keys.TYPEDEF_ATTRIBUTES) for side in (old, new))
    stated = [_attributes(before), _attributes(after)]
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) == after.get(name) or not (
            old.declares(name) and new.declares(name)
        ):
            continue
        had, has = stated[0].get(name, {}), stated[1].get(name, {})
        first = had.get("aligned") or _natural(old, name)
        last = has.get("aligned") or _natural(new, name)
        if first != last:
            change = finding(
                ChangeKind.TYPE_ALIGNMENT_CHANGED,
                name,
                f"Alignment of the typedef {name} changed from "
                f"{first or 'the natural one'} to {last or 'the natural one'} bytes",
                str(first or "natural"),
                str(last or "natural"),
            )
            if not _crosses(name, (old, new)):
                change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
                change.modulation_rule = "type_alignment_changed.typedef_not_shared"
                change.modulation_reason = (
                    "No exported function or variable names the typedef."
                )
            yield change
        moved = had.get("address_space") != has.get("address_space")
        if moved or ("may_alias" in had and "may_alias" not in has):
            texts = [
                ", ".join(sorted(side.keys() - {"aligned"})) or "none"
                for side in (had, has)
            ]
            change = finding(
                ChangeKind.TYPEDEF_BASE_CHANGED,
                name,
                f"Attributes of the typedef {name} changed: {texts[0]} -> {texts[1]}",
                *texts,
            )
            if not moved:
                change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
                change.modulation_rule = "typedef_base_changed.may_alias"
                change.modulation_reason = (
                    "Rebuilt code that reads another object through the typedef may "
                    "no longer do so ([basic.lval]); it still compiles."
                )
            yield change
