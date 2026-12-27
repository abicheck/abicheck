# SPDX-License-Identifier: Apache-2.0
"""One finding for each edit of a class template or a template parameter list.

Several rows of ``model/source_name_table`` can show one edit: the pattern of a
partial specialization and the list of written specializations both hold its
members, and a parameter list has a plain and a typed row. Each reader is asked
here, and what another one already stated is left out.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.type_trait_shorthands import (
    expand_trait_aliases,
    without_trait_namespace,
)
from .pattern_types import PatternTypes
from .template_class_patterns import PatternSide, class_pattern_changes
from .template_declarations import (
    incomparable_classes,
    parameter_changes,
    pattern_friends,
    specialization_changes,
)
from .template_functions import Signature
from .template_head_losses import (
    functions_with_other_restrictions,
    template_head_changes,
)
from .template_heads import function_head_changes
from .template_layouts import stated_layout_changes
from .template_signature import TemplateSignature, accepts_every_call
from .template_surface import strip_template_args

if TYPE_CHECKING:
    from ..model.change import Change
    from .source_name_side import SourceNameSide

__all__ = [
    "class_template_changes",
    "pattern_types",
    "template_parameter_changes",
    "without_stated_friends",
]

#: Where a definition stores its members, by either reader.
_MEMBERS = frozenset(
    {
        ChangeKind.FIELD_RENAMED,
        ChangeKind.TYPE_BASE_CHANGED,
        ChangeKind.TYPE_FIELD_ADDED,
        ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
        ChangeKind.TYPE_FIELD_REMOVED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
    }
)
#: What the list of written specializations states of each.
_SPECIALIZED = _MEMBERS | {
    ChangeKind.CONSTANT_CHANGED,
    ChangeKind.ENUM_MEMBER_REMOVED,
    ChangeKind.ENUM_MEMBER_VALUE_CHANGED,
    ChangeKind.TYPE_REMOVED,
    ChangeKind.VAR_REMOVED,
    ChangeKind.VAR_TYPE_CHANGED,
}


def pattern_types(side: SourceNameSide) -> PatternTypes:
    """What the names in *side*'s patterns mean."""
    return PatternTypes(side.typedefs, side.types.keys(), side.table)


def _pattern_side(side: SourceNameSide) -> PatternSide:
    return PatternSide(
        side.table, side.types, side.declares, pattern_types(side), side.exports
    )


def _specialization(symbol: str) -> str:
    """The partial specialization *symbol* is or belongs to, or ``""``, in one
    spelling: a pattern can keep ``std::is_same_v<T, U>`` where the list of
    written specializations has ``is_same<T, U>::value``."""
    name = expand_trait_aliases(symbol[: symbol.rfind(">") + 1])
    return keys.positional_parameters(without_trait_namespace(name))


def class_template_changes(
    old: SourceNameSide, new: SourceNameSide, survives: Callable[[str], bool]
) -> Iterator[Change]:
    """What changed in the definitions of class templates. *survives* tells
    whether a name that lost its definition is still declared in another form."""
    modelled = all(keys.SPECIALIZATIONS_MODELLED in s.table for s in (old, new))
    specialized = list(specialization_changes(old, new)) if modelled else []
    stated = {_specialization(change.symbol) for change in specialized}
    incomparable = incomparable_classes(old.table, new.table)
    found = [
        change
        for change in class_pattern_changes(
            _pattern_side(old), _pattern_side(new), survives
        )
        if not (
            change.kind in _SPECIALIZED and _specialization(change.symbol) in stated
        )
        and not (change.kind in _MEMBERS and change.symbol in incomparable)
    ]
    yield from found
    known = {(change.kind, change.symbol) for change in found}
    for change in stated_layout_changes(old, new):
        if (change.kind, change.symbol) not in known:
            yield change
    yield from specialized


def without_stated_friends(
    changes: Iterable[Change], old: Mapping[str, str]
) -> Callable[[str, str], str]:
    """A filter ``(function, its rows) -> rows`` that leaves out the friends
    *changes* reports as members of their class template: such a friend has a
    function row, too."""
    stated: set[tuple[str, str]] = set()
    for change in changes:
        if change.kind not in (
            ChangeKind.HIDDEN_FRIEND_REMOVED,
            ChangeKind.FUNC_RETURN_CHANGED,
        ):
            continue
        owner, _, friend = change.symbol.rpartition("::")
        scope = strip_template_args(owner).rpartition("::")[0]
        for signature in pattern_friends(old.get(keys.PATTERN_FACTS + owner, "{}")):
            name, _, parameters = signature.partition("(")
            if name == friend:
                full = f"{scope}::{friend}" if scope else friend
                stated.add((full, f"({parameters}"))

    def rest(name: str, value: str) -> str:
        if not any(name == friend for friend, _ in stated):
            return value
        return json.dumps(
            [
                [result, parameters, qualifiers]
                for result, parameters, qualifiers in json.loads(value)
                if (name, Signature(result, tuple(parameters), qualifiers).key)
                not in stated
            ]
        )

    return rest


def template_parameter_changes(
    old: SourceNameSide, new: SourceNameSide, recorded: frozenset[str]
) -> Iterator[Change]:
    """Templates that take other arguments than before. *recorded* names the
    functions whose record states whether they are static."""
    was, now = pattern_types(old), pattern_types(new)

    def accepts(before: TemplateSignature, after: TemplateSignature) -> bool:
        return accepts_every_call(
            before, after, lambda one, other: was.same(one, now, other, "")
        )

    # The typed rows also hold conditions, alias and variable templates.
    typed = list(template_head_changes(old.table, new.table, accepts))
    listed: list[Change] = []
    if all(keys.SPECIALIZATIONS_MODELLED in side.table for side in (old, new)):
        listed += parameter_changes(old, new)
    # What a caller must add has a kind of its own, and an unnamed condition
    # takes no argument of a caller.
    settled = functions_with_other_restrictions(old.table, new.table, accepts) | {
        change.symbol
        for change in typed
        if change.kind is ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED
    }
    listed += [
        change
        for change in function_head_changes(old.table, new.table, recorded)
        if change.kind is not ChangeKind.TEMPLATE_PARAMETER_LIST_CHANGED
        or change.symbol not in settled
    ]
    yield from listed
    stated = {
        change.symbol
        for change in listed
        if change.kind is ChangeKind.TEMPLATE_PARAMETER_LIST_CHANGED
    }
    for change in typed:
        if change.symbol not in stated or change.kind is ChangeKind.CTOR_EXPLICIT_ADDED:
            yield change
