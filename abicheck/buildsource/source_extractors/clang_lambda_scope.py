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

"""Resolve local binding pack names and expanded captures in Clang lambda ASTs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...model.execution_cache import memoized_property

CAPTURE_ALIAS_PREFIX = "@lambda-capture."


def is_capture_pack_reference(ref: dict[str, Any]) -> bool:
    """Clang represents an init-capture pack as a local VarDecl with a pack type."""
    type_obj = ref.get("type")
    return (
        ref.get("kind") == "VarDecl"
        and isinstance(type_obj, dict)
        and str(type_obj.get("qualType", "")).endswith("...")
    )


class CaptureSource:
    """Use direct source tokens to identify init-captures omitted by the AST."""

    def __init__(self, file: str) -> None:
        self.file = file
        self.slots: dict[str, int] = {}

    @memoized_property
    def data(self) -> bytes:
        try:
            return Path(self.file).read_bytes()
        except (OSError, ValueError):
            return b""

    def alias(
        self, start: Any, location: Any, initializer: Any, reference: dict[str, Any]
    ) -> str | None:
        points = (start, location, initializer)
        if not all(isinstance(p, dict) for p in points):
            return None
        if any(
            p.get("file", self.file) != self.file
            or p.get("includedFrom") != start.get("includedFrom")
            for p in points
        ):
            return None
        first, name, rhs = map(_token, points)
        if (
            first is None
            or name is None
            or rhs is None
            or reference.get("kind") != "BindingDecl"
        ):
            return None
        begin, (offset, width), (value, length) = first[0], name, rhs
        if (
            not 0
            <= begin
            < offset
            < offset + width
            <= value
            < value + length
            <= len(self.data)
        ):
            return None
        if self.data[begin : begin + 1] != b"[" or not self.data[
            begin:offset
        ].rstrip().endswith(b"..."):
            return None
        if self.data[offset + width : value].strip() != b"=":
            return None
        binding = reference.get("name")
        if not isinstance(binding, str) or self.data[
            value : value + length
        ] != binding.encode("utf-8"):
            return None
        token = self.data[offset : offset + width]
        return (
            token.decode("ascii")
            if token.isascii() and token.decode("ascii").isidentifier()
            else None
        )


def is_lambda_record(node: Any) -> bool:
    if not isinstance(node, dict) or node.get("kind") != "CXXRecordDecl":
        return False
    definition = node.get("definitionData")
    return isinstance(definition, dict) and definition.get("isLambda") is True


def _token(location: Any) -> tuple[int, int] | None:
    if not isinstance(location, dict) or (
        "spellingLoc" in location or "expansionLoc" in location
    ):
        return None
    offset, length = location.get("offset"), location.get("tokLen")
    if isinstance(offset, int) and isinstance(length, int):
        return offset, length
    return None


def _implicit_capture(
    field_loc: dict[str, Any], initializer_loc: dict[str, Any], body: Any
) -> bool:
    # For a defaulted capture Clang locates the field at its use in the
    # compound-statement body and the synthetic initializer at the default
    # token. An init-capture introduces its field in the capture list.
    if not isinstance(body, dict) or body.get("kind") != "CompoundStmt":
        return False
    span = body.get("range")
    if not isinstance(span, dict):
        return False
    begin_loc, end_loc = span.get("begin"), span.get("end")
    if not isinstance(begin_loc, dict) or not isinstance(end_loc, dict):
        return False
    locations = (field_loc, initializer_loc, begin_loc, end_loc)
    field, initializer, begin, end = map(_token, locations)
    return (
        field is not None
        and initializer is not None
        and begin is not None
        and end is not None
        and initializer[0] < begin[0] < field[0] < end[0]
        and all(
            loc.get("includedFrom") == begin_loc.get("includedFrom")
            for loc in locations
        )
        and len({loc["file"] for loc in locations if "file" in loc}) <= 1
    )


def _capture(
    field: dict[str, Any],
    initializer: Any,
    body: Any,
    start: Any,
    source: CaptureSource | None,
) -> tuple[dict[str, Any], str | None] | None:
    # In JSON, captures are unnamed fields paired with initializers. For a
    # simple capture the field and its DeclRefExpr occupy the same token.
    # For an init-capture they point to the alias and the RHS, respectively.
    while isinstance(initializer, dict) and initializer.get("kind") in {
        "ParenListExpr",
        "ImplicitCastExpr",
    }:
        children: list[Any] = initializer.get("inner") or []
        if len(children) != 1:
            return None
        initializer = children[0]
    if not isinstance(initializer, dict) or initializer.get("kind") != "DeclRefExpr":
        return None
    field_loc = field.get("loc")
    span = initializer.get("range")
    reference = initializer.get("referencedDecl")
    if (
        not isinstance(field_loc, dict)
        or not isinstance(span, dict)
        or not isinstance(reference, dict)
    ):
        return None
    initializer_loc = span.get("begin")
    if not isinstance(initializer_loc, dict) or initializer_loc != span.get("end"):
        return None
    if (
        field_loc == initializer_loc and _token(field_loc) is not None
    ) or _implicit_capture(field_loc, initializer_loc, body):
        return reference, None
    if source is not None:
        alias = source.alias(start, field_loc, initializer_loc, reference)
        if alias is not None:
            return reference, alias
    return None


def _lambda_captures(
    inner: list[Any], start: Any, source: CaptureSource | None
) -> list[tuple[dict[str, Any], str | None]] | None:
    if len(inner) < 2 or not is_lambda_record(inner[0]):
        return None
    members = [c for c in (inner[0].get("inner") or ()) if isinstance(c, dict)]
    # A generic lambda can introduce its own parameter pack. A simple capture
    # does not introduce a name that can shadow an enclosing binding.
    if any(c.get("kind") == "FunctionTemplateDecl" for c in members):
        return None
    if not any(
        c.get("kind") == "CXXMethodDecl" and c.get("name") == "operator()"
        for c in members
    ):
        return None
    fields = [c for c in members if c.get("kind") == "FieldDecl"]
    if len(fields) != len(inner) - 2:
        return None
    refs = []
    for field, capture in zip(fields, inner[1:-1], strict=True):
        entry = _capture(field, capture, inner[-1], start, source)
        if entry is None:
            return None
        refs.append(entry)
    return refs


def lambda_binding_scope(
    node: dict[str, Any],
    inner: list[Any],
    amap: dict[str, str],
    binding_names: dict[str, str] | None,
    source: CaptureSource | None,
) -> tuple[dict[str, str], dict[str, str] | None]:
    if not binding_names:
        return amap, None
    span = node.get("range")
    start = span.get("begin") if isinstance(span, dict) else None
    refs = _lambda_captures(inner, start, source)
    if refs is None:
        return amap, None

    # Concrete captures can reference expanded BindingDecls that are absent
    # from the JSON declaration tree.
    expanded: dict[str, str] = {}
    aliases: dict[str, str] = {}
    for index, (reference, alias) in enumerate(refs):
        name, identifier = reference.get("name"), reference.get("id")
        if (
            reference.get("kind") == "BindingDecl"
            and isinstance(name, str)
            and name in binding_names
            and isinstance(identifier, str)
            and identifier not in amap
        ):
            expanded.setdefault(identifier, f"{binding_names[name]}.{index}")
        if alias is not None:
            if source is None or not isinstance(node.get("id"), str):
                return amap, None
            scope = source.slots.setdefault(node["id"], len(source.slots))
            aliases.setdefault(alias, f"{CAPTURE_ALIAS_PREFIX}{scope}.{index}")
    return (
        amap | expanded if expanded else amap,
        binding_names | aliases if aliases else binding_names,
    )
