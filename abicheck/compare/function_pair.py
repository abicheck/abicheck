# SPDX-License-Identifier: Apache-2.0
"""Compare a matched function with its signature and export evidence."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..model.call_interface import SYSV_AMD64
from ..model.callback_noexcept import (
    direct_callback_exception_spec,
    direct_member_pointer_qualifiers,
)
from ..model.cc_attributes import GCC_C_CALL_ABI_PREFIX
from ..model.change_catalog.kinds import ChangeKind
from ..model.fact import replace_with_fact_sync
from ..model.header_lang_mode import read_as_c_beside_cxx
from ..model.header_only_definition import is_internal_free_function
from ..model.surface_facts import is_binary_exported
from ..name_classification import canonicalize_type_name
from . import export_transition as _export_transition
from .c_union_arguments import union_argument_transport_change
from .c_vla_parameters import with_equivalent_c_vla_parameters
from .call_axis_shadow import abi_of
from .callable_parameter_spellings import with_callable_alias_spellings
from .declined_comparisons import record_declined
from .deleted_argument import deleted_argument_change
from .function_signature import (
    FunctionSignature,
    FunctionSignatureIndex,
    function_signature_changes,
    function_signature_index,
)
from .i386_transport import i386_transport_change
from .implicit_member_surface import is_same_implicit_transfer
from .language_linkage import declared_linkage_changes, grade_linkage_changes
from .vector_calling_convention import vector_calling_convention_change

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.declarations import Function
    from ..model.snapshot import AbiSnapshot


_MEMBER_QUALIFIER_COMPONENTS = {
    ref + (" noexcept" if nonthrowing else ""): (ref, nonthrowing)
    for ref in ("", " &", " &&")
    for nonthrowing in (False, True)
}

_X86_64_CALL_ABIS = frozenset({"ms_abi", "sysv_abi"})


def _contextual_gcc_calling_abi(
    mangled: str,
    old: FunctionSignature,
    new: FunctionSignature,
    snapshots: tuple[AbiSnapshot, AbiSnapshot],
) -> tuple[FunctionSignature, FunctionSignature]:
    """Compare the compiler's effective ABI when both GCC parses measured it."""
    key = GCC_C_CALL_ABI_PREFIX + mangled
    left = (snapshots[0].ast_toolchain or {}).get(key)
    right = (snapshots[1].ast_toolchain or {}).get(key)
    if (
        left is None
        or right is None
        or left not in _X86_64_CALL_ABIS
        or right not in _X86_64_CALL_ABIS
        or old.contract_attributes is None
        or new.contract_attributes is None
    ):
        return old, new
    before = set(old.contract_attributes) - _X86_64_CALL_ABIS
    after = set(new.contract_attributes) - _X86_64_CALL_ABIS
    return (
        replace_with_fact_sync(old, contract_attributes=tuple(sorted((*before, left)))),
        replace_with_fact_sync(new, contract_attributes=tuple(sorted((*after, right)))),
    )


def _qualifier_difference_is_observed(
    a: str | bool, b: str | bool, left_observed: bool, right_observed: bool
) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        old = _MEMBER_QUALIFIER_COMPONENTS[a]
        new = _MEMBER_QUALIFIER_COMPONENTS[b]
        return any(
            left != right and (left or left_observed) and (right or right_observed)
            for left, right in zip(old, new, strict=True)
        )
    return bool((a or left_observed) and (b or right_observed))


def _contextual_callback_signatures(
    mangled: str,
    left: tuple[FunctionSignature, Function, AbiSnapshot],
    right: tuple[FunctionSignature, Function, AbiSnapshot],
) -> tuple[FunctionSignature, FunctionSignature]:
    old, f_old, old_snapshot = left
    new, f_new, new_snapshot = right
    old_types, new_types = old.param_types, new.param_types
    if old_types is None or new_types is None or old_types == new_types:
        return old, new
    if not (old_snapshot.from_headers or new_snapshot.from_headers):
        return old, new
    old_clang = old_snapshot.from_headers and old_snapshot.ast_producer == "clang"
    new_clang = new_snapshot.from_headers and new_snapshot.ast_producer == "clang"
    restored: list[str] | None = None
    for i, (a, b, pa, pb) in enumerate(
        zip(old_types, new_types, f_old.params, f_new.params)
    ):
        if a == b:
            continue
        spec_a: tuple[str, bool | str] | None
        spec_b: tuple[str, bool | str] | None
        if "::*" in a and "::*" in b:
            spec_a, spec_b = (
                direct_member_pointer_qualifiers(a),
                direct_member_pointer_qualifiers(b),
            )
            reason = "member function pointer qualifiers not established on one side"
        elif "(*" in a and "(*" in b and ("noexcept" in a or "noexcept" in b):
            spec_a, spec_b = (
                direct_callback_exception_spec(a),
                direct_callback_exception_spec(b),
            )
            reason = "callback exception specification not established on one side"
        else:
            continue
        if (
            spec_a is None
            or spec_b is None
            or spec_a[1] == spec_b[1]
            or canonicalize_type_name(spec_a[0]) != canonicalize_type_name(spec_b[0])
        ):
            continue
        if not _qualifier_difference_is_observed(
            spec_a[1],
            spec_b[1],
            old_clang
            or pa.callback_noexcept_observed
            or pa.resolved_callable_type is not None
            or pa.resolved_member_pointer_type is not None,
            new_clang
            or pb.callback_noexcept_observed
            or pb.resolved_callable_type is not None
            or pb.resolved_member_pointer_type is not None,
        ):
            record_declined(mangled, reason)
            if restored is None:
                restored = list(new_types)
            restored[i] = a
    return (
        (old, replace(new, param_types=tuple(restored)))
        if restored is not None
        else (old, new)
    )


def _observed_linkage(
    signature: FunctionSignature, f: Function, own: AbiSnapshot, peer: AbiSnapshot
) -> FunctionSignature:
    """*signature* without a C linkage that only the guessed language implies.

    Beside headers read as C++, ``int f();`` read as C has C linkage because of
    the guess. The library's own export of the plain name confirms it; without
    one the linkage is unknown.
    """
    if (
        not signature.is_extern_c
        or is_binary_exported(f)
        or not read_as_c_beside_cxx(own.ast_toolchain, peer.ast_toolchain)
    ):
        return signature
    return replace(signature, is_extern_c=None)


def compare_function_pair(
    mangled: str,
    f_old: Function,
    f_new: Function,
    *,
    params_unconfirmed: bool = False,
    is_llp64: bool = False,
    signatures: tuple[FunctionSignatureIndex, FunctionSignatureIndex] | None = None,
    snapshots: tuple[AbiSnapshot, AbiSnapshot] | None = None,
) -> list[Change]:
    """Compare the matched declarations through their IR views when available.

    A one-off comparison projects each signature from its declaration.
    Export-table-only declarations have no comparable signature.
    """
    if _export_transition.requires_export_only_comparison(f_old, f_new):
        return _export_transition.check_function(mangled, f_old, f_new)
    if signatures is None:
        signatures = (
            function_signature_index(None, [f_old]),
            function_signature_index(None, [f_new]),
        )
    old = signatures[0].signature_for(f_old)
    new = signatures[1].signature_for(f_new)
    if (old.param_types, old.param_kinds) != (
        new.param_types,
        new.param_kinds,
    ) and is_same_implicit_transfer(mangled, f_old, f_new):
        new = replace(new, param_types=old.param_types, param_kinds=old.param_kinds)
    if snapshots is not None:
        old = _observed_linkage(old, f_old, *snapshots)
        new = _observed_linkage(new, f_new, *reversed(snapshots))
        old, new = _contextual_gcc_calling_abi(mangled, old, new, snapshots)
        if snapshots[0].from_headers or snapshots[1].from_headers:
            old, new = with_callable_alias_spellings(mangled, old, new, f_old, f_new)
        old, new = _contextual_callback_signatures(
            mangled, (old, f_old, snapshots[0]), (new, f_new, snapshots[1])
        )
        if (
            old.param_types != new.param_types
            and snapshots[0].language_profile == snapshots[1].language_profile == "c"
            and abi_of(snapshots[0]) == abi_of(snapshots[1]) == SYSV_AMD64
        ):
            new = with_equivalent_c_vla_parameters(old, new, f_old, f_new)
    changes = function_signature_changes(
        mangled,
        f_old.name,
        old,
        new,
        entity_id=f_old.entity_id or f_new.entity_id,
        params_unconfirmed=params_unconfirmed,
        is_llp64=is_llp64,
        old_declaration=(f_old, snapshots[0] if snapshots is not None else None),
    )
    if snapshots is not None:
        change = (
            vector_calling_convention_change(mangled, f_old, f_new, *snapshots)
            or union_argument_transport_change(mangled, f_old, f_new, *snapshots)
            or deleted_argument_change(mangled, f_old, f_new, *snapshots)
        )
        if (
            change is None
            and snapshots[0].elf is not None
            and snapshots[0].elf.machine == "EM_386"
        ):
            if not any(
                c.kind == ChangeKind.CALLING_CONVENTION_CHANGED for c in changes
            ):
                change = i386_transport_change(mangled, f_old, f_new, *snapshots)
        if change is not None:
            changes.append(change)
        changes.extend(declared_linkage_changes(mangled, f_old, f_new))
    if any(c.kind == ChangeKind.FUNC_LANGUAGE_LINKAGE_CHANGED for c in changes) and (
        is_internal_free_function(f_old) or is_internal_free_function(f_new)
    ):
        # Language linkage names an external symbol; this side has none.
        changes = [
            c for c in changes if c.kind != ChangeKind.FUNC_LANGUAGE_LINKAGE_CHANGED
        ]
    changes.extend(_export_transition.check_function(mangled, f_old, f_new))
    if snapshots is not None:
        changes = grade_linkage_changes(changes, f_old, f_new, snapshots)
    return _export_transition.regrade_unexported_params(changes, f_old, f_new)
