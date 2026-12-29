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

"""A definition DIE read together with the declaration it completes.

An out-of-line definition of a C++ static data member (``alignas(16) int
A::x = 1;``) is a top-level ``DW_TAG_variable`` that carries only
``DW_AT_specification`` plus what the definition adds: clang writes the
linkage name and ``DW_AT_alignment`` there, while the name, ``DW_AT_external``
and type stay on the in-class declaration. Read alone, the definition has no
name and is dropped; and clang's in-class declaration has no linkage name, so
it does not match its export either. The variable was then missing from a
DWARF-only snapshot, with its declared alignment.

A class or enum completed outside its scope (``struct Out::In {...};``) and
every scoped type in a type unit have the same shape: a top-level DIE whose
scope, and often name, are only on the declaration.

:func:`definition_view` returns a view whose attributes are the declaration's
overlaid with the definition's, and the declaration's own enclosing scope.
"""

from __future__ import annotations

from typing import Any

from ..dwarf_utils import attr_int
from ..model import AccessLevel
from ..model.identity import ScopePath
from .dwarf_access import access_from_dwarf, default_member_access_for_tag
from .dwarf_refs import absolute_ref, resolve_die_ref
from .dwarf_scope import namespace_scope_segment, record_scope_segment
from .dwarf_subtree_index import parent_die
from .dwarf_template_names import declared_name

__all__ = ["declaration_placement", "definition_view"]

_RECORD_TAGS = frozenset(
    {"DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type"}
)
_TYPE_TAGS = _RECORD_TAGS | {"DW_TAG_enumeration_type"}
_ROOT_TAGS = frozenset(
    {"DW_TAG_compile_unit", "DW_TAG_partial_unit", "DW_TAG_type_unit"}
)
_UNIT_RELATIVE_FORMS = frozenset(
    {
        "DW_FORM_ref1",
        "DW_FORM_ref2",
        "DW_FORM_ref4",
        "DW_FORM_ref8",
        "DW_FORM_ref_udata",
    }
)


class _DefinitionView:
    """A DIE stand-in: the definition's attributes over its declaration's."""

    __slots__ = ("_die", "attributes")

    def __init__(self, definition: Any, declaration: Any) -> None:
        self._die = definition
        inherited = dict(declaration.attributes)
        if declaration.cu is not definition.cu:
            # A unit-relative reference counts from the declaration's unit.
            for name, attr in inherited.items():
                if attr.form in _UNIT_RELATIVE_FORMS:
                    inherited[name] = attr._replace(
                        form="DW_FORM_ref_addr",
                        value=absolute_ref(attr, declaration.cu),
                    )
        self.attributes = {**inherited, **definition.attributes}
        # The definition is not a declaration, whatever the declaration says.
        self.attributes.pop("DW_AT_declaration", None)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._die, name)


def _enclosing_scope(declaration: Any) -> tuple[str, ScopePath] | None:
    """The ``A::B`` scope and its segments for *declaration*'s parents, or
    ``None`` when a parent cannot be named (an anonymous record)."""
    names: list[str] = []
    segments: list[Any] = []
    parent = parent_die(declaration)
    while parent is not None and parent.tag not in _ROOT_TAGS:
        if "DW_AT_specification" in parent.attributes:
            parent = resolve_die_ref(parent, "DW_AT_specification", parent.cu)
        name = declared_name(parent)
        if parent.tag == "DW_TAG_namespace":
            if name:  # an anonymous namespace contributes no segment
                names.append(name)
                segments.append(namespace_scope_segment(parent, name))
        elif parent.tag in _RECORD_TAGS:
            if not name:
                return None
            grand = parent_die(parent)
            default = default_member_access_for_tag(
                grand.tag if grand is not None else ""
            )
            access = access_from_dwarf(attr_int(parent, "DW_AT_accessibility"), default)
            names.append(name)
            segments.append(record_scope_segment(name, access=access.value))
        else:
            return None
        parent = parent_die(parent)
    names.reverse()
    segments.reverse()
    return "::".join(names), tuple(segments)


def declaration_placement(decl: Any) -> tuple[str, ScopePath, AccessLevel] | None:
    """The scope of *decl* and the access its position gives an unmarked
    member, read from its parents; ``None`` when a parent has no name."""
    try:
        enclosing = _enclosing_scope(decl)
    except Exception:  # noqa: BLE001 - unreadable parents place nothing
        return None
    owner = parent_die(decl)
    if enclosing is None or owner is None:
        return None
    access = (
        default_member_access_for_tag(owner.tag)
        if owner.tag in _RECORD_TAGS
        else AccessLevel.PUBLIC
    )
    return *enclosing, access


def definition_view(
    die: Any, CU: Any, scope: str, scope_path: ScopePath
) -> tuple[Any, str, ScopePath]:
    """``(die, scope, scope_path)`` as the declaration *die* completes has them.

    A definition may stand outside its scope and name its declaration through
    ``DW_AT_specification``: a static data member or namespace variable, and a
    class or enum (``struct Out::In {...};``, or any scoped type in a type
    unit). Unchanged for every other DIE.
    """
    if "DW_AT_specification" not in die.attributes:
        return die, scope, scope_path
    if die.tag not in _TYPE_TAGS and "DW_AT_name" in die.attributes:
        return die, scope, scope_path
    try:
        declaration = resolve_die_ref(die, "DW_AT_specification", CU)
        enclosing = _enclosing_scope(declaration)
    except Exception:  # noqa: BLE001 - an unreadable link leaves the DIE as is
        return die, scope, scope_path
    if enclosing is None:
        return die, scope, scope_path
    return _DefinitionView(die, declaration), enclosing[0], enclosing[1]
