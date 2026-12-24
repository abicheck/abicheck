# SPDX-License-Identifier: Apache-2.0
"""Classify a removed function from old declaration and export evidence."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.surface_facts import (
    is_binary_exported,
    is_export_confirmed_absent,
    is_export_table_only_record,
    surface_fact_summary,
    visibility_label,
)
from ..model.synthetic_key import is_synthetic_ctor_key, is_synthetic_dtor_key
from ..model.vocabulary import AccessLevel
from .elf_only_demangle import elf_only_demangled_name
from .header_removal_evidence import HeaderRemovalQualification, header_removal_evidence


def _is_emitted_by_consumers(mangled: str, function: Function) -> bool:
    """Whether no export confirms a member every consumer emits for itself."""
    # castxml names no symbol for a constructor or destructor written in the
    # class; one the library exported would have been matched to its export.
    emitted = function.is_compiler_generated is True or (
        function.is_inline is True
        and (is_synthetic_ctor_key(mangled) or is_synthetic_dtor_key(mangled))
    )
    return emitted and not is_binary_exported(function)


def check_removed_function(
    mangled: str,
    f_old: Function,
    new_all: dict[str, Function],
    elf_only_mode: bool,
) -> Change:
    """Create a Change for a function that was removed or hidden."""
    f_hidden = new_all.get(mangled)
    if (
        f_hidden is not None
        # The new side still declares it but no longer exports it -- read
        # from the export fact, which is exactly this question (and, unlike
        # the old enum, does not also assert anything about the
        # declaration). See model/surface_facts.py.
        and is_export_confirmed_absent(f_hidden)
        and not (elf_only_mode and is_export_table_only_record(f_old))
    ):
        return make_change(
            ChangeKind.FUNC_VISIBILITY_CHANGED,
            symbol=mangled,
            name=f_old.name,
            old_value=visibility_label(f_old),
            new_value=visibility_label(f_hidden),
            # See Change.symbol_binding's docstring -- stamped here too, not just on removal below.
            symbol_binding=f_old.elf_binding.value if f_old.elf_binding else None,
            entity_id=f_old.entity_id or f_hidden.entity_id,
            # The three split facts for the *new* side, which is the side
            # this finding is about: a reader can see that the declaration
            # survived and only the export went away, rather than having to
            # infer it from one conflated enum value (see Change.
            # surface_facts and model/surface_facts.py).
            surface_facts=surface_fact_summary(f_hidden),
        )
    if is_export_table_only_record(f_old) and elf_only_mode:
        removed_kind = ChangeKind.FUNC_REMOVED_ELF_ONLY
    elif is_export_confirmed_absent(f_old):
        # The old side *confirmed* this declaration was never exported -- a
        # public header-only inline, a hidden friend, a declaration a version
        # script already kept out of the dynamic table. There is no symbol for
        # a consumer to fail to bind to, so its disappearance cannot be the
        # binary break `FUNC_REMOVED`'s own impact text describes ("old
        # binaries call a symbol that no longer exists"); it is the
        # source/API break `INLINE_FUNCTION_REMOVED` already names, and that
        # kind's own definition is exactly this shape -- "public header-only
        # ... removed (no exported symbol)".
        #
        # Reached only since the export axis gained
        # `export_transition.has_observed_contract_evidence`, which
        # deliberately keeps a promised-but-unexported declaration in
        # `public_functions` (it has to, or a regained export reports as
        # `FUNC_ADDED`). Keeping it in the population is right; scoring its
        # removal as an ABI break is not, and it read as one for every such
        # declaration, not only the hidden friend that surfaced it
        # (catalog case96_hidden_friend_removed, whose verdict went
        # API_BREAK -> BREAKING).
        removed_kind = ChangeKind.INLINE_FUNCTION_REMOVED
    elif _is_emitted_by_consumers(mangled, f_old):
        # An implicit special member the compiler synthesized (castxml's
        # `artificial="1"`) and no export table confirms: it is generated
        # inline in every consumer that uses it, so a const member deleting
        # the implicit default constructor/`operator=` is a source break
        # for C++ consumers, never a missing symbol (catalog case30). The
        # same holds for one written in the class (`V(const V &) = default;`).
        removed_kind = ChangeKind.INLINE_FUNCTION_REMOVED
    else:
        removed_kind = ChangeKind.FUNC_REMOVED
    evidence: HeaderRemovalQualification = {}
    signature, location = f_old.name, None
    if removed_kind is ChangeKind.INLINE_FUNCTION_REMOVED:
        signature, location, evidence = header_removal_evidence(f_old)
        subject = (
            "Compiler-generated member"
            if f_old.is_compiler_generated is True
            else "Function declaration"
        )
        description = f"{subject} removed (it had no exported symbol): {signature}"
    else:
        description = (
            f"{visibility_label(f_old).capitalize()} function removed: {signature}"
        )
    if evidence:
        description = f"Old header overload could not be matched: {signature}"
    elif f_old.access is AccessLevel.PRIVATE and is_synthetic_ctor_key(mangled):
        description = (
            f"Private constructor missing from the new capture: {mangled}. "
            "The declaration has a synthetic name and its ELF linkage is unresolved."
        )
    return make_change(
        removed_kind,
        symbol=mangled,
        description=description,
        old_value=signature,
        source_location=location,
        # See Change.symbol_binding's docstring — None when not captured.
        symbol_binding=f_old.elf_binding.value if f_old.elf_binding else None,
        entity_id=f_old.entity_id,
        demangled_symbol=elf_only_demangled_name(mangled, f_old),
        # The old side's three facts: whether this removal rests on header
        # evidence, on the export table, or on neither (see
        # Change.surface_facts).
        surface_facts=surface_fact_summary(f_old),
        **evidence,
    )
