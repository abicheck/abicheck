# SPDX-License-Identifier: Apache-2.0
"""Check the Lean schedule and both frozen old-client sequences for C++."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.cxx_abi_scope import OBLIGATIONS
from abiforge.model.sysv_cxx_casts import EXPORTED, HIDDEN, MODES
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
    CATCH_MODES,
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
from abiforge.model.sysv_cxx_member_pointers import WITNESSES as MEMBER_POINTERS
from abiforge.model.sysv_cxx_member_transport import WITNESSES as MEMBER_TRANSPORT
from abiforge.model.sysv_cxx_method_vcall import WITNESS as METHOD_VCALL
from abiforge.model.sysv_cxx_mixed_bases import WITNESSES as MIXED_BASES
from abiforge.model.sysv_cxx_nested_calls import WITNESSES as NESTED_CALLS
from abiforge.model.sysv_cxx_nested_padding import WITNESSES as NESTED_PADDING
from abiforge.model.sysv_cxx_permutations import (
    EMPTY_BASE_FAMILY,
    EMPTY_BASE_GEOMETRY,
    FAMILIES,
    ORDERS,
    POSITIONS,
    SELECTORS,
    VALUES,
)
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
from abiforge.model.sysv_cxx_virtual_membership import WITNESSES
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
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_permutations import replay


def test_cxx_three_position_schedule_matches_lean() -> None:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_permutations.csv"
    with path.open() as f:
        entries = list(csv.reader(f))
    expected = [
        ("".join(map(str, p)), "".join(str(p[i]) for i in SELECTORS)) for p in ORDERS
    ]
    assert [tuple(row) for row in entries] == expected
    assert len({sample for _, sample in expected}) == 6


def _empty_base_schedule() -> dict[str, tuple[int, ...]]:
    path = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_empty_base_addresses.csv"
    )
    with path.open() as stream:
        return {name: tuple(map(int, values)) for name, *values in csv.reader(stream)}


def test_cxx_empty_base_geometry_and_schedule_match_lean() -> None:
    assert _empty_base_schedule() == {
        "".join(map(str, order)): (
            *(order[i] for i in SELECTORS),
            *EMPTY_BASE_GEOMETRY,
            *(order.index(base) * 8 for base in POSITIONS),
        )
        for order in ORDERS
    }


def test_vtt_lifetime_basis_preserves_ordered_diagnostics() -> None:
    fixtures = Path(__file__).parents[1] / "formal/fixtures"
    with (fixtures / "sysv_cxx_vtt_lifetime.csv").open() as full:
        rows = {tuple(row) for row in csv.reader(full)}
    with (fixtures / "sysv_cxx_vtt_lifetime_basis.csv").open() as compact:
        basis = [tuple(row) for row in csv.reader(compact)]
    assert len(rows) == 16
    assert len(basis) == len({row[2:4] for row in basis}) == 9
    assert set(basis) <= rows
    assert {row[2:4] for row in basis} == {row[2:4] for row in rows}


def test_cxx_obligations_own_the_evidence_floor() -> None:
    path = Path(__file__).parents[1] / "formal/fixtures/c_abi_evidence_floor.csv"
    with path.open() as f:
        floor = dict(csv.reader(f))
    registered = [
        name for obligation in OBLIGATIONS.values() for name in obligation.witnesses
    ]
    assert sorted(registered) == sorted(
        (
            "cxx-declaration",
            *FAMILIES,
            *WITNESSES,
            *INDIRECT_MEMBERSHIP,
            *MODES,
            *EXCEPTION_WITNESSES,
            *CATCH_MODES,
            DIAMOND_ACCESS_CATCH,
            DIAMOND_CATCH,
            DIAMOND_JOINT_CATCH,
            DIAMOND_PRIVATE_CATCH,
            DIAMOND_RANKED_JOINT_CATCH,
            DIAMOND_OUTER_ACCESS_CATCH,
            DIAMOND_FULL_RUNTIME_CATCH,
            *MEMBER_POINTERS,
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
            *DELETED_MOVES,
            *EXPORT_WITNESSES,
            *HIDDEN_WITNESSES,
            *SECONDARY_DESTRUCTOR_EXPORTS,
            *SECONDARY_DESTRUCTOR_HIDDEN,
            *VIRTUAL_DESTRUCTOR_EXPORTS,
            *VIRTUAL_DESTRUCTOR_HIDDEN,
            METHOD_VCALL,
            *COVARIANT_RETURNS,
            COVARIANT_VBASE,
            COVARIANT_RECEIVER,
            LOCAL_COVARIANT_RECEIVER,
            LOCAL_COVARIANT_RESULT,
            LOCAL_RESULT_RTTI,
            LOCAL_BASE_RTTI,
            LOCAL_LEAF_RTTI,
            LOCAL_NONLEAF_RTTI,
            LOCAL_TABLE_RTTI,
            UNANCHORED_RESULT,
            UNNAMED_THUNK,
            VIRTUAL_DIAMOND_DISPATCH,
            NAMED_VTT_DISPATCH,
            STRIPPED_VTT_DISPATCH,
            NAMED_VTT_LIFETIME,
            STRIPPED_VTT_LIFETIME,
            EXPORTED_NESTED_VTT,
            LOCAL_NESTED_VTT,
            *ELF_VERSIONS,
            *ELF_STORAGE,
            *TLS_LIFECYCLE,
            *TLS_HOOK,
            *TLS_HOOK_VERSIONS,
            *TLS_WEAK_NEED,
            *TLS_INTERPOSITION,
            *TLS_NAMESPACES,
            *TLS_DLOPEN,
            *TLS_DLCLOSE,
            *TLS_NAMESPACE_CLOSE,
            *TLS_TWO_WORKERS,
            *UNIQUE_STATIC,
            *GUARD_ABORT_WAITER,
            *GUARD_CONCURRENT_PLT,
            *GUARD_CONTENTION,
            *GUARD_LAZY_PLT,
            *GUARD_TRANSITIVE_NEED,
            *GUARD_WEAK_NEED,
            *GUARD_UNVERSIONED_NEED,
            *GUARD_VERSIONED_PLT,
            *GUARD_LOAD_TIMING,
            *GUARD_MIXED_SCOPE,
            *GUARD_MULTIPLE_WAITERS,
            *GUARD_NEEDED_VERSION,
            *GUARD_REENTRY,
            *GUARD_RETRY,
            *GUARD_SHARING,
            *GUARD_THIRD_SCOPE,
            *GUARD_WEAK_SCOPE,
            *UNIQUE_RETENTION,
            *TLS_TEARDOWN_ORDER,
            *TLS_REENTRANT,
        )
    )
    overrides = {
        "virtual-base-offsets": "L0",
        EXPORTED: "L0",
        EXPORTED_CATCH: "L0",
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
        **dict.fromkeys(
            (HIDDEN, *EXCEPTION_WITNESSES, *MEMBER_POINTERS[1:]), "frozen-client"
        ),
    }
    assert all(floor[name] == overrides.get(name, "L2") for name in registered)
    assert all(obligation.pending for obligation in OBLIGATIONS.values())


@pytest.mark.integration
@pytest.mark.parametrize(
    ("family", "compiler"),
    [*((family, "g++") for family in FAMILIES), (EMPTY_BASE_FAMILY, "clang++")],
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_cxx_permutation_replay(tmp_path: Path, family: str, compiler: str) -> None:
    if not which(compiler):
        pytest.skip(f"requires {compiler}")
    report = replay(tmp_path / family, family, compiler=compiler)
    (tmp_path / f"layout-{family}-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    assert len(report["rows"]) == 6
    for label, row in report["rows"].items():
        assert row["reference"] == row["decoded"]
        assert row["other_branch"] == (
            VALUES if family == "virtual-diamond-offsets" else None
        )
        binary_break = family == "virtual-base-offsets" and label != "".join(
            map(str, POSITIONS)
        )
        assert row["l0"] == ("BREAKING" if binary_break else "UNCONFIRMED")
        if label == "".join(map(str, POSITIONS)):
            assert row["l2"] == "NO_CHANGE"
        else:
            assert row["l2"] == "BREAKING"
    if family == EMPTY_BASE_FAMILY:
        assert report["geometry"] == EMPTY_BASE_GEOMETRY
        for label, row in report["rows"].items():
            assert (
                *(VALUES.index(value) for value in row["selected"]),
                *report["geometry"],
                *row["base_offsets_bits"],
            ) == _empty_base_schedule()[label]
        keys = {
            tuple(change["description"] for change in row["diagnostics"])
            for row in report["rows"].values()
        }
        assert len(keys) == 6
