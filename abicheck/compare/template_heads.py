# SPDX-License-Identifier: Apache-2.0
"""Compare the template parameter lists of templates, functions included.

A function's type does not name every template parameter. ``f<-1>()`` stops
compiling when ``template <int N> int f()`` takes an ``unsigned``, and every
call does when the template gains a parameter nothing deduces, with the same
``int ()`` on both sides.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import NamedTuple

from ..model import source_name_table as keys
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from .scope_names import finding
from .template_parameters import parameter_list_change

__all__ = [
    "Head",
    "function_head_changes",
    "function_heads",
]


class Head(NamedTuple):
    parameters: tuple[str, ...]
    flags: frozenset[str]


def function_heads(value: str | None) -> dict[str, list[Head]]:
    """A ``TEMPLATE_HEAD`` row: per parameter list, the templates that have it."""
    return {
        signature: [Head(tuple(p), frozenset(f)) for p, f in heads]
        for signature, heads in json.loads(value or "{}").items()
    }


def _spelled(name: str, signature: str, head: Head) -> str:
    return f"template <{', '.join(head.parameters)}> {name}{signature}"


def _parameters_differ(
    display: str, signature: str, old: Head, new: Head
) -> Change | None:
    before, now = list(old.parameters), list(new.parameters)
    difference = parameter_list_change(before, now)
    # The function's type is the same, so nothing deduces one it gained.
    mandatory = keys.mandatory_parameters(now[len(before) :])
    if not mandatory and not any(difference):
        return None
    spelled = [_spelled(display, signature, head) for head in (old, new)]
    change = finding(
        ChangeKind.TEMPLATE_PARAMETER_LIST_CHANGED,
        display,
        f"Template parameters of {display} changed: {spelled[0]} -> {spelled[1]}",
        *spelled,
    )
    if not mandatory and not difference.breaks:
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = "template_parameter_list_changed.constant_type"
        change.modulation_reason = (
            "Only the type of a constant parameter changed, and the new one holds "
            "every value of the old."
        )
    return change


def _lost_static(display: str, signature: str, old: Head, new: Head) -> Change:
    was, now = (
        ("static " if "static" in head.flags else "") + display + signature
        for head in (old, new)
    )
    return finding(
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        display,
        f"Template member function changed between static and not: {was} -> {now}",
        was,
        now,
    )


def _same_type_added(
    display: str, signature: str, old: list[Head], added: list[Head]
) -> Change:
    text = "; ".join(_spelled(display, signature, head) for head in added)
    change = finding(
        ChangeKind.OVERLOAD_ADDED,
        display,
        f"Template overload added to {display}: {text}",
        "; ".join(_spelled(display, signature, head) for head in old),
        text,
    )
    if any(
        not head.flags & {"constrained"}
        and any(not other.flags & {"constrained"} for other in old)
        for head in added
    ):
        change.effective_verdict = Verdict.API_BREAK
        change.modulation_rule = "overload_added.same_function_type"
        change.modulation_reason = (
            "Both templates have one function type and no constraint, so nothing "
            "ranks them: a call that both accept is ambiguous."
        )
    return change


def _lost_noexcept(display: str, signature: str) -> Change:
    return finding(
        ChangeKind.FUNC_NOEXCEPT_REMOVED,
        display,
        f"noexcept specifier removed: template function {display}{signature}",
        "noexcept",
        None,
    )


def function_head_changes(
    old: Mapping[str, str], new: Mapping[str, str], recorded: frozenset[str]
) -> Iterator[Change]:
    """The findings for overloads whose function type both sides declare.

    A function in *recorded* has a record that states whether it is static.
    Constraints are compared by ``concept_constraints``.
    """
    before, after = (keys.family_rows(t, keys.TEMPLATE_HEAD) for t in (old, new))
    for name in sorted(before.keys() & after.keys()):
        if before[name] == after[name]:
            continue
        owner, _, leaf = name.rpartition("::")
        constructor = leaf == keys.CONSTRUCTOR
        display = f"{owner}::{owner.rpartition('::')[2]}" if constructor else name
        was, now = function_heads(before[name]), function_heads(after[name])
        for signature in sorted(was.keys() & now.keys()):
            gone = [head for head in was[signature] if head not in now[signature]]
            come = [head for head in now[signature] if head not in was[signature]]
            if not gone and come:
                yield _same_type_added(display, signature, was[signature], come)
            if name not in recorded and all(
                "noexcept" in head.flags for head in was[signature]
            ):
                if not any(
                    {"noexcept", "noexcept?"} & head.flags for head in now[signature]
                ):
                    yield _lost_noexcept(display, signature)
            for head in gone:
                # Of several candidates, the one that keeps the most counts.
                changes = [
                    _parameters_differ(display, signature, head, other)
                    for other in now[signature]
                ]
                differing = [change for change in changes if change is not None]
                if len(differing) == len(changes):
                    yield next(
                        (c for c in differing if c.effective_verdict), differing[0]
                    )
                elif name not in recorded and all(
                    ("static" in head.flags) != ("static" in other.flags)
                    for other in now[signature]
                ):
                    yield _lost_static(display, signature, head, now[signature][0])
