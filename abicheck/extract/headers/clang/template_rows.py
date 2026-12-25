# SPDX-License-Identifier: Apache-2.0
"""The template rows of ``source_names``: heads, class patterns, specializations.

A function template's rows are kept per overload, and several declarations of
one template are merged, because a default may be written on any of them.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ....model import source_name_table as keys
from .ast_inner import ast_inner
from .concept_constraints import _type_param_names
from .specialization_arguments import (
    _specialization_spelling,
    positional_specialization_name,
)
from .template_default_entries import positional_spelling
from .template_shape import (
    Levels,
    SpecializationReader,
    class_member_facts,
    explicit_constructor,
    merged_head,
    spelled_type,
    template_head,
)

__all__ = ["TemplateRows"]

Head = list[dict[str, Any]]


def _same_parameters(first: Head, second: Head) -> bool:
    return [(e["kind"], e.get("type")) for e in first] == [
        (e["kind"], e.get("type")) for e in second
    ]


class TemplateRows:
    """Collects the rows; *add* records one ``(key, value, file)``."""

    def __init__(self, add: Callable[[str, str, str], None]) -> None:
        self._add = add
        #: ``<family> <name>`` -> its head.
        self._heads: dict[str, tuple[Head, str]] = {}
        #: function name -> ``[signature row, head, explicit]`` per overload.
        self._functions: dict[str, tuple[list[list[Any]], str]] = {}
        self._reader = SpecializationReader()

    def head(
        self,
        family: str,
        qualified: str,
        children: list[Any],
        levels: Levels,
        file: str,
    ) -> None:
        """The head of a class, alias or variable template."""
        head = template_head(children, (_type_param_names(children), *levels))
        key = f"{family} {qualified}"
        if (known := self._heads.get(key)) is not None:
            head, file = merged_head(known[0], head), known[1]
        self._heads[key] = (head, file)

    def function(
        self,
        node: dict[str, Any],
        qualified: str,
        row: list[Any],
        head: Head,
        file: str,
    ) -> None:
        """The head of one function template overload with signature *row*."""
        heads, _ = self._functions.setdefault(qualified, ([], file))
        for known in heads:
            if known[0] == row and _same_parameters(known[1], head):
                known[1] = merged_head(known[1], head)
                return
        explicit = (
            explicit_constructor(node, file)
            if node.get("kind") == "CXXConstructorDecl"
            else None
        )
        heads.append([row, head, explicit])

    def specialization(
        self, node: dict[str, Any], scope: tuple[str, ...], file: str, levels: Levels
    ) -> None:
        """A written class specialization: a partial one has members of its own,
        an explicit one is a concrete class the header records carry."""
        spelling = _specialization_spelling(node, str(node.get("name") or ""), None)
        if spelling is None:
            return
        if node.get("kind") == "ClassTemplateSpecializationDecl":
            if self._reader.is_specialization(node, file):
                qualified = "::".join((*scope, spelling))
                self._add(keys.TEMPLATE_SPECIALIZATION + qualified, "", file)
            return
        inner = (_type_param_names(ast_inner(node)), *levels)
        spelling = positional_specialization_name(node, spelling)
        self.shape(node, "::".join((*scope, spelling)), file, inner)

    def shape(
        self, record: dict[str, Any], qualified: str, file: str, levels: Levels
    ) -> None:
        """The layout and member rows of one class pattern."""
        fields = [
            [
                str(child.get("name") or ""),
                positional_spelling(spelled_type(child), levels),
            ]
            for child in ast_inner(record)
            if isinstance(child, dict) and child.get("kind") == "FieldDecl"
        ]
        bases = [
            positional_spelling(spelled_type(base), levels)
            for base in record.get("bases") or ()
            if isinstance(base, dict)
        ]
        self._add(keys.TEMPLATE_CLASS + qualified, json.dumps([bases, fields]), file)
        facts = class_member_facts(record, levels, file)
        value = json.dumps(facts, sort_keys=True)
        self._add(keys.TEMPLATE_MEMBERS + qualified, value, file)

    def flush(self) -> None:
        for key, (head, file) in self._heads.items():
            self._add(keys.TEMPLATE_HEAD + key, json.dumps(head, sort_keys=True), file)
        for name, (heads, file) in self._functions.items():
            ordered = sorted(heads, key=lambda h: json.dumps(h, sort_keys=True))
            value = json.dumps(ordered, sort_keys=True)
            self._add(f"{keys.TEMPLATE_HEAD}function {name}", value, file)
