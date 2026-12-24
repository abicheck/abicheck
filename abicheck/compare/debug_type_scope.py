# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors

"""Which debug-info types a comparison diffs at the L1 tier -- read off the
Phase 2 debug-type join (evidence-entity-model plan).

``diff_platform._diff_dwarf`` diffs only the debug types that *are* the
header-declared ones, so an internal type sharing a name with nothing public
never reaches the layout detectors. That question used to be answered by a
private bare-name rule (a debug name was in scope when it or its last
``::`` segment equalled any header record's bare name), which let
``impl::Foo`` in whenever a public ``api::Foo`` existed -- name equality,
not evidence. It is now the debug-type join's own answer: a debug type is in
scope when its qualified name identifies a header entity of the same kind on
either side of the comparison (:meth:`~abicheck.compare.debug_type_join.
DebugTypeJoin.debug_names_joined`, with a layout-contradicted candidate
still counting -- the header and the binary disagreeing about a public type
is no reason to stop diffing it).

A type opaque (forward-declared only) in *both* snapshots' headers stays out:
callers never see its fields.

A specialization of a class template a public header *defines*
(``AbiSnapshot.class_template_defined``) is in scope on either side: its
layout is what callers instantiate. castxml records an implicitly
instantiated specialization incomplete and a clang/gcc backend records only
the template pattern, so neither joins the debug type that carries the
layout; without this a field added to such a specialization read
``NO_CHANGE``. The template is matched by its exact qualified spelling. A
template the headers only declare admits nothing by name alone. When they
define a partial pattern, a public by-value parameter can identify a concrete
layout by its exact header spelling and corresponding debug parameter.
``policy/depth_projection.py`` uses the same scope for the projected pair's
raw debug pool.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.specialization_spelling import (
    canonical_specialization_spelling,
    specialized_template,
)
from ..model.surface_facts import declared_in_headers
from ..model.type_spelling_resolve import record_key
from .debug_type_join import join_debug_types
from .public_surface import public_functions

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot

__all__ = ["DebugLayoutScope", "debug_layout_scope"]

#: ``(struct names, enum names)``; ``None`` for a kind with no header model
#: to scope by, so every debug type of that kind is diffed (the
#: DWARF-only mode).
DebugLayoutScope = tuple["frozenset[str] | None", "frozenset[str] | None"]


def debug_layout_scope(
    old: AbiSnapshot, new: AbiSnapshot, *, undeclared_recorded: bool = False
) -> DebugLayoutScope:
    """The debug struct/enum names ``_diff_dwarf`` compares for *old*/*new*.

    Pass *undeclared_recorded* only when the caller also compares what the scope
    leaves out (``compare.undeclared_debug_types``). Every other caller drops
    those types, so a kind no header declares stays unscoped for it.
    """
    old_named, new_named = _named_by_header(old), _named_by_header(new)
    # Headers that declare no type of a kind say that every debug type of it is
    # undeclared; that is not the absence of a header model.
    headers = undeclared_recorded and (old.from_headers or new.from_headers)
    return (
        _scope(old_named, new_named, "record")
        | _defined_specializations(old, new)
        | _public_partial_specializations(old)
        | _public_partial_specializations(new)
        if old.declarations.types or new.declarations.types or headers
        else None,
        _scope(old_named, new_named, "enum")
        if old.declarations.enums or new.declarations.enums or headers
        else None,
    )


def _public_partial_specializations(snap: AbiSnapshot) -> set[str]:
    """Keep layouts witnessed by an exact public by-value declaration and DIE."""
    layout = snap.declarations.debug_layout
    if layout is None or not layout.function_signatures:
        return set()
    partial_owners = {
        specialized_template(record_key(record))
        for record in snap.declarations.types
        if record.is_template_pattern and not record.is_opaque
    } - {None}
    if not partial_owners:
        return set()
    aliases = snap.declarations.typedefs_qualified
    names = set()
    for symbol, function in public_functions(snap).items():
        signature = layout.function_signatures.get(symbol)
        if (
            declared_in_headers(function).value is not True
            or signature is None
            or len(signature.params) != len(function.params)
        ):
            continue
        for header, compiled in zip(function.params, signature.params, strict=True):
            name = compiled.record_by_value
            if (
                not name
                or name not in layout.structs
                or specialized_template(name) not in partial_owners
                or header.pointer_depth
            ):
                continue
            written = aliases.get(header.type, header.type)
            if canonical_specialization_spelling(
                written.removeprefix("::")
            ) == canonical_specialization_spelling(name):
                names.add(name)
    return names


def _defined_specializations(old: AbiSnapshot, new: AbiSnapshot) -> frozenset[str]:
    """The debug struct names on either side that specialize a class
    template either side's public headers define."""
    defined = set(old.class_template_defined or ()) | set(
        new.class_template_defined or ()
    )
    if not defined:
        return frozenset()
    names: set[str] = set()
    for snap in (old, new):
        layout = snap.declarations.debug_layout
        if layout is None:
            continue
        names.update(n for n in layout.structs if specialized_template(n) in defined)
    return frozenset(names)


def _named_by_header(snap: AbiSnapshot) -> dict[tuple[str, str], bool]:
    """``(kind, debug name) -> every header entity it names is opaque`` for
    each debug type whose qualified name identifies a header entity (joined,
    or rejected on layout)."""
    join = join_debug_types(snap)
    opaque = {
        ident.node_id
        for rec, ident in zip(snap.declarations.types, join.identities.records)
        if rec.is_opaque
    }
    named: dict[tuple[str, str], bool] = {}
    for rec in join.join.right.values():
        nodes = (*rec.candidates, *rec.rejected)
        if not nodes:
            continue
        occ = join.occurrences[rec.subject]
        key = (occ.kind, occ.name)
        named[key] = named.get(key, True) and all(n in opaque for n in nodes)
    return named


def _scope(
    old_named: dict[tuple[str, str], bool],
    new_named: dict[tuple[str, str], bool],
    kind: str,
) -> frozenset[str]:
    names = {n for k, n in (*old_named, *new_named) if k == kind}
    both_opaque = {
        n
        for n in names
        if old_named.get((kind, n)) is True and new_named.get((kind, n)) is True
    }
    return frozenset(names - both_opaque)
