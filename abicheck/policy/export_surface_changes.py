# SPDX-License-Identifier: Apache-2.0
"""Scope decisions for findings backed by dynamic export evidence."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..compare.export_owner_resolution import unexported_private_placeholders
from ..model import ScopeOrigin
from ..model.change import Change
from ..model.evidence_status import ReachabilityState
from ..model.export_entity_name import entity_name_components
from ..model.export_index import (
    all_export_names,
    build_raw_export_index_from_elf,
    platform_export_read,
)
from ..model.export_read import ExportReadState
from ..model.inline_reach import FRIEND_CLASS, family_name
from ..model.owner_recovery import itanium_class_metadata_owner, local_entity_prefix
from ..model.vocabulary import AccessLevel
from .public_surface_index import PublicSurface
from .unused_private_members import unused_private_members

#: The symbol is known but not in the public export set.
REASON_NOT_EXPORTED = "not-exported"
#: An internal-namespace (``detail::``/``impl::``/``internal::``) type's layout
#: churn that the internal-leak detector confirmed is NOT reachable from any
#: public API root, so it is truly private and must not drive a hard ABI verdict
#: (ISSUE-15: oneTBB ``tbb::detail::*`` / ``rml::internal::*`` DWARF-only churn).
#: Also an exported private member that only the library can call.
REASON_PRIVATE_INTERNAL_UNREACHABLE = "private-internal-unreachable"

_WORD = re.compile(r"[A-Za-z_]\w*")
#: The last component of a written name; ``None`` for an operator's symbol.
_LEAF = re.compile(r"(?<![~\w])[A-Za-z_]\w*$")

#: Kinds that an *undeclared export* seeding must never demote.
#:
#: `policy.public_surface_closure._seed_undeclared_exports` places an
#: export-table-only symbol in `all_symbols` so binary-level *property*
#: churn on it (alignment, size, binding) is recognised as provably outside
#: the declared contract. The symbol's **disappearance** is a different
#: fact: the catalog's own ground truth
#: (`catalog/cases/case182_accidental_export_removed_still_breaking`) states
#: it exactly -- "the absence of a header declaration proves it wasn't part
#: of the documented contract; it does not prove nobody depends on it. A
#: consumer that obtained the symbol via dlsym(), a leaked internal header,
#: or a hand-written prototype fails at lookup time once v2 removes it."
#:
#: Without this, seeding turned that case from BREAKING (exit 4) into a
#: clean exit 0 -- a real break hidden by a noise filter, which is the one
#: failure "suppressing the noise and hiding a real break look the same
#: from the noisy side" names. Scoped to the seeded set, so a *declared*
#: private symbol's removal keeps its long-standing demotion.
_UNDECLARED_EXPORT_KEEP_KINDS: frozenset[str] = frozenset(
    {
        "func_removed",
        "func_removed_elf_only",
        "var_removed",
        "var_removed_elf_only",
    }
)

#: The addition counterpart of :data:`_UNDECLARED_EXPORT_KEEP_KINDS`, and the
#: reason this rule is side-aware rather than a single union test.
#:
#: Seeding placed an export-table-only symbol in ``all_symbols`` so *property*
#: churn on it could be demoted. A symbol's **appearance** is not churn. The
#: demotion policy's whole argument is that an undocumented export's ongoing
#: existence is not a promise the library made -- which says nothing about a
#: symbol the new artifact newly exports and the old one did not. Treating
#: that as "not-exported" was doubly wrong: the export table is the very
#: evidence that placed the symbol in the surface, so the reason code
#: contradicted its own premise, and the run then reported ``Additions: 0``
#: and recommended ``PATCH`` for a release that had genuinely grown its
#: exported surface -- a SemVer misclassification, not a noise filter.
#:
#: Symmetric with the removal set above: persistence or removal of an
#: undocumented export may follow the intended demotion policy; introduction
#: of a new externally exported symbol stays visible as an addition.
_UNDECLARED_EXPORT_ADDITION_KINDS: frozenset[str] = frozenset(
    {
        "func_added",
        "func_added_elf_only",
        "var_added",
        "var_added_elf_only",
    }
)


def _is_undeclared_export_existence_change(
    change: Change, surf_old: PublicSurface, surf_new: PublicSurface
) -> bool:
    """Whether *change* is an appearance or disappearance of a symbol only
    the export table knew.

    Side-aware, because the two directions rest on different evidence. A
    removal is answered against the side that still *had* the symbol (OLD);
    an addition against the side that newly has it (NEW). A union test over
    both sides answers neither question -- it merely asks whether the name
    was undeclared *somewhere*, which for an addition is the same as asking
    nothing at all.
    """
    sym = change.symbol or ""
    if not sym:
        return False
    if change.kind.value in _UNDECLARED_EXPORT_KEEP_KINDS:
        return sym in surf_old.undeclared_export_symbols
    if change.kind.value in _UNDECLARED_EXPORT_ADDITION_KINDS:
        return sym in surf_new.undeclared_export_symbols
    return False


def headerless_local_binding(
    change: Change, surf_old: PublicSurface, surf_new: PublicSurface
) -> bool:
    # A GNU-unique local static is itself a dynamic export. Optimized DWARF
    # can describe its enclosing function even when no copy of that function
    # was exported. Without header provenance the owner's linkage cannot
    # establish that the static's process-wide binding is private.
    if (
        change.kind.value
        in {"symbol_binding_became_unique", "symbol_binding_lost_unique"}
        and local_entity_prefix(change.symbol or "")
        and not (surf_old.has_provenance or surf_new.has_provenance)
    ):
        return True
    return False


def read_in_public_header(change: Change) -> bool:
    """Whether the detector read this declaration in a public header.

    A template pattern has no export and no record a public signature
    reaches, so the closure cannot place it; the detector that compared the
    header declarations already did (``public_reachability``).
    """
    return (
        change.reachability_kind == "direct_public_symbol"
        and change.reachability_state is ReachabilityState.PROVEN_REACHABLE
    )


def public_rtti_access_loss(change: Change, surface: PublicSurface) -> bool:
    """A header-declared exception can cross a boundary absent from its signature."""
    if (change.kind.value, change.old_value, change.new_value) != (
        "rtti_inheritance_changed",
        "public",
        "nonpublic",
    ):
        return False
    name = itanium_class_metadata_owner(change.symbol or "")
    if not name:
        return False
    origin = surface.origin_by_qualified_key.get(name)
    if origin is None and "::" not in name and name not in surface.ambiguous_type_names:
        origin = surface.origin_by_key.get(name)
    return origin == ScopeOrigin.PUBLIC_HEADER


if TYPE_CHECKING:
    from ..model.declarations import Function
    from ..model.snapshot import AbiSnapshot


def index_method_removals(
    snap: AbiSnapshot, surface: PublicSurface, functions: list[Function]
) -> None:
    """Index old-side evidence needed to judge deletion and removal."""
    surface.unused_private = unused_private_members(snap)
    complete_elf_exports = False
    exported: frozenset[str] = frozenset()
    if snap.elf is not None:
        index = build_raw_export_index_from_elf(snap.elf)
        exported = all_export_names(index)
        surface.preserved_method_removals.update(exported)
        complete_elf_exports = (
            platform_export_read(snap.elf, index) == ExportReadState.COMPLETE
        )
        if complete_elf_exports:
            surface.private_unexported_methods.update(
                unexported_private_placeholders(functions, exported)
            )
    surface.library_only_methods.update(
        _library_only_private_methods(snap, functions, exported)
    )
    for fn in functions:
        if fn.is_virtual or fn.is_pure_virtual:
            surface.preserved_method_removals.add(fn.mangled)
        elif (
            complete_elf_exports
            and fn.mangled
            and fn.access == AccessLevel.PRIVATE
            and not fn.is_hidden_friend
            and fn.binary_exported_fact is not None
            and fn.binary_exported_fact.is_present
            and fn.binary_exported_fact.value is False
        ):
            surface.private_unexported_methods.add(fn.mangled)


def _library_only_private_methods(
    snap: AbiSnapshot, functions: list[Function], exported: frozenset[str]
) -> set[str]:
    """Exported private members that no code outside the library can call.

    Only the class and its friends can name a private member. A consumer calls one
    through code that the headers put into it (an inline or template body, a
    default argument, an initializer), or as a friend that it defines itself.
    ``cxx_inline_reach`` lists what the headers' code uses and, in
    ``private_access``, which members a consumer's own code can name. A friend that
    the headers leave undefined must be defined by the library. A virtual member is a vtable slot, and a special member
    or an operator can be used without being named, so neither is decided here.
    """
    reach = snap.cxx_inline_reach
    if reach is None or not reach.private_access:
        return set()
    owners = _LibraryFriends(exported)
    # A reference that was not resolved could be to any member of its name.
    unresolved = {word for text in reach.unresolved for word in _WORD.findall(text)}
    if any(text.startswith("<") for text in reach.unresolved):
        return set()
    found: set[str] = set()
    for fn in functions:
        leaf = _LEAF.search(fn.name)
        if (
            fn.access != AccessLevel.PRIVATE
            or fn.is_virtual
            or fn.is_pure_virtual
            or fn.is_hidden_friend
            or not fn.mangled.startswith("_Z")
            or leaf is None
            or leaf[0] in unresolved
        ):
            continue
        # A constructor's or destructor's last component is a marker.
        parsed = entity_name_components(fn.mangled)
        if parsed is None or leaf[0] != parsed.components[-1]:
            continue
        family = family_name(parsed.components)
        if family is None or family in reach.reached or fn.mangled in reach.symbols:
            continue
        friends = reach.private_access.get(fn.mangled)
        if friends is None or not all(map(owners.defines, friends)):
            continue
        found.add(fn.mangled)
    return found


class _LibraryFriends:
    """Which friends the library defines, by its exports."""

    def __init__(self, exported: frozenset[str]) -> None:
        self._exported = exported
        self._classes: set[str] | None = None

    def defines(self, friend: str) -> bool:
        """A friend function is its linkage name; a class shows by its members."""
        if not friend.startswith(FRIEND_CLASS):
            return friend in self._exported
        if self._classes is None:
            self._classes = set()
            for symbol in self._exported:
                parsed = entity_name_components(symbol)
                if parsed is not None and len(parsed.components) > 1:
                    self._classes.add("::".join(parsed.components[:-1]))
        return friend.removeprefix(FRIEND_CLASS) in self._classes


def keep_method_removal(
    change: Change, surface: PublicSurface
) -> tuple[bool, str | None] | None:
    """Whether to keep a method loss that the old side decides, and the reason
    when it is out of scope; ``None`` for any other finding."""
    if change.kind.value in {"func_deleted", "func_removed", "inline_function_removed"}:
        if change.symbol in surface.library_only_methods:
            return False, REASON_PRIVATE_INTERNAL_UNREACHABLE
        if change.symbol in surface.preserved_method_removals:
            return True, None
        if change.symbol in surface.private_unexported_methods:
            return False, REASON_NOT_EXPORTED
    return None
