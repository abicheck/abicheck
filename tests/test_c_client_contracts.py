# SPDX-License-Identifier: Apache-2.0
"""Check hidden behavioral promises with a frozen SysV client and source replay."""

from __future__ import annotations

import csv
import platform
import shutil
from pathlib import Path

import pytest

from abiforge.model.sysv_aggregate_classification import (
    PACKED_WITNESS,
    RETURN_WITNESS,
    UNION_WITNESS,
)
from abiforge.model.sysv_bit_field_transport import (
    NESTED_WITNESS as NESTED_BIT_FIELDS,
    PACKED_WITNESS as PACKED_BIT_FIELDS,
    WITNESS as BIT_FIELD_WITNESS,
)
from abiforge.model.sysv_cxx_casts import DECLARED, EXPORTED, HIDDEN
from abiforge.model.sysv_cxx_covariant_returns import WITNESSES as COVARIANT_RETURNS
from abiforge.model.sysv_cxx_covariant_vbase import (
    LOCAL_BASE_RTTI_WITNESS as LOCAL_BASE_RTTI,
    LOCAL_LEAF_RTTI_WITNESS as LOCAL_LEAF_RTTI,
    LOCAL_NONLEAF_RTTI_WITNESS as LOCAL_NONLEAF_RTTI,
    LOCAL_RECEIVER_WITNESS as LOCAL_COVARIANT_RECEIVER,
    LOCAL_RESULT_RTTI_WITNESS as LOCAL_RESULT_RTTI,
    LOCAL_RESULT_WITNESS as LOCAL_COVARIANT_RESULT,
    LOCAL_TABLE_RTTI_WITNESS as LOCAL_TABLE_RTTI,
    RECEIVER_WITNESS as COVARIANT_RECEIVER,
    UNANCHORED_RESULT_WITNESS as UNANCHORED_RESULT,
    UNNAMED_THUNK_WITNESS as UNNAMED_THUNK,
    WITNESS as COVARIANT_VBASE,
)
from abiforge.model.sysv_cxx_deleted_moves import WITNESSES as DELETED_MOVES
from abiforge.model.sysv_cxx_destructors import EXPORT_WITNESSES, HIDDEN_WITNESSES
from abiforge.model.sysv_cxx_elf_versions import WITNESSES as ELF_VERSIONS
from abiforge.model.sysv_cxx_empty_members import WITNESSES as EMPTY_MEMBERS
from abiforge.model.sysv_cxx_exceptions import (
    DECLARED_CATCH,
    DIAMOND_ACCESS_CATCH,
    DIAMOND_CATCH,
    DIAMOND_FULL_RUNTIME_CATCH,
    DIAMOND_JOINT_CATCH,
    DIAMOND_OUTER_ACCESS_CATCH,
    DIAMOND_PRIVATE_CATCH,
    DIAMOND_RANKED_JOINT_CATCH,
    EXPORTED_CATCH,
    WITNESSES as EXCEPTION_WITNESSES,
)
from abiforge.model.sysv_cxx_guard_abort_waiter import WITNESSES as GUARD_ABORT_WAITER
from abiforge.model.sysv_cxx_guard_concurrent_plt import (
    WITNESSES as GUARD_CONCURRENT_PLT,
)
from abiforge.model.sysv_cxx_guard_contention import WITNESSES as GUARD_CONTENTION
from abiforge.model.sysv_cxx_guard_lazy_plt import WITNESSES as GUARD_LAZY_PLT
from abiforge.model.sysv_cxx_guard_load_timing import WITNESSES as GUARD_LOAD_TIMING
from abiforge.model.sysv_cxx_guard_mixed_scope import WITNESSES as GUARD_MIXED_SCOPE
from abiforge.model.sysv_cxx_guard_multiple_waiters import (
    WITNESSES as GUARD_MULTIPLE_WAITERS,
)
from abiforge.model.sysv_cxx_guard_needed_version import (
    WITNESSES as GUARD_NEEDED_VERSION,
)
from abiforge.model.sysv_cxx_guard_reentry import WITNESSES as GUARD_REENTRY
from abiforge.model.sysv_cxx_guard_retry import WITNESSES as GUARD_RETRY
from abiforge.model.sysv_cxx_guard_sharing import WITNESSES as GUARD_SHARING
from abiforge.model.sysv_cxx_guard_third_scope import WITNESSES as GUARD_THIRD_SCOPE
from abiforge.model.sysv_cxx_guard_transitive_need import (
    WITNESSES as GUARD_TRANSITIVE_NEED,
)
from abiforge.model.sysv_cxx_guard_unversioned_need import (
    WITNESSES as GUARD_UNVERSIONED_NEED,
)
from abiforge.model.sysv_cxx_guard_versioned_plt import WITNESSES as GUARD_VERSIONED_PLT
from abiforge.model.sysv_cxx_guard_weak_need import WITNESSES as GUARD_WEAK_NEED
from abiforge.model.sysv_cxx_guard_weak_scope import WITNESSES as GUARD_WEAK_SCOPE
from abiforge.model.sysv_cxx_indirect_membership import WITNESSES as INDIRECT_MEMBERSHIP
from abiforge.model.sysv_cxx_invisible_call import WITNESS as INVISIBLE_CALL
from abiforge.model.sysv_cxx_member_pointers import WITNESSES as MEMBER_POINTERS
from abiforge.model.sysv_cxx_member_transport import WITNESSES as MEMBER_TRANSPORT
from abiforge.model.sysv_cxx_method_vcall import WITNESS as METHOD_VCALL
from abiforge.model.sysv_cxx_mixed_bases import WITNESSES as MIXED_BASES
from abiforge.model.sysv_cxx_nested_calls import WITNESSES as NESTED_CALLS
from abiforge.model.sysv_cxx_nested_padding import WITNESSES as NESTED_PADDING
from abiforge.model.sysv_cxx_permutations import FAMILIES as CXX_PERMUTATION_FAMILIES
from abiforge.model.sysv_cxx_secondary_destructors import (
    EXPORT_WITNESSES as SECONDARY_DESTRUCTOR_EXPORTS,
    HIDDEN_WITNESSES as SECONDARY_DESTRUCTOR_HIDDEN,
    VIRTUAL_EXPORT_WITNESSES as VIRTUAL_DESTRUCTOR_EXPORTS,
    VIRTUAL_HIDDEN_WITNESSES as VIRTUAL_DESTRUCTOR_HIDDEN,
)
from abiforge.model.sysv_cxx_special_calls import WITNESSES as SPECIAL_CALLS
from abiforge.model.sysv_cxx_tail_padding import WITNESSES as TAIL_PADDING
from abiforge.model.sysv_cxx_tls_dlclose import WITNESSES as TLS_DLCLOSE
from abiforge.model.sysv_cxx_tls_hook import WITNESSES as TLS_HOOK
from abiforge.model.sysv_cxx_tls_hook_versions import WITNESSES as TLS_HOOK_VERSIONS
from abiforge.model.sysv_cxx_tls_lifecycle import WITNESSES as TLS_LIFECYCLE
from abiforge.model.sysv_cxx_tls_namespace_close import WITNESSES as TLS_NAMESPACE_CLOSE
from abiforge.model.sysv_cxx_tls_reentrant import WITNESSES as TLS_REENTRANT
from abiforge.model.sysv_cxx_tls_teardown_order import WITNESSES as TLS_TEARDOWN_ORDER
from abiforge.model.sysv_cxx_tls_two_workers import WITNESSES as TLS_TWO_WORKERS
from abiforge.model.sysv_cxx_tls_weak_need import WITNESSES as TLS_WEAK_NEED
from abiforge.model.sysv_cxx_unique_retention import WITNESSES as UNIQUE_RETENTION
from abiforge.model.sysv_cxx_unique_static import WITNESSES as UNIQUE_STATIC
from abiforge.model.sysv_cxx_vector512 import (
    ARGUMENT_WITNESS as VECTOR512_ARGUMENT,
    MIXED_ROLLBACK_WITNESS as VECTOR512_MIXED_ROLLBACK,
    MIXED_WIDTH_WITNESS as VECTOR512_MIXED_WIDTH,
    PAIR_WITNESS as VECTOR512_PAIR,
    RETURN_WITNESS as VECTOR512_RETURN,
    SRET_ROLLBACK_WITNESS as VECTOR512_SRET_ROLLBACK,
    TU_ARGUMENT_WITNESS as VECTOR512_TU_ARGUMENT,
    TU_RETURN_WITNESS as VECTOR512_TU_RETURN,
    XMM_PRESSURE_WITNESS as VECTOR512_XMM_PRESSURE,
    YMM_PRESSURE_WITNESS as VECTOR512_YMM_PRESSURE,
)
from abiforge.model.sysv_cxx_vector_prefix import (
    DESTRUCTOR_WITNESS as VECTOR_DESTRUCTOR,
    WITNESS as VECTOR_PREFIX,
)
from abiforge.model.sysv_cxx_vector_sret import WITNESS as VECTOR_SRET
from abiforge.model.sysv_cxx_vector_target_return import (
    ARGUMENT_WITNESS as VECTOR_LOCAL_ARGUMENT,
    LAST_PAIR_WITNESS as VECTOR_LOCAL_LAST_PAIR,
    MIXED_ROLLBACK_WITNESS as VECTOR_LOCAL_MIXED_ROLLBACK,
    PAIR_WITNESS as VECTOR_LOCAL_PAIR,
    PARTIAL_STACK_WITNESS as VECTOR_LOCAL_PARTIAL_STACK,
    SRET_ROLLBACK_WITNESS as VECTOR_LOCAL_SRET_ROLLBACK,
    WITNESS as VECTOR_LOCAL_TARGET,
)
from abiforge.model.sysv_cxx_virtual_diamond import WITNESS as VIRTUAL_DIAMOND_DISPATCH
from abiforge.model.sysv_cxx_virtual_membership import (
    WITNESSES as CXX_MEMBERSHIP_WITNESSES,
)
from abiforge.model.sysv_cxx_vtt_dispatch import (
    NAMED_WITNESS as NAMED_VTT_DISPATCH,
    STRIPPED_WITNESS as STRIPPED_VTT_DISPATCH,
)
from abiforge.model.sysv_cxx_vtt_lifetime import (
    NAMED_WITNESS as NAMED_VTT_LIFETIME,
    STRIPPED_WITNESS as STRIPPED_VTT_LIFETIME,
)
from abiforge.model.sysv_cxx_vtt_nested import (
    EXPORTED_WITNESS as EXPORTED_NESTED_VTT,
    LOCAL_WITNESS as LOCAL_NESTED_VTT,
)
from abiforge.model.sysv_cxx_wide_vector import WITNESSES as WIDE_VECTORS
from abiforge.model.sysv_elf_storage import WITNESSES as ELF_STORAGE
from abiforge.model.sysv_elf_tls_dlopen import WITNESSES as TLS_DLOPEN
from abiforge.model.sysv_elf_tls_interposition import WITNESSES as TLS_INTERPOSITION
from abiforge.model.sysv_elf_tls_namespaces import WITNESSES as TLS_NAMESPACES
from abiforge.model.sysv_variadic_cursor import WITNESS as VARIADIC_CURSOR
from abiforge.model.sysv_vector_stack import WITNESS as VECTOR_STACK
from abiforge.model.sysv_x87_transport import WITNESS as X87_TRANSPORT
from abiforge.run.c_client_contracts import (
    FAMILIES,
    replay_declared_export,
    replay_family,
)
from abiforge.run.c_contract_evidence import EXTENDED_VARIADIC_SHAPES
from abiforge.run.sysv_aligned_results import WITNESS as ALIGNED_HIDDEN_RESULT
from abiforge.run.sysv_flexible_callbacks import WITNESS as FLEXIBLE_CALLBACKS
from abiforge.run.sysv_flexible_rows import WITNESS as FLEXIBLE_ROWS
from abiforge.run.sysv_overaligned_records import WITNESS as OVERALIGNED_STACK
from abiforge.run.sysv_signed_bit_fields import WITNESS as SIGNED_BIT_FIELDS
from abiforge.run.sysv_union_bit_fields import (
    BARRIER_WITNESS as UNION_ZERO_BIT_FIELDS,
    NAMED_WITNESS as UNION_NAMED_BIT_FIELDS,
)
from abiforge.run.sysv_unnamed_bit_fields import WITNESS as UNNAMED_BIT_FIELDS


def test_lean_evidence_floor_names_match_runtime_witnesses() -> None:
    fixture = Path(__file__).parents[1] / "formal/fixtures/c_abi_evidence_floor.csv"
    with fixture.open() as stream:
        rows = dict(csv.reader(stream))
    assert rows == {
        "c-declaration": "L2",
        "sysv-named-call-allocation-composition": "L2",
        "sysv-recursive-aggregate-classification": "L2",
        PACKED_WITNESS: "L2",
        RETURN_WITNESS: "L2",
        X87_TRANSPORT: "L2",
        VARIADIC_CURSOR: "L2",
        VECTOR_STACK: "L2",
        OVERALIGNED_STACK: "L2",
        ALIGNED_HIDDEN_RESULT: "L2",
        FLEXIBLE_ROWS: "L2",
        FLEXIBLE_CALLBACKS: "L2",
        INVISIBLE_CALL: "L2",
        UNION_WITNESS: "L2",
        BIT_FIELD_WITNESS: "L2",
        NESTED_BIT_FIELDS: "L2",
        PACKED_BIT_FIELDS: "L2",
        UNNAMED_BIT_FIELDS: "frozen-client",
        SIGNED_BIT_FIELDS: "L2",
        UNION_NAMED_BIT_FIELDS: "L2",
        UNION_ZERO_BIT_FIELDS: "frozen-client",
        "cxx-declaration": "L2",
        DECLARED: "L2",
        EXPORTED: "L0",
        EXPORTED_CATCH: "L0",
        DECLARED_CATCH: "L2",
        DIAMOND_ACCESS_CATCH: "L2",
        DIAMOND_CATCH: "L2",
        DIAMOND_JOINT_CATCH: "L2",
        DIAMOND_PRIVATE_CATCH: "L2",
        DIAMOND_RANKED_JOINT_CATCH: "L2",
        DIAMOND_OUTER_ACCESS_CATCH: "L2",
        DIAMOND_FULL_RUNTIME_CATCH: "L2",
        MEMBER_POINTERS[0]: "L2",
        DELETED_MOVES[0]: "L2",
        DELETED_MOVES[1]: "frozen-client",
        **dict.fromkeys(EXPORT_WITNESSES, "L0"),
        **dict.fromkeys(SECONDARY_DESTRUCTOR_EXPORTS, "L0"),
        **dict.fromkeys(VIRTUAL_DESTRUCTOR_EXPORTS, "L0"),
        NAMED_VTT_DISPATCH: "L0",
        STRIPPED_VTT_DISPATCH: "frozen-client",
        NAMED_VTT_LIFETIME: "L0",
        STRIPPED_VTT_LIFETIME: "frozen-client",
        EXPORTED_NESTED_VTT: "L0",
        LOCAL_NESTED_VTT: "frozen-client",
        **dict.fromkeys(ELF_VERSIONS, "L0"),
        **dict.fromkeys(ELF_STORAGE[:2], "L0"),
        **dict.fromkeys(TLS_LIFECYCLE, "frozen-client"),
        TLS_HOOK[0]: "L0",
        TLS_HOOK[1]: "frozen-client",
        **dict.fromkeys(TLS_HOOK_VERSIONS, "L0"),
        TLS_WEAK_NEED[0]: "L0",
        TLS_WEAK_NEED[1]: "frozen-client",
        **dict.fromkeys(TLS_INTERPOSITION, "L0"),
        **dict.fromkeys(TLS_NAMESPACES, "frozen-client"),
        **dict.fromkeys(TLS_DLOPEN, "frozen-client"),
        TLS_DLCLOSE[0]: "frozen-client",
        **dict.fromkeys(TLS_NAMESPACE_CLOSE, "frozen-client"),
        **dict.fromkeys(TLS_TWO_WORKERS, "frozen-client"),
        TLS_DLCLOSE[1]: "L0",
        UNIQUE_STATIC[0]: "L0",
        UNIQUE_STATIC[1]: "frozen-client",
        **dict.fromkeys(GUARD_ABORT_WAITER, "frozen-client"),
        **dict.fromkeys(GUARD_CONCURRENT_PLT, "frozen-client"),
        **dict.fromkeys(GUARD_CONTENTION, "frozen-client"),
        **dict.fromkeys(GUARD_LAZY_PLT, "frozen-client"),
        **dict.fromkeys(GUARD_TRANSITIVE_NEED, "frozen-client"),
        GUARD_WEAK_NEED[0]: "L0",
        GUARD_WEAK_NEED[1]: "frozen-client",
        **dict.fromkeys(GUARD_UNVERSIONED_NEED, "frozen-client"),
        **dict.fromkeys(GUARD_VERSIONED_PLT, "frozen-client"),
        **dict.fromkeys(GUARD_LOAD_TIMING, "frozen-client"),
        **dict.fromkeys(GUARD_MIXED_SCOPE, "frozen-client"),
        **dict.fromkeys(GUARD_MULTIPLE_WAITERS, "frozen-client"),
        GUARD_NEEDED_VERSION[0]: "L0",
        GUARD_NEEDED_VERSION[1]: "frozen-client",
        **dict.fromkeys(GUARD_REENTRY, "frozen-client"),
        **dict.fromkeys(GUARD_RETRY, "frozen-client"),
        GUARD_SHARING[0]: "L0",
        GUARD_SHARING[1]: "frozen-client",
        GUARD_WEAK_SCOPE[0]: "L0",
        **dict.fromkeys(GUARD_THIRD_SCOPE, "frozen-client"),
        GUARD_WEAK_SCOPE[1]: "frozen-client",
        **dict.fromkeys(UNIQUE_RETENTION, "frozen-client"),
        **dict.fromkeys(TLS_TEARDOWN_ORDER, "frozen-client"),
        **dict.fromkeys(TLS_REENTRANT, "frozen-client"),
        ELF_STORAGE[2]: "L2",
        **dict.fromkeys(HIDDEN_WITNESSES, "frozen-client"),
        **dict.fromkeys(SECONDARY_DESTRUCTOR_HIDDEN, "frozen-client"),
        **dict.fromkeys(VIRTUAL_DESTRUCTOR_HIDDEN, "frozen-client"),
        METHOD_VCALL: "frozen-client",
        COVARIANT_VBASE: "frozen-client",
        COVARIANT_RECEIVER: "frozen-client",
        LOCAL_COVARIANT_RECEIVER: "frozen-client",
        LOCAL_COVARIANT_RESULT: "frozen-client",
        LOCAL_RESULT_RTTI: "frozen-client",
        LOCAL_BASE_RTTI: "frozen-client",
        LOCAL_LEAF_RTTI: "frozen-client",
        LOCAL_NONLEAF_RTTI: "frozen-client",
        LOCAL_TABLE_RTTI: "frozen-client",
        UNANCHORED_RESULT: "frozen-client",
        UNNAMED_THUNK: "frozen-client",
        HIDDEN: "frozen-client",
        "virtual-base-offsets": "L0",
        **dict.fromkeys(
            (
                *(
                    family
                    for family in CXX_PERMUTATION_FAMILIES
                    if family != "virtual-base-offsets"
                ),
                *CXX_MEMBERSHIP_WITNESSES,
                *INDIRECT_MEMBERSHIP,
                *MEMBER_TRANSPORT,
                *NESTED_CALLS,
                *SPECIAL_CALLS,
                *WIDE_VECTORS,
                VECTOR_PREFIX,
                VECTOR_DESTRUCTOR,
                VECTOR_SRET,
                VECTOR_LOCAL_ARGUMENT,
                VECTOR_LOCAL_LAST_PAIR,
                VECTOR_LOCAL_MIXED_ROLLBACK,
                VECTOR_LOCAL_PARTIAL_STACK,
                VECTOR_LOCAL_PAIR,
                VECTOR512_ARGUMENT,
                VECTOR512_MIXED_ROLLBACK,
                VECTOR512_RETURN,
                VECTOR512_PAIR,
                VECTOR512_MIXED_WIDTH,
                VECTOR512_TU_ARGUMENT,
                VECTOR512_TU_RETURN,
                VECTOR512_SRET_ROLLBACK,
                VECTOR512_XMM_PRESSURE,
                VECTOR512_YMM_PRESSURE,
                VECTOR_LOCAL_SRET_ROLLBACK,
                VECTOR_LOCAL_TARGET,
                *TAIL_PADDING,
                *EMPTY_MEMBERS,
                *MIXED_BASES,
                *NESTED_PADDING,
                *COVARIANT_RETURNS,
                VIRTUAL_DIAMOND_DISPATCH,
            ),
            "L2",
        ),
        **{shape: "L4" for shape in EXTENDED_VARIADIC_SHAPES},
        **dict.fromkeys(FAMILIES, "L4"),
        **dict.fromkeys((*EXCEPTION_WITNESSES, *MEMBER_POINTERS[1:]), "frozen-client"),
    }


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine(), platform.libc_ver()[0])
    != ("Linux", "x86_64", "glibc")
    or not all(shutil.which(t) for t in ("gcc", "clang", "clang++", "nm", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
@pytest.mark.parametrize("family", FAMILIES)
def test_frozen_c_clients_distinguish_hidden_contracts(
    tmp_path: Path, family: str
) -> None:
    rows = replay_family(tmp_path / family, family)["versions"]
    assert rows["control"] == {
        "old_client_exits": [17, 17],
        "L2": "NO_CHANGE",
        "L4+L5": "NO_CHANGE",
        "L4_findings": [],
        **({"repeat_open_exit": 17} if family == "lifecycle" else {}),
    }
    hidden = rows["hidden"]
    assert hidden["old_client_exits"] == [17, 29]
    assert hidden["L2"] == "NO_CHANGE"
    assert hidden["L4+L5"] == "COMPATIBLE_WITH_RISK"
    if family == "lifecycle":
        assert hidden["repeat_open_exit"] == 29
        assert hidden["L4_findings"] == [
            (
                "source_scalar_history_return_changed",
                "entry",
                "parameter[0] history (1, 1, 0)",
                "argument[1]",
                "29",
            )
        ]
    else:
        [(kind, symbol, guard, before, after)] = hidden["L4_findings"]
        assert (kind, symbol, guard) == (
            "source_parameter_effect_changed",
            "entry",
            "parameter[0] == 1",
        )
        assert before != after


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine(), platform.libc_ver()[0])
    != ("Linux", "x86_64", "glibc")
    or not all(shutil.which(t) for t in ("gcc", "g++", "clang")),
    reason="requires glibc SysV AMD64, GCC and Clang",
)
@pytest.mark.parametrize("cpp", [False, True])
def test_declared_layout_change_needs_l2(tmp_path: Path, cpp: bool) -> None:
    rows = replay_declared_export(tmp_path / "pair", cpp=cpp)
    assert rows == {
        "control": {
            "L0": "UNCONFIRMED",
            "L2": "NO_CHANGE",
            "old_client_exits": [17, 17],
        },
        "new": {"L0": "UNCONFIRMED", "L2": "BREAKING", "old_client_exits": [17, 29]},
    }
