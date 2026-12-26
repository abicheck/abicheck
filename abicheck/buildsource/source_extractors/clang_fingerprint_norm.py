# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Normalizations a clang body fingerprint applies before hashing.

They keep a fingerprint from moving when the entity itself did not: closure
locations become ordinals, a template is hashed without the instantiations
clang nests inside it, and a record is hashed as it was written, without what
clang adds to it when a translation unit uses it.
"""

from __future__ import annotations

import re
from typing import Any

#: A closure or unnamed type as :func:`checkout_stable_spelling` leaves it:
#: ``(lambda:lib.h:4:37)``, ``(unnamed struct:lib.h:3:1)``, ``(anonymous union:...)``.
_CLOSURE_AT = re.compile(
    r"\((lambda|unnamed(?: [a-z]+)?|anonymous [a-z]+):([^\s():\"]+):(\d+):(\d+)\)"
)


def _closure_ordinals(text: str) -> str:
    """*text* with each closure/unnamed-type location replaced by its ordinal.

    A body fingerprint must not move when an unrelated declaration shifts the
    lines above it (an added record read as ``inline_body_changed``,
    2026-12-05). A closure's ABI identity is its order within the enclosing
    entity (Itanium ``Ul..E_<n>``), not its line, so the n-th distinct closure
    spelled in the body hashes as ``#n``: two lambdas in one body stay distinct,
    and reordering them is still a change.
    """
    seen: dict[tuple[str, str, str, str], int] = {}

    def ordinal(m: re.Match[str]) -> str:
        n = seen.setdefault((m[1], m[2], m[3], m[4]), len(seen))
        return f"({m[1]}:{m[2]}#{n})"

    return _CLOSURE_AT.sub(ordinal, text)


def position_literal(node: dict[str, Any]) -> str:
    """The placeholder of a literal ``__LINE__`` or ``__FILE__`` expands to.

    ``assert`` puts both into the body that uses it, so a declaration added
    above would read as a changed body. clang places the literal of a built-in
    macro in its scratch buffer; its value must also be the position of the
    expansion, because a pasted token comes from the same buffer.
    """
    if node.get("kind") not in ("IntegerLiteral", "StringLiteral"):
        return ""
    begin = (node.get("range") or {}).get("begin") or {}
    spelled, expanded = begin.get("spellingLoc") or {}, begin.get("expansionLoc") or {}
    if spelled.get("file") != "<scratch space>":
        return ""
    value = str(node.get("value", ""))
    if value == str(expanded.get("line")):
        return "__LINE__"
    return "__FILE__" if value == f'"{expanded.get("file")}"' else ""


def template_pattern(node: dict[str, Any]) -> dict[str, Any]:
    """*node* without the specializations clang lists inside a template.

    clang nests every instantiation (``template long f<long>(long);``) and
    specialization under the ``*TemplateDecl`` after its parameters and the
    templated pattern. They are separate entities the binary tier reports;
    hashing them into the template's body made an added explicit
    instantiation read as ``template_body_changed`` (2026-12-05). The first
    declaration that is not a template parameter is the pattern; later ones
    are dropped, and non-declaration children (a requires-clause) are kept.
    """
    inner = node.get("inner")
    if not isinstance(inner, list):
        return node
    kept: list[Any] = []
    seen_pattern = False
    for child in inner:
        kind = str(child.get("kind", "")) if isinstance(child, dict) else ""
        if kind.endswith("Decl") and not kind.endswith("ParmDecl"):
            if seen_pattern:
                continue
            seen_pattern = True
        kept.append(child)
    return {**node, "inner": kept}


_SPECIAL_MEMBER_KINDS = frozenset(
    {"CXXConstructorDecl", "CXXDestructorDecl", "CXXMethodDecl", "CXXConversionDecl"}
)
#: The children clang adds to a defaulted function once a translation unit uses it.
_SYNTHESIZED_BODY_KINDS = frozenset({"CompoundStmt", "CXXCtorInitializer"})
_COMPUTED_NOEXCEPT = re.compile(r" noexcept(?:\((?:true|false)\))?$")
_RECORD_KINDS = frozenset(
    {
        "CXXRecordDecl",
        "ClassTemplateSpecializationDecl",
        "ClassTemplatePartialSpecializationDecl",
    }
)


def authored_record(node: dict[str, Any]) -> dict[str, Any]:
    """*node* (a record or a template of one) reduced to what its author wrote.

    clang completes a class lazily, so its AST depends on what else the
    translation unit does: it declares an implicit special member on first
    lookup, synthesizes the body of a defaulted one (and computes its
    exception specification) on first use, and nests each instantiation of a
    member template under the template. The unit that defines or copies a class
    then carries more nodes than one that only includes its header, and equal
    definitions hashed differently -- a false ODR conflict (2026-12-23).

    Fields are never dropped, implicit or not: a closure's captures are
    implicit fields and are part of its layout.
    """
    if node.get("explicitlyDefaulted") or node.get("kind") == "CXXDestructorDecl":
        return _without_computed_parts(node)
    if str(node.get("kind", "")).endswith("TemplateDecl"):
        node = template_pattern(node)
    inner = node.get("inner")
    if not isinstance(inner, list):
        return node
    in_record = node.get("kind") in _RECORD_KINDS
    patterns = _variable_template_offsets(inner)
    kept = [
        authored_record(child) if _is_declaration(child) else child
        for child in inner
        if not (in_record and _is_implicit_member(child))
        and not _is_variable_instantiation(child, patterns)
    ]
    return {**node, "inner": kept}


def _is_declaration(node: Any) -> bool:
    return isinstance(node, dict) and str(node.get("kind", "")).endswith("Decl")


def _is_implicit_member(node: Any) -> bool:
    return (
        isinstance(node, dict)
        and bool(node.get("isImplicit"))
        and node.get("kind") in _SPECIAL_MEMBER_KINDS
    )


def _offset(node: dict[str, Any]) -> int | None:
    """The file offset of a declaration's name, through a macro expansion."""
    loc = node.get("loc")
    if isinstance(loc, dict):
        loc = loc.get("expansionLoc", loc)
    offset = loc.get("offset") if isinstance(loc, dict) else None
    return offset if isinstance(offset, int) else None


def _variable_template_offsets(inner: list[Any]) -> frozenset[int]:
    return frozenset(
        offset
        for child in inner
        if isinstance(child, dict)
        and child.get("kind")
        in ("VarTemplateDecl", "VarTemplatePartialSpecializationDecl")
        and (offset := _offset(child)) is not None
    )


def _is_variable_instantiation(node: Any, patterns: frozenset[int]) -> bool:
    """Whether *node* is ``k<int>`` instantiated from a sibling ``k<T>``.

    Unlike a function's or class's, a variable template's instantiation sits
    beside the template. It carries the location of the pattern it came from;
    a specialization somebody wrote has its own, and is kept.
    """
    return (
        isinstance(node, dict)
        and node.get("kind") == "VarTemplateSpecializationDecl"
        and _offset(node) in patterns
    )


def _without_computed_parts(node: dict[str, Any]) -> dict[str, Any]:
    """A defaulted function or a destructor without what clang computed for it.

    A defaulted one loses its synthesized body. Both lose a trailing exception
    specification: clang computes it on first use and the JSON does not say
    whether it was written. A written one is dropped with it, so it is not part
    of *this* fingerprint; the function's own entity still spells it.
    """
    out = dict(node)
    inner = node.get("inner")
    if node.get("explicitlyDefaulted") and isinstance(inner, list):
        out["inner"] = [
            child
            for child in inner
            if not (
                isinstance(child, dict) and child.get("kind") in _SYNTHESIZED_BODY_KINDS
            )
        ]
        if not out["inner"]:
            del out["inner"]
    type_obj = node.get("type")
    if isinstance(type_obj, dict) and isinstance(type_obj.get("qualType"), str):
        out["type"] = {
            **type_obj,
            "qualType": _COMPUTED_NOEXCEPT.sub("", type_obj["qualType"]),
        }
    return out
