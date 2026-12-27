# SPDX-License-Identifier: Apache-2.0
"""The type a template-id names once its omitted arguments are written out.

CastXML drops an argument that equals the default, so ``Bx<int>`` is the text
for ``Bx<int, a1>`` while ``a1`` is the default and for ``Bx<int, a2>`` once
``a2`` is. A function returning it, whose mangled name never states the return
type, then looks unchanged although an old caller reads another class; and a
declaration that writes ``Bx<int, a1>`` to keep its type looks changed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Set

from ..model.signature_token_scan import _split_top_level_commas
from ..model.snapshot import AbiSnapshot
from ..model.template_default_table import split_template_default_key

__all__ = ["completed_slot_types"]

Defaults = tuple[str | None, ...]

_NAME = re.compile(r"(?<![\w:])[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*(?![\w:])")
_PARAMETER = re.compile(r"\btype-param-(\d+)\b(?!-)")
#: A default whose text can change while the type it names does not.
_COMPUTED = re.compile(
    r"\b(?:typename|decltype|sizeof)\b|expr:|::type\b|_[tv]\b|\(|type-param-\d+-"
)


def _class_defaults(snapshot: AbiSnapshot) -> dict[str, Defaults]:
    return {
        name: defaults
        for key, defaults in (snapshot.cxx_template_defaults or {}).items()
        for family, name in (split_template_default_key(key),)
        if family == "class" and defaults is not None
    }


def _qualified(text: str, scope: str, declared: Set[str]) -> str:
    """*text* with each name spelled from the global scope, as a slot is."""

    def lookup(match: re.Match[str]) -> str:
        outer, name = scope, match.group()
        while outer:
            if f"{outer}::{name}" in declared:
                return f"{outer}::{name}"
            outer = outer.rpartition("::")[0]
        return name

    return _NAME.sub(lookup, text)


def _changed_defaults(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[dict[str, Defaults], dict[str, Defaults]]:
    """Each side's defaults of the class templates whose defaults differ and
    state on both sides which type or value they are."""
    before, after = _class_defaults(old), _class_defaults(new)
    changed = [
        name
        for name in before.keys() & after.keys()
        if before[name] != after[name]
        and not any(_COMPUTED.search(d) for d in (*before[name], *after[name]) if d)
    ]
    if not changed:
        return {}, {}

    def spelled(side: AbiSnapshot, table: dict[str, Defaults]) -> dict[str, Defaults]:
        declared = {t.qualified_name or t.name for t in side.declarations.types}
        declared |= table.keys()
        return {
            name: tuple(
                d and _qualified(d, name.rpartition("::")[0], declared)
                for d in table[name]
            )
            for name in changed
        }

    return spelled(old, before), spelled(new, after)


def _closing(text: str, start: int) -> int | None:
    """The position of the ``>`` that closes the ``<`` at *start*."""
    depth = nested = 0
    for position in range(start, len(text)):
        char = text[position]
        nested += (char in "([{") - (char in ")]}")
        if nested == 0 and char in "<>":
            depth += 1 if char == "<" else -1
            if depth == 0:
                return position
    return None


def _substituted(default: str, arguments: tuple[str, ...]) -> str:
    """*default* with each parameter replaced by the argument before it."""

    def argument(match: re.Match[str]) -> str:
        index = int(match.group(1))
        return arguments[index] if index < len(arguments) else match.group()

    return _PARAMETER.sub(argument, default)


def _completed(text: str, defaults: Mapping[str, Defaults]) -> str:
    """*text* with every omitted argument of a template in *defaults* written."""
    opening = re.compile(
        r"(?<![\w:])(" + "|".join(map(re.escape, sorted(defaults))) + r")<"
    )
    out, position = [], 0
    while (match := opening.search(text, position)) is not None:
        end = _closing(text, match.end() - 1)
        if end is None:
            break
        inner = _completed(text[match.end() : end], defaults)
        arguments = _split_top_level_commas(inner) if inner.strip() else []
        arguments = [argument.strip() for argument in arguments]
        for default in defaults[match.group(1)][len(arguments) :]:
            if default is None:
                break  # a pack, or an argument the text should have named
            arguments.append(_substituted(default, tuple(arguments)))
        out += [text[position : match.end()], ", ".join(arguments), ">"]
        position = end + 1
    return "".join(out) + text[position:]


def completed_slot_types(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[Mapping[str, str], Mapping[str, str]]:
    """Both sides' ``resolved_slot_types`` with the arguments a changed default
    supplies written out."""
    sides = old.resolved_slot_types or {}, new.resolved_slot_types or {}
    if not all(sides):
        return sides
    tables = _changed_defaults(old, new)
    if not tables[0]:
        return sides
    before, after = (
        {
            key: _completed(text, table) if "<" in text else text
            for key, text in side.items()
        }
        for side, table in zip(sides, tables, strict=True)
    )
    return before, after
