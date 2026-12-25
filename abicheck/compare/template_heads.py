# SPDX-License-Identifier: Apache-2.0
"""Which template argument lists a changed template no longer accepts.

A template parameter list is a contract of its own: ``as<char>()`` stops
compiling when ``as`` gains a second parameter nothing can deduce, and
``sz<300>()`` when an ``unsigned`` parameter becomes ``signed char``, although
no function type, field or export changed. The rule is one relation, *the new
head accepts every argument list of the old one*, applied to all four template
families; a parameter added with a default or as a pack satisfies it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.qualified_name_split import skip_template_arguments
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import CONSTRUCTOR, family_rows

if TYPE_CHECKING:
    from ..model.change import Change

__all__ = ["Loss", "head_loss", "template_head_changes"]

Param = Mapping[str, Any]
Head = list[Param]
#: ``(return type, parameters, qualifiers)`` of a function template.
Signature = tuple[str, tuple[str, ...], str]

#: Why an old argument list is refused.
MANDATORY, CONDITION, LIST = "mandatory", "condition", "list"
Loss = tuple[str, str]

#: ``is_same_v<...>``, the variable spelling of ``is_same<...>::value``.
_VALUE_ALIAS = re.compile(r"\b(\w+)_v<")

#: ``(signed, bits)`` of the integer types whose width every supported data
#: model agrees on relative to each other; ``long`` is compared by its minimum.
_INTEGERS = {
    "bool": (False, 1, 1),
    "signed char": (True, 8, 8),
    "unsigned char": (False, 8, 8),
    "short": (True, 16, 16),
    "unsigned short": (False, 16, 16),
    "int": (True, 32, 32),
    "unsigned int": (False, 32, 32),
    "long": (True, 32, 64),
    "unsigned long": (False, 32, 64),
    "long long": (True, 64, 64),
    "unsigned long long": (False, 64, 64),
}


def _holds(wide: str, narrow: str) -> bool:
    """Whether every value of integer type *narrow* is a value of *wide*."""
    if wide not in _INTEGERS or narrow not in _INTEGERS:
        return False
    w_signed, w_low, _ = _INTEGERS[wide]
    n_signed, _, n_high = _INTEGERS[narrow]
    if w_signed == n_signed:
        return w_low >= n_high
    return w_signed and w_low > n_high


def _normalized_condition(condition: str) -> str:
    """The test inside an ``enable_if``, whichever way it is spelled."""
    text = re.sub(r"\s+", " ", condition.replace("std::", "")).strip()
    text = text.removeprefix("typename ").replace("enable_if_t<", "enable_if<")
    text = text.removesuffix("::type")
    position = 0
    while match := _VALUE_ALIAS.search(text, position):
        end = skip_template_arguments(text, match.end() - 1)
        if end < match.end():
            break
        text = f"{text[: match.end(1)]}<{text[match.end() : end]}::value{text[end:]}"
        position = match.end(1) + 1
    text = re.sub(r"\s+", "", text)
    return re.sub(r",(?:int|void|bool)>$", ">", text)


def _restriction(param: Param) -> str | None:
    """The condition of an unnamed defaulted parameter, which no caller writes."""
    if param.get("condition") and param.get("default") and not param.get("named"):
        return _normalized_condition(str(param["condition"]))
    return None


def _split(head: Head) -> tuple[Head, set[str]]:
    """*head* without its trailing restrictions, and what they test."""
    end, conditions = len(head), set()
    while end and (tested := _restriction(head[end - 1])) is not None:
        conditions.add(tested)
        end -= 1
    return head[:end], conditions


def _text(param: Param) -> str:
    kind = {"type": "type", "value": str(param.get("type")), "template": "template"}
    return kind[str(param["kind"])] + ("..." if param.get("pack") else "")


def head_text(head: Head) -> str:
    return f"<{', '.join(_text(p) + (' =' if p.get('default') else '') for p in head)}>"


def _takes(old: Param, new: Param, *, deduced: bool) -> bool:
    """Whether *new* accepts whatever could be written for *old*."""
    if old["kind"] != new["kind"]:
        return False
    if old["kind"] == "type":
        return True
    before, after = str(old.get("type")), str(new.get("type"))
    if before == after:
        return True
    if old["kind"] == "template":
        nested = json.loads(after)
        return (
            len(nested) == 1
            and bool(nested[0].get("pack"))
            and all(
                p["kind"] == nested[0]["kind"] == "type" for p in json.loads(before)
            )
        )
    if old.get("condition") and new.get("condition"):
        return _normalized_condition(str(old["condition"])) == _normalized_condition(
            str(new["condition"])
        )
    if after in {"auto", "decltype(auto)"}:
        return True
    # A deduced value must have exactly the parameter's type ([temp.deduct.type]).
    return not deduced and _holds(after, before)


def head_loss(
    old: Head, new: Head, *, deduced: Callable[[int], bool] = lambda _: False
) -> Loss | None:
    """Why *new* refuses an argument list *old* accepts, or ``None``.

    *deduced* tells whether the parameter at a position takes part in the
    deduction of a function template's arguments.
    """
    before, tested = _split(old)
    after, tests = _split(new)
    for index, param in enumerate(before):
        if index >= len(after):
            return LIST, f"parameter {index + 1} was removed"
        current = after[index]
        if current.get("pack") and not param.get("pack"):
            rest = [{**p, "pack": True} for p in before[index:]]
            if all(_takes(p, current, deduced=deduced(index)) for p in rest):
                break
        if param.get("pack") and not current.get("pack"):
            return LIST, f"parameter {index + 1} is no longer a pack"
        if not _takes(param, current, deduced=deduced(index)):
            return LIST, f"parameter {index + 1} changed"
    for index in range(len(before), len(after)):
        param = after[index]
        if param.get("pack"):
            continue
        if not param.get("default"):
            return MANDATORY, f"parameter {index + 1} has no default"
        if param.get("condition"):
            return CONDITION, str(param["condition"])
    if added := tests - tested:
        # A type parameter's changed default is ``template_param_default_changed``.
        if len(old) == len(new) and all(
            o == n or (o["kind"] == n["kind"] == "type")
            for o, n in zip(old, new, strict=True)
        ):
            return None
        return CONDITION, ", ".join(sorted(added))
    return None


def _change(
    kind: ChangeKind,
    name: str,
    description: str,
    old: str,
    new: str,
    *,
    entity: str = "function",
) -> Change:
    display = name
    if name.endswith(f"::{CONSTRUCTOR}"):
        owner = name.removesuffix(f"::{CONSTRUCTOR}")
        display = f"{owner}::{owner.rsplit('::', 1)[-1]}"
    return make_change(
        kind,
        symbol=display,
        name=display,
        description=description.replace(name, display),
        old=old,
        new=new,
        old_value=old,
        new_value=new,
        entity_discriminator=entity,
        **public_reachability(True),
    )


def _finding(name: str, family: str, loss: Loss, old: Head, new: Head) -> Change:
    reason, detail = loss
    before, after = head_text(old), head_text(new)
    entity = "function" if family == "function" else "type"
    if reason == MANDATORY:
        return _change(
            ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED,
            name,
            f"{family.capitalize()} template {name} gained a template parameter "
            f"a caller must supply ({before} -> {after}): {detail}",
            before,
            after,
            entity=entity,
        )
    if reason == CONDITION:
        text = f"now requires {detail}, so arguments it accepted before may be refused"
    else:
        text = f"no longer accepts every argument list it did: {detail}"
    return _change(
        ChangeKind.TEMPLATE_PARAM_LIST_CHANGED,
        name,
        f"{family.capitalize()} template {name} {text} ({before} -> {after})",
        before,
        after,
        entity=entity,
    )


def _overloads(value: str) -> list[tuple[Signature, Head, bool | None]]:
    return [
        ((str(row[0]), tuple(map(str, row[1])), str(row[2])), head, explicit)
        for row, head, explicit in json.loads(value)
    ]


def _deduced_by(signature: Signature) -> Callable[[int], bool]:
    text = " ".join(signature[1])
    return lambda index: re.search(rf"\btype-param-{index}\b(?!-)", text) is not None


def _function(
    name: str,
    before: str,
    after: str,
    accepts: Callable[[Signature, Signature], bool],
) -> Iterator[Change]:
    old, new = _overloads(before), _overloads(after)
    for signature, head, explicit in old:
        serving = [n for n in new if accepts(signature, n[0])]
        if not serving:
            continue  # reported as a changed or removed signature
        deduced = _deduced_by(signature)
        losses = [
            loss
            for n in serving
            if (loss := head_loss(head, n[1], deduced=deduced)) is not None
        ]
        if len(losses) == len(serving):
            loss = losses[0]
            change = _finding(name, "function", loss, head, serving[0][1])
            split = sum(accepts(signature, o[0]) for o in old) < len(serving)
            if split and all(reason == CONDITION for reason, _ in losses):
                change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
                change.modulation_rule = "template_param_list_changed.split_overload"
                change.modulation_reason = (
                    "More overloads share this signature than before, so their "
                    "conditions together may still cover every old call."
                )
            yield change
        elif explicit is False and all(n[2] is True for n in serving):
            yield _change(
                ChangeKind.CTOR_EXPLICIT_ADDED,
                name,
                f"Constructor template {name} became explicit: copy-initialization "
                "from its argument no longer compiles",
                "implicit",
                "explicit",
            )


def _head(name: str, family: str, before: str, after: str) -> Iterator[Change]:
    old, new = json.loads(before), json.loads(after)
    loss = head_loss(old, new)
    # A class template's own count is compared by ``class_template_min_args``.
    if loss is not None and not (family == "class" and loss[0] == MANDATORY):
        yield _finding(name, family, loss, old, new)


def template_head_changes(
    before: Mapping[str, str],
    after: Mapping[str, str],
    accepts: Callable[[Signature, Signature], bool],
) -> Iterator[Change]:
    """Findings about templates both tables hold a head for. *accepts* judges
    whether one function signature serves the calls of another."""
    old_rows, new_rows = (family_rows(t, keys.TEMPLATE_HEAD) for t in (before, after))
    for key in sorted(old_rows.keys() & new_rows.keys()):
        if old_rows[key] == new_rows[key]:
            continue
        family, _, name = key.partition(" ")
        if family == "function":
            yield from _function(name, old_rows[key], new_rows[key], accepts)
            continue
        yield from _head(name, family, old_rows[key], new_rows[key])
