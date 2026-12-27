# SPDX-License-Identifier: Apache-2.0
"""The alignment a type gives to its objects, read from a clang JSON AST.

The JSON AST spells a type but computes no alignment, while castxml computes
one for every variable. Without it, a variable that gains an ``aligned``
attribute has a known alignment on one side only, and the change is declined.

A builtin has the alignment the compiler was probed for. An array has the
alignment of its element, and an object pointer or function pointer that of
``void *``. A typedef has the alignment it states, or that of its target. A
record has the largest alignment among its fields. Everything else (a packed
record, a bit-field, a base class, a virtual function, a template, an enum
without a fixed type) reads as unknown.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from ...builtin_abi import BuiltinAbi, natural_alignment_bits, pointer_alignment_bits
from .ast_inner import ast_inner
from .context import _Decl, qualtype

__all__ = ["TypeAlignments", "attribute_alignments"]

#: Attributes that place fields by another rule than their own alignment.
_PLACEMENT_ATTRS = frozenset(
    {
        "PackedAttr",
        "MaxFieldAlignmentAttr",
        "MSStructAttr",
        "AlignMac68kAttr",
        "AlignNaturalAttr",
    }
)
_TAG_PREFIX = re.compile(r"^(?:struct|union|class)\s+")
_QUALIFIER = re.compile(
    r"^(?:(?:const|volatile)\s+)+|\s*\b(?:const|volatile|restrict|__restrict)$"
)
_NAME = re.compile(r"^(?:\w+::)*(\w+)$")


def _value_bits(attr: dict[str, Any]) -> int | None:
    stack: list[Any] = list(ast_inner(attr))
    while stack:
        sub = stack.pop()
        if not isinstance(sub, dict):
            continue
        value = sub.get("value")
        if isinstance(value, int):
            return value * 8
        if isinstance(value, str) and value.isdigit():
            return int(value) * 8
        stack.extend(ast_inner(sub))
    return None


def attribute_alignments(node: dict[str, Any]) -> list[int | None]:
    """The alignment (bits) each ``AlignedAttr`` on *node* states.

    A bare ``aligned`` means the largest alignment of the target, which the
    AST does not spell: it reads as ``None``.
    """
    return [
        _value_bits(child)
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == "AlignedAttr"
    ]


def _unqualified(spelling: str) -> str:
    text = spelling.strip()
    while (shorter := _QUALIFIER.sub("", text).strip()) != text:
        text = shorter
    return text


def _is_pointer(text: str) -> bool:
    """An object or function pointer; a pointer to member has its own layout."""
    if "::*" in text or "&" in text:
        return False
    return "(*" in text or ("(" not in text and text.endswith("*"))


def _tag_id(typedef: dict[str, Any]) -> str | None:
    """The record a typedef names directly (it may have no name of its own)."""
    node: Any = typedef
    while children := [c for c in ast_inner(node) if isinstance(c, dict)]:
        node = next((c for c in children if str(c.get("kind")).endswith("Type")), None)
        if node is None:
            return None
        if node.get("kind") == "RecordType":
            identity = (node.get("decl") or {}).get("id")
            return identity if isinstance(identity, str) else None
        if node.get("kind") != "ElaboratedType":
            return None
    return None


class TypeAlignments:
    """Answers for the types of one translation unit, by their spelling."""

    def __init__(
        self,
        abi: BuiltinAbi | None,
        typedefs: Iterable[_Decl] = (),
        records: Iterable[_Decl] = (),
    ) -> None:
        self._abi = abi
        self._by_id: dict[str, dict[str, Any]] = {}
        self._typedefs: dict[str, list[dict[str, Any]]] = {}
        self._records: dict[str, list[dict[str, Any]]] = {}
        for entries, names in (
            (typedefs, self._typedefs),
            (records, self._records),
        ):
            for entry in entries:
                node = entry.node
                if names is self._records and not node.get("completeDefinition"):
                    continue
                if isinstance(node.get("id"), str):
                    self._by_id[node["id"]] = node
                names.setdefault(str(node.get("name") or ""), []).append(node)
        self._known: dict[str, int | None] = {}

    @property
    def nodes(self) -> Mapping[str, dict[str, Any]]:
        """Typedef and record declarations by their node id."""
        return self._by_id

    def of(self, spelling: str) -> int | None:
        """The alignment (bits) of an object spelled *spelling*, if known."""
        if spelling not in self._known:
            self._known[spelling] = None  # a cycle reads as unknown
            self._known[spelling] = self._compute(spelling)
        return self._known[spelling]

    def _compute(self, spelling: str) -> int | None:
        text = _unqualified(spelling)
        if "<" in text or "__attribute__" in text:
            return None
        if _is_pointer(text):
            return pointer_alignment_bits(self._abi)
        if text.endswith("]") and "(" not in text:
            return self.of(text[: text.index("[")])
        # The probe is C, where the type is spelled ``_Bool``. A C header can
        # give ``bool`` a type of its own.
        own_bool = text == "bool" and "bool" not in self._typedefs
        spelled = "_Bool" if own_bool else text
        builtin = natural_alignment_bits(spelled, self._abi)
        if builtin is not None:
            return builtin
        tagged = bool(_TAG_PREFIX.match(text))
        name = _NAME.match(_TAG_PREFIX.sub("", text))
        if name is None:
            return None
        # Scopes are not resolved: equal names must all give one answer.
        answers = {self._record(node) for node in self._records.get(name[1], ())}
        if not tagged:
            answers |= {self._typedef(node) for node in self._typedefs.get(name[1], ())}
        return answers.pop() if len(answers) == 1 else None

    def _typedef(self, node: dict[str, Any]) -> int | None:
        stated = attribute_alignments(node)
        if None in stated:
            return None
        if bits := max((value for value in stated if value is not None), default=0):
            return bits
        identity = _tag_id(node)
        if identity is not None:
            record = self._by_id.get(identity)
            return self._record(record) if record is not None else None
        return self.of(qualtype(node))

    def _record(self, node: dict[str, Any]) -> int | None:
        if node.get("bases"):
            return None
        bits: list[int | None] = [8, *attribute_alignments(node)]
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            if child.get("kind") in _PLACEMENT_ATTRS or child.get("virtual"):
                return None
            if child.get("kind") == "FieldDecl":
                if child.get("isBitfield") or any(
                    isinstance(attr, dict) and attr.get("kind") in _PLACEMENT_ATTRS
                    for attr in ast_inner(child)
                ):
                    return None
                bits += [self.of(qualtype(child)), *attribute_alignments(child)]
        known = [value for value in bits if value is not None]
        return max(known) if len(known) == len(bits) else None
