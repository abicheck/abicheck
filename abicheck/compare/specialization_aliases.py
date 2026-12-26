# SPDX-License-Identifier: Apache-2.0
"""The member aliases of a class template's written specializations.

``Tr<int>::V`` names what ``template <> struct Tr<int>`` says, or the primary
definition's ``V`` with ``T`` replaced when no specialization is written for
``int``. Adding, removing or editing one can so give the same spelling another
type.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping

from ..model import source_name_table as keys
from ..model.specialization_spelling import split_top_level

__all__ = ["specialized_aliases"]


def _members(body: str) -> tuple[dict[str, str], bool]:
    """``({alias: target}, whether it has bases)`` of one specialization."""
    aliases, derived = {}, False
    for kind, name, spelled in keys.specialization_members(body):
        if kind == "type":
            aliases[name] = spelled
        derived |= kind == "base"
    return aliases, derived


def _of_primary(
    table: Mapping[str, str], template: str, arguments: str, leaf: str
) -> str | None:
    """What *leaf* names in the primary definition for *arguments*, or ``None``
    when it has no such alias or a pack hides which argument goes where."""
    target = table.get(f"{keys.TEMPLATE_ALIAS}{template}::{leaf}")
    if target is None:
        return None
    given = [text.strip() for text in split_top_level(arguments, ",")]
    named = keys.type_parameters(target)
    declared = keys.decode_parameters(
        table.get(keys.TEMPLATE_PARAMETERS + template, "[]")
    )
    if named and (
        max(named) >= len(given) or any(keys.parameter_marks(p)[1] for p in declared)
    ):
        return None
    return keys.with_arguments(target, given)


def specialized_aliases(
    old: Mapping[str, str], new: Mapping[str, str]
) -> Iterator[tuple[str, str, str | None]]:
    """``(name, old target, new target)`` of each that names another type;
    the new target is ``None`` for a name that is gone."""
    before, after = (
        keys.family_rows(table, keys.TEMPLATE_SPECIALIZATIONS) for table in (old, new)
    )
    declared: dict[str, set[str]] = {}
    for name in keys.family_rows(old, keys.TEMPLATE_ALIAS):
        owner, _, leaf = name.rpartition("::")
        declared.setdefault(owner, set()).add(leaf)
    for template in sorted(before.keys() | after.keys()):
        was, now = (keys.decode_mapping(r.get(template)) for r in (before, after))
        for arguments in sorted(was.keys() | now.keys()):
            if was.get(arguments) == now.get(arguments):
                continue
            old_aliases, _ = _members(was.get(arguments, "[]"))
            new_aliases, derived = _members(now.get(arguments, "[]"))
            leaves = old_aliases.keys() | new_aliases.keys()
            if arguments not in was:
                leaves |= declared.get(template, set())
            for leaf in sorted(leaves):
                target = old_aliases.get(leaf)
                if arguments not in was:
                    target = _of_primary(old, template, arguments, leaf)
                current = new_aliases.get(leaf)
                if arguments not in now:
                    current = _of_primary(new, template, arguments, leaf)
                if target is None or target == current:
                    continue
                if current is None and (derived or arguments not in now):
                    continue  # inherited, or a removal its own finding reports
                yield f"{template}<{arguments}>::{leaf}", target, current
