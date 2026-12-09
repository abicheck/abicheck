# SPDX-License-Identifier: Apache-2.0
"""Recognize associative-container initializers in legacy constant evidence."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from ..diff_default_value_reliability import _is_expr_fingerprint
from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Variable
from ..model.mangled_name import _strip_abi_tag_suffixes
from .variable_names import qualified_variable_name

_ASSOCIATIVE_TYPE = re.compile(
    r"(?:const\s+)?"
    r"(?P<scope>std::(?:(?:__\w+)::)?)?"
    r"(?:unordered_)?(?:multi)?(?:map|set)\s*<.+>(?:\s+const)?"
)


def _is_associative_object(variable: Variable) -> bool:
    spelling = _ASSOCIATIVE_TYPE.fullmatch(variable.type)
    if spelling is None or not variable.is_const:
        return False
    if spelling["scope"]:
        return True
    # CastXML can omit the namespace in the spelling while capturing the
    # actual type declaration separately. A similarly named user type does
    # not identify a standard-library container.
    identities = variable.type_identities_fact
    return (
        identities is not None
        and identities.is_present
        and identities.value is not None
        and bool(identities.value)
        and all(
            (resolved := _ASSOCIATIVE_TYPE.fullmatch(identity)) is not None
            and resolved["scope"] is not None
            for identity in identities.value
        )
    )


def _variables_by_name(
    variables: Iterable[Variable], names: Counter[str]
) -> dict[str, Variable]:
    leaves = {name.rsplit("::", 1)[-1] for name in names}
    result: dict[str, Variable] = {}
    ambiguous: set[str] = set()
    for variable in variables:
        if variable.name not in leaves:
            continue
        name = _strip_abi_tag_suffixes(
            qualified_variable_name(
                variable.entity_id, variable.name, mangled=variable.mangled
            )
        )
        if name not in names:
            continue
        if name in result:
            ambiguous.add(name)
        result[name] = variable
    return {
        name: var
        for name, var in result.items()
        if name not in ambiguous and _is_associative_object(var)
    }


def _compound_initializer(value: str | None) -> bool:
    return value is not None and (_is_expr_fingerprint(value) or "{" in value)


def classify_associative_initializers(
    changes: list[Change], old: Iterable[Variable], new: Iterable[Variable]
) -> list[Change]:
    """Use the declaration when both sides observed the same container object.

    Older snapshots included these objects among constants. A different
    expression fingerprint (Clang) or braced initializer (CastXML) is
    evidence of an initializer edit. It provides no evidence that existing
    source or binaries fail, or even which elements changed.
    """
    names = Counter(c.symbol for c in changes if c.kind is ChangeKind.CONSTANT_CHANGED)
    if not names:
        return changes
    before, after = _variables_by_name(old, names), _variables_by_name(new, names)
    for index, change in enumerate(changes):
        if change.kind is not ChangeKind.CONSTANT_CHANGED or names[change.symbol] != 1:
            continue
        previous, current = before.get(change.symbol), after.get(change.symbol)
        if (
            previous is not None
            and current is not None
            and previous.mangled == current.mangled
            and _compound_initializer(change.old_value)
            and _compound_initializer(change.new_value)
        ):
            changes[index] = make_change(
                ChangeKind.VAR_VALUE_CHANGED,
                symbol=current.mangled,
                qualified_name=change.symbol,
                entity_id=current.entity_id,
                name=qualified_variable_name(
                    current.entity_id, current.name, mangled=current.mangled
                ),
                old=repr(change.old_value),
                new=repr(change.new_value),
                old_value=change.old_value,
                new_value=change.new_value,
            )
    return changes
