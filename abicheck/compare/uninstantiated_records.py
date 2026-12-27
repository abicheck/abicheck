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

"""Class-template specializations that a side's headers only name.

Such a record has no bases, fields or members to compare. This module tells it
from a forward-declared type and keeps it out of the comparisons that would
read the missing facts as an empty class.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model import RecordType
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.comparison_memo import comparison_memoized
from ..model.vocabulary import ScopeOrigin
from .qualified_name_normalization import (
    is_inline_abi_namespace_segment,
    strip_inline_abi_namespaces,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def top_level_index(text: str, char: str) -> int:
    """Index of the first *char* outside ``<>``/``()`` nesting, or ``-1``."""
    depth = 0
    for i, ch in enumerate(text):
        if ch == char and depth == 0:
            return i
        if ch in "<(":
            depth += 1
        elif ch in ">)":
            depth = max(depth - 1, 0)
    return -1


#: An enumeration constant as a template argument, by value: ``mode(4)`` in a
#: clang type, ``(mode)4`` in a demangled name.
_ENUM_ARGUMENT = re.compile(
    r"(?<=[<,])(?:[A-Za-z_][\w:]*\((-?\d+)\)|\([A-Za-z_][\w:]*\)(-?\d+))(?=[,>])"
)


def spelling_key(name: str) -> str:
    """The key of a specialization that producers spell differently: castxml
    writes ``Box<int *>`` and the demangler ``Box<int*>``. Clang's template
    graph writes only the value of an enumeration constant."""
    return _ENUM_ARGUMENT.sub(lambda match: match[1] or match[2], "".join(name.split()))


def specialization_spelling(record: RecordType) -> str:
    return spelling_key(record.qualified_name or record.name)


def template_of(spelling: str) -> str | None:
    """``ns::Box<double>`` -> ``ns::Box``, only when one argument list closes
    the name (a nested template's specialization makes no claim)."""
    cut = spelling.find("<")
    if cut <= 0 or top_level_index(spelling[cut + 1 :], ">") != len(spelling) - cut - 2:
        return None
    return spelling[:cut]


def graph_defined_templates(snapshot: AbiSnapshot) -> frozenset[tuple[str, ...]]:
    """The specialized class templates that the header graph proves defined, as
    scopes without inline namespaces.

    A template's own node says so. A graph from an older version has only the
    implicit instantiations of the primary template.
    """
    graph = getattr(snapshot, "surface_graph", None)
    found = {strip_inline_abi_namespaces(t) for t in graph_min_args(snapshot)}
    for node in graph.nodes if graph is not None else ():
        if (
            node.kind == "template_instantiation"
            and (node.attrs or {}).get("instantiated_from") == "primary"
        ):
            template = template_of(spelling_key(node.label))
            if template is not None:
                found.add(strip_inline_abi_namespaces(template))
    return frozenset(found)


def graph_min_args(snapshot: AbiSnapshot) -> dict[str, int]:
    """The arguments that a use must write, for each class template that the
    header graph proves defined, by qualified name."""
    graph = getattr(snapshot, "surface_graph", None)
    return {
        node.label: node.attrs["min_args"]
        for node in (graph.nodes if graph is not None else ())
        if node.kind == "template_decl"
        and (node.attrs or {}).get("defined")
        and "min_args" in node.attrs
    }


def template_defined(snapshot: AbiSnapshot, template: str) -> bool:
    """Whether *snapshot*'s headers define the class template *template*.

    A public header's templates are listed. Any other template needs the header
    graph's proof, because a template that is only declared has the same
    incomplete specializations.
    """
    if (snapshot.class_template_defined or {}).get(template):
        return True
    return strip_inline_abi_namespaces(template) in comparison_memoized(
        "graph_defined_templates",
        snapshot,
        lambda: graph_defined_templates(snapshot),
    )


def _without_inline_namespaces(name: str) -> str:
    """:func:`spelling_key` without inline namespaces, in the arguments too."""
    *scopes, last = spelling_key(name).split("::")
    return "::".join(
        [s for s in scopes if not is_inline_abi_namespace_segment(s)] + [last]
    )


def _partial_origins(snapshot: AbiSnapshot) -> dict[str, set[str]]:
    """Specialization -> the ``template_decl`` nodes of the partial
    specializations that *snapshot* instantiated it from."""
    graph = getattr(snapshot, "surface_graph", None)
    if graph is None:
        return {}
    names = {
        node.id: _without_inline_namespaces(node.label)
        for node in graph.nodes
        if node.kind == "template_instantiation"
        and (node.attrs or {}).get("instantiated_from") == "partial"
    }
    found: dict[str, set[str]] = {}
    for edge in graph.edges:
        if edge.kind == "DECL_INSTANTIATES_TEMPLATE" and edge.src in names:
            found.setdefault(names[edge.src], set()).add(edge.dst)
    return found


def _defined_patterns(snapshot: AbiSnapshot) -> frozenset[str]:
    graph = getattr(snapshot, "surface_graph", None)
    return frozenset(
        node.id
        for node in (graph.nodes if graph is not None else ())
        if node.kind == "template_decl" and (node.attrs or {}).get("defined")
    )


def _partial_defined(
    snapshot: AbiSnapshot, record: RecordType, peer: AbiSnapshot
) -> bool:
    """Whether *snapshot* defines the partial specialization that *peer*
    instantiates *record* from (``std::function<R(Args...)>``, whose primary
    template is only declared)."""
    origins = comparison_memoized(
        "partial_origins", peer, lambda: _partial_origins(peer)
    ).get(_without_inline_namespaces(record.qualified_name or record.name), set())
    return bool(origins) and origins <= comparison_memoized(
        "defined_patterns", snapshot, lambda: _defined_patterns(snapshot)
    )


def uninstantiated(
    snapshot: AbiSnapshot, record: RecordType, peer: AbiSnapshot
) -> bool:
    """Whether *record* is a specialization *snapshot*'s headers only name.

    castxml leaves ``Box<B>`` incomplete when the headers only name it
    (``Box<B> *p``) and the extractor could not complete it, for example
    because ``B`` is only declared, or because ``Box`` is another project's
    template (``sycl::item``). A forward-declared struct looks the same.
    The template's own definition tells the two apart: when it is there, the
    type is not opaque and its layout is only unmeasured. *peer* is the other
    side: only its instantiation says which partial specialization the type uses.
    """
    if not record.is_opaque:
        return False
    template = template_of(specialization_spelling(record))
    # Only the library's own templates are listed. A system header's
    # ``std::optional<int>`` is incomplete until some declaration instantiates it.
    return template is not None and (
        record.origin is ScopeOrigin.SYSTEM_HEADER
        or template_defined(snapshot, template)
        or _partial_defined(snapshot, record, peer)
    )


def unlisted_nonpublic(
    snapshot: AbiSnapshot, record: RecordType, peer: AbiSnapshot
) -> bool:
    """Whether *record* is :func:`uninstantiated` and of a template that no
    public header defines."""
    return (
        record.origin is not ScopeOrigin.PUBLIC_HEADER
        and uninstantiated(snapshot, record, peer)
        and template_of(specialization_spelling(record))
        not in (snapshot.class_template_defined or {})
    )


def unmeasured_pair_changes(
    old: AbiSnapshot, new: AbiSnapshot, old_rec: RecordType, new_rec: RecordType
) -> list[Change] | None:
    """The structural findings for a matched pair with an :func:`uninstantiated`
    side, or ``None`` when both sides were measured (or are plainly opaque).

    Nothing structural can be compared, and ``diff_layout`` says so. One change
    is still certain: the new headers declare the template and no longer define
    it, so consumers that instantiated the type cannot any more. A side that does
    not list the template (a baseline from an older version) proves nothing.
    """
    if uninstantiated(new, new_rec, old):
        return []
    if not uninstantiated(old, old_rec, new):
        return None
    template = template_of(specialization_spelling(new_rec))
    if not new_rec.is_opaque or template not in (new.class_template_min_args or {}):
        return []
    return [became_opaque(new_rec.name, old_rec, new_rec)]


def became_opaque(name: str, old_rec: RecordType, new_rec: RecordType) -> Change:
    return make_change(
        ChangeKind.TYPE_BECAME_OPAQUE,
        symbol=name,
        name=name,
        old_value="complete",
        new_value="opaque",
        entity_id=old_rec.entity_id or new_rec.entity_id,
    )


def measured_types(snapshot: AbiSnapshot, peer: AbiSnapshot) -> list[RecordType]:
    """The records whose members *snapshot* lists: all but the uninstantiated."""
    return [
        t for t in snapshot.declarations.types if not uninstantiated(snapshot, t, peer)
    ]
