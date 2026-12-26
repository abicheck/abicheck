# SPDX-License-Identifier: Apache-2.0
"""Read the names in a template pattern's signature through to their types.

``model/source_name_table`` records a pattern's member as its header spells it.
``int size() const`` and ``size_type size() const`` under
``typedef int size_type;`` are one declaration ([dcl.typedef]), so the rows are
also compared with the alias names replaced, and with a class or enumeration
named by its full name (``R`` in ``namespace ns`` is ``ns::R``). A name that
several declarations share is left as written. A ``const`` on a parameter itself
is not part of the function's type ([dcl.fct]/5), and one on a result of
arithmetic type has no effect ([expr.type]/2), so both are dropped.

Inside a longer type, only an alias of a plain type name is replaced, because a qualifier in front of
an alias applies to the whole type and not to the first word of its text. An
alias of a template parameter is not replaced either: a row does not say whether
its own function is a template, so a position in the alias and the same position
in the row can be two parameters.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from ..model.source_name_table import TEMPLATE_ALIAS, TEMPLATE_CLASS, family_rows
from ..model.specialization_spelling import split_top_level
from ..model.template_default_table import TemplateDefaults, template_default_key
from .typedef_type_identity import ARITHMETIC

#: One name with its scopes and without a tag; ``<`` follows a template's name.
_NAME = re.compile(
    r"(?<![\w:$-])(?<!struct )(?<!enum )(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*"
    r"(?![\w-]|::)(<?)"
)
_TRAILING_CV = re.compile(r"(?:(?<=[\w>])\s+|(?<=\*)\s*)(?:const|volatile)$")
_LEADING_CV = re.compile(r"^(?:const|volatile)\s+")
_PLAIN = re.compile(r"(?:::)?[A-Za-z_][\w:]*(?: [a-z]+)*")
_WORD = f"(?:{'|'.join(sorted(ARITHMETIC))})"
#: An arithmetic type of several words, whose order is free ([dcl.type.simple]).
_WORDS = re.compile(rf"(?<![\w:]){_WORD}(?: {_WORD})+(?![\w:])")
_TAGGED = re.compile(r"(?<![\w:$-])(?:struct|class|union|enum)\s+([A-Za-z_:][\w:]*)")
_POSITION = re.compile(r"type-param-(\d+)(?![-\d])")
_MAX_CHAIN = 8


def unqualified(text: str) -> str:
    """*text* without the qualifiers of the type itself."""
    while (short := _TRAILING_CV.sub("", text)) != text:
        text = short
    if not any(mark in text for mark in "*&(["):
        while (short := _LEADING_CV.sub("", text)) != text:
            text = short
    return text


def _one_order(words: re.Match[str]) -> str:
    return " ".join(sorted(w for w in words[0].split() if w != "int"))


def _ends(key: str, name: str) -> bool:
    """Whether *name*, as written, can name the declaration *key*."""
    return key == name.removeprefix("::") or key.endswith(f"::{name}")


def _closing(text: str, start: int) -> int | None:
    """Where the template argument list that begins at *start* ends."""
    depth = 1
    for at in range(start, len(text)):
        depth += (text[at] == "<") - (text[at] == ">")
        if depth == 0:
            return at
    return None


class PatternAliases:
    """The aliases of one snapshot that a pattern's signature can name."""

    def __init__(
        self,
        typedefs: Mapping[str, str],
        table: Mapping[str, str],
        entities: Iterable[str] = (),
        defaults: Mapping[str, TemplateDefaults] | None = None,
    ) -> None:
        self._defaults = defaults or {}
        self._targets = {**typedefs, **family_rows(table, TEMPLATE_ALIAS)}
        self._namesakes: dict[str, set[str]] = {}
        for key, target in self._targets.items():
            self._namesakes.setdefault(key.rpartition("::")[2], set()).add(target)
        #: The classes, class templates and enumerations with each last name.
        self._entities: dict[str, set[str]] = {}
        for entity in (*entities, *family_rows(table, TEMPLATE_CLASS)):
            key = entity.partition("<")[0]
            self._entities.setdefault(key.rpartition("::")[2], set()).add(key)

    def read(self, text: str, owner: str) -> str:
        """*text* with the names that *owner* can see replaced by their types."""
        text = _TAGGED.sub(self._untagged, text)
        for _ in range(_MAX_CHAIN):
            expanded = _NAME.sub(lambda m: self._named(m, owner), text)
            if expanded == text:
                break
            text = expanded
        return self._shortest(_WORDS.sub(_one_order, text))

    def _shortest(self, text: str) -> str:
        """*text* without template arguments equal to their default."""
        for opening in reversed([m for m in _NAME.finditer(text) if m[1]]):
            row = self._defaults.get(template_default_key("class", opening[0][:-1]))
            end = _closing(text, opening.end())
            if not row or end is None:
                continue
            arguments = split_top_level(text[opening.end() : end], ",")
            arguments = [argument.strip() for argument in arguments]
            while arguments and len(arguments) <= len(row):
                default = row[len(arguments) - 1]
                if default is None or arguments[-1] != self._default(
                    default, arguments, opening[0].rpartition("::")[0]
                ):
                    break
                arguments.pop()
            text = f"{text[: opening.end()]}{', '.join(arguments)}{text[end:]}"
        return text

    def _default(self, text: str, arguments: list[str], owner: str) -> str:
        filled = _POSITION.sub(
            lambda m: arguments[int(m[1])] if int(m[1]) < len(arguments) else m[0],
            text,
        )
        return self.read(filled, owner)

    def _untagged(self, match: re.Match[str]) -> str:
        """``struct R`` as ``R`` where that name means nothing else."""
        leaf = match[1].rpartition("::")[2]
        only = leaf in self._entities and leaf not in self._namesakes
        return match[1] if only else match[0]

    def parameter(self, text: str, owner: str) -> str:
        """:meth:`read` for a parameter, whose own ``const`` does not count."""
        bare = text.removesuffix("=")
        return unqualified(self.read(bare, owner)) + text[len(bare) :]

    def result(self, text: str, owner: str) -> str:
        """:meth:`read` for a result; ``const`` counts for a class."""
        read = self.read(text, owner)
        bare = unqualified(read)
        return bare if set(bare.split()) <= ARITHMETIC else read

    def _named(self, match: re.Match[str], owner: str) -> str:
        template = match[1]
        name = match[0].removesuffix("<") if template else match[0]
        if not template and "::" not in name:
            read = self._target(name, owner, whole=match[0] == match.string)
            if read != name:
                return read
        leaf = name.rpartition("::")[2]
        aliases = self._namesakes.get(leaf, set())
        declared = self._entities.get(leaf, set())
        if not template and "::" in name and len(aliases) == 1 and not declared:
            if any(_ends(key, name) for key in self._targets):
                return self._target(leaf, "")
        if len(declared) != 1 or aliases:
            return match[0]
        (entity,) = declared
        return entity + template if _ends(entity, name) else match[0]

    def _target(self, name: str, owner: str, *, whole: bool = False) -> str:
        if name in ARITHMETIC or name not in self._namesakes:
            return name
        target = self._targets.get(f"{owner}::{name}")
        if target is None and len(self._namesakes[name]) == 1:
            # An enclosing scope or a base declares it: which one does not
            # matter while all of them agree.
            (target,) = self._namesakes[name]
        while target is None:
            full = f"{owner}::{name}" if owner else name
            if full in self._entities.get(name, ()):
                return name
            target = self._targets.get(full)
            if target is None and not owner:
                return name
            owner = owner.rpartition("::")[0]
        words = target.split()
        if whole and "type-param-" not in target and len(words) > 1:
            return target
        plain = _PLAIN.fullmatch(target) and (len(words) == 1 or words[0] in ARITHMETIC)
        return target if plain and "type-param-" not in target else name
