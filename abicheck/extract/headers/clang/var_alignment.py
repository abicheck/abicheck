# Copyright 2026 Nikolay Petrov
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

"""Variable alignment facts from a clang JSON AST ``VarDecl`` node."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from os.path import realpath
from typing import Any

from ....model.abi_fundamental import AbiFundamental
from ....model.fact import Fact
from ....model.int_spelling import canonical_int_runs
from ...builtin_abi import BuiltinAbi, builtin_type_fact
from .ast_inner import ast_inner
from .context import (
    _Decl,
    node_file,
    node_line,
    qualtype,
    qualtype_desugared,
)
from .type_alignment import TypeAlignments, attribute_alignments

__all__ = [
    "NaturalAlignment",
    "alias_alignment_bits",
    "clang_var_alignment_bits",
    "clang_var_type_abi_fact",
    "clang_variable_alignment_map",
]

#: Scopes whose members castxml names by a mangled name (not file scope).
_SCOPE_KINDS = frozenset({"NamespaceDecl", "CXXRecordDecl"})

#: Nodes whose bodies cannot declare a namespace-scope variable: the walk does
#: not descend into them (a ``static`` local is not part of the public surface).
_BODY_KINDS = frozenset(
    {
        "FunctionDecl",
        "CXXMethodDecl",
        "CXXConstructorDecl",
        "CXXDestructorDecl",
        "CXXConversionDecl",
    }
)


def _has_unresolved_aligned(node: dict[str, Any]) -> bool:
    """A bare ``aligned`` (no argument) means the target's maximum alignment,
    which the JSON AST does not spell: the alignment is unknown."""
    return None in attribute_alignments(node)


def alias_alignment_bits(node: dict[str, Any], inert: Collection[str]) -> int | None:
    """The alignment (bits) an alias's ``aligned`` attribute states. ``None``
    without one, when its value is not spelled, and beside any other attribute
    that is not *inert*."""
    values = attribute_alignments(node)
    known = [value for value in values if value is not None]
    kinds = {
        str(child.get("kind"))
        for child in ast_inner(node)
        if isinstance(child, dict) and str(child.get("kind", "")).endswith("Attr")
    }
    if not known or len(known) != len(values) or kinds - {"AlignedAttr", *inert}:
        return None
    return max(known)


def _stated_alignment(
    node: dict[str, Any], typedefs: Mapping[str, dict[str, Any]]
) -> list[int | None]:
    """Read the nearest explicit alignment on a variable or TLS typedef."""
    stated = attribute_alignments(node)
    if stated or not node.get("tls"):
        return stated
    seen: set[str] = set()
    while isinstance(alias := (node.get("type") or {}).get("typeAliasDeclId"), str):
        if alias in seen or alias not in typedefs:
            break
        seen.add(alias)
        node = typedefs[alias]
        if stated := attribute_alignments(node):
            return stated
    return []


def clang_var_alignment_bits(
    node: dict[str, Any],
    abi: BuiltinAbi | None = None,
    *,
    types: TypeAlignments | None = None,
) -> int | None:
    """Explicit alignment (bits) from an ``AlignedAttr``, else the one the
    variable's type gives it (``type_alignment``; castxml's computed ``align``
    for the same variable). A bare ``aligned`` and a type whose alignment the
    AST does not show stay ``None``."""
    types = types or TypeAlignments(abi)
    values = _stated_alignment(node, types.nodes)
    if None in values:
        return None
    return max((v for v in values if v is not None), default=0) or types.of(
        qualtype(node)
    )


def variable_alignment(
    aliases: Sequence[_Decl], records: Sequence[_Decl], abi: BuiltinAbi | None
) -> Callable[[dict[str, Any]], int | None]:
    """Index the types of one translation unit once for all its variables."""
    return partial(
        clang_var_alignment_bits, abi=abi, types=TypeAlignments(abi, aliases, records)
    )


@dataclass(frozen=True)
class NaturalAlignment:
    """A direct builtin object whose XML type supplies its natural alignment."""

    file: str
    line: int
    spelling: str
    bits: int

    def matches(self, node: dict[str, Any]) -> bool:
        typ = node.get("type")
        path = node_file(node, "")
        return (
            isinstance(typ, dict)
            and "typeAliasDeclId" not in typ
            and "desugaredQualType" not in typ
            and node.get("mangledName") == node.get("name")
            and not any(
                isinstance(attr, dict)
                and attr.get("kind") in {"AliasAttr", "AsmLabelAttr", "WeakRefAttr"}
                for attr in ast_inner(node)
            )
            and node_line(node) == self.line
            and bool(path)
            and (path == self.file or realpath(path) == realpath(self.file))
            and canonical_int_runs(qualtype(node)) == canonical_int_runs(self.spelling)
        )


def clang_variable_alignment_map(
    clang_root: dict[str, Any],
    *,
    natural: Mapping[str, NaturalAlignment] | None = None,
) -> dict[str, int]:
    """Declared alignment (bits) of variables with supporting compiler evidence.

    castxml 0.7 writes no alignment specifier on a ``Variable``; the clang AST
    of the same header records it on an ``AlignedAttr``. Keyed by the mangled
    name (the name for C). Only a unique matching direct builtin declaration
    with no alignment attribute can confirm its natural value. A bare
    ``aligned`` or contradictory values leave the variable out.
    """
    # Per key, the value each declaration states (None: unresolved).
    stated: dict[str, list[int | None]] = {}
    confirmed: dict[str, int] = {}
    seen: set[str] = set()
    typedefs: dict[str, dict[str, Any]] = {}

    # A list, not a recursive closure: a function that names itself is a cycle,
    # which would hold the tree until a collection.
    pending = [(child, False) for child in reversed(ast_inner(clang_root))]
    while pending:
        node, nested = pending.pop()
        if not isinstance(node, dict) or node.get("kind") in _BODY_KINDS:
            continue
        if node.get("kind") == "TypedefDecl" and isinstance(node.get("id"), str):
            typedefs[node["id"]] = node
        if node.get("kind") == "VarDecl" and not node.get("isImplicit"):
            # File-scope: castxml writes no mangled name, so the plain name is its
            # key. Mach-O clang mangles a C global as "_name", so mangledName would
            # never match. A namespace or class member is keyed by its mangled name.
            if nested:
                key = str(node.get("mangledName") or "")
            else:
                key = str(node.get("name") or "")
            values = _stated_alignment(node, typedefs)
            if natural and key in natural:
                candidate = natural[key]
                if key in seen:
                    confirmed.pop(key, None)
                elif not nested and not values and candidate.matches(node):
                    confirmed[key] = candidate.bits
                seen.add(key)
            if key and values:
                if None in values:
                    stated.setdefault(key, []).append(None)
                elif any(values):
                    # An all-zero specifier (valid _Alignas(0)) has no effect:
                    # it states nothing, so the declaration contributes nothing.
                    stated.setdefault(key, []).append(
                        max(v for v in values if v is not None)
                    )
        inner_nested = nested or node.get("kind") in _SCOPE_KINDS
        pending.extend((child, inner_nested) for child in reversed(ast_inner(node)))

    for key, values in stated.items():
        first = values[0]
        if first is not None and all(v == first for v in values):
            confirmed[key] = first
    return confirmed


def clang_var_type_abi_fact(
    node: dict[str, Any], abi: BuiltinAbi | None
) -> Fact[AbiFundamental] | None:
    """The builtin size/alignment fact for the variable's type, withheld when
    a bare ``aligned`` makes the real alignment unknown -- otherwise a consumer
    falling back to the natural alignment (``compare.declared_alignment``)
    would read an over-aligned variable as naturally aligned."""
    if _has_unresolved_aligned(node):
        return None
    return builtin_type_fact(qualtype_desugared(node), abi)
