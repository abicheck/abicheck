# SPDX-License-Identifier: Apache-2.0
"""Auditable SysV AMD64 scope for Itanium C++ and its ELF contracts."""

from __future__ import annotations

from dataclasses import dataclass

from abiforge.model.sysv_cxx_casts import MODES as RTTI_CASTS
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
from abiforge.model.sysv_cxx_permutations import EMPTY_BASE_FAMILY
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

ITANIUM_CXX_ABI = "https://itanium-cxx-abi.github.io/cxx-abi/abi.html"
AMD64_PSABI = "https://gitlab.com/x86-psABIs/x86-64-ABI"


@dataclass(frozen=True, slots=True)
class Obligation:
    section: str
    witnesses: tuple[str, ...]
    pending: tuple[str, ...]


OBLIGATIONS = {
    "elf-thread-storage": Obligation(
        "AMD64 psABI, Thread-Local Storage and ELF symbol table",
        (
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
            *TLS_TEARDOWN_ORDER,
            *TLS_REENTRANT,
        ),
        (
            "competing versioned TLS hook providers, promotion, and unloading with multiple workers across dlmopen namespaces",
            "TLS teardown with multiple objects per DSO or more than two DSOs",
            "nested TLS registrations across DSOs and concurrent dlclose calls",
        ),
    ),
    "data-and-base-layout": Obligation(
        "2.2–2.4 Data layout",
        (
            "cxx-declaration",
            "base-offsets",
            EMPTY_BASE_FAMILY,
            *TAIL_PADDING,
            *EMPTY_MEMBERS,
            *MIXED_BASES,
            *NESTED_PADDING,
            "virtual-base-offsets",
            "virtual-diamond-offsets",
            "virtual-base-insertion",
            "virtual-base-removal",
            *INDIRECT_MEMBERSHIP,
        ),
        (
            "virtual-base membership changes in deeper or mixed direct and indirect hierarchies",
            "mixed empty and nonempty placement across more than two direct bases",
            "tail padding in virtual bases, deeper hierarchies and repeated overlapping nonempty members",
        ),
    ),
    "virtual-dispatch": Obligation(
        "2.5 Virtual table layout, 3.2 Virtual function calling conventions",
        (
            "virtual-slots",
            VIRTUAL_DIAMOND_DISPATCH,
            NAMED_VTT_DISPATCH,
            STRIPPED_VTT_DISPATCH,
            NAMED_VTT_LIFETIME,
            STRIPPED_VTT_LIFETIME,
            EXPORTED_NESTED_VTT,
            LOCAL_NESTED_VTT,
            *EXPORT_WITNESSES,
            *SECONDARY_DESTRUCTOR_EXPORTS,
            *VIRTUAL_DESTRUCTOR_EXPORTS,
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
        ),
        (
            "diamond dispatch with changes to the inheritance graph or overriding declarations",
            "construction tables in larger hierarchies beyond the bounded diamond and nested sub-VTT fixtures",
            "covariant return thunks involving deeper virtual or mixed inheritance",
            "vcall offset changes and destructor entries in construction vtables",
            "hidden ordinary thunks, covariant receiver and result lookups outside the anchored secondary-slot and direct-virtual-base cases",
        ),
    ),
    "member-pointers": Obligation(
        "2.3 Member pointers",
        (*MEMBER_POINTERS, *MEMBER_TRANSPORT),
        (
            "inverse conversions and interactions with additional inheritance levels",
            "mixed register classes, owner and qualifier changes, and nested member-pointer storage",
        ),
    ),
    "type-identity": Obligation(
        "2.9 Run-Time Type Information, 5.1 External names",
        (*RTTI_CASTS, *ELF_VERSIONS),
        (
            "dynamic casts through ambiguous or virtual bases",
            "type_info identity across DSOs",
            "other mangling changes, weak and dependency-level symbol-version bindings",
        ),
    ),
    "object-passing-and-lifetime": Obligation(
        "3.1 Non-virtual function calling conventions, 3.3 Construction and Destruction APIs",
        (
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
            *DELETED_MOVES,
            *HIDDEN_WITNESSES,
            *SECONDARY_DESTRUCTOR_HIDDEN,
            *VIRTUAL_DESTRUCTOR_HIDDEN,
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
        ),
        (
            "other nested aggregate classes, local target overrides with other mixed argument prefixes or complex declarations, and more complex vector prefixes under register pressure",
            "other deleted-member combinations, deep inheritance, and compiler ABI revisions",
            "allocator interposition, aligned deallocation, and array ownership",
            "more than two waiters or two guard aborts, deeper defined reentry, independent guard/storage bindings within one DSO, competing third-provider loads or concurrent calls through independent initial PLT slots",
        ),
    ),
    "exceptions": Obligation(
        "4 Exception Handling",
        (
            *EXCEPTION_WITNESSES,
            *CATCH_MODES,
            DIAMOND_CATCH,
            DIAMOND_ACCESS_CATCH,
            DIAMOND_JOINT_CATCH,
            DIAMOND_PRIVATE_CATCH,
            DIAMOND_RANKED_JOINT_CATCH,
            DIAMOND_OUTER_ACCESS_CATCH,
            DIAMOND_FULL_RUNTIME_CATCH,
        ),
        (
            "base-class catch matching in deeper diamonds, with virtual outer edges, or across multiple provider DSOs",
            "exact diagnostic equivalence when outer access, lower access, and lower virtuality vary together",
            "unwinding through more than two cleanup scopes, across multiple DSOs, or through chained handlers and rethrows",
            "exception-object ownership across multiple DSOs or runtime implementations, with concurrent owners or with repeated and concurrent provider unloads",
        ),
    ),
    "template-and-inline-emission": Obligation(
        "5.2 Vague linkage",
        (*UNIQUE_STATIC, *UNIQUE_RETENTION),
        (
            "instantiation ownership, ODR and COMDAT",
            "initialization and teardown of function-local template statics",
        ),
    ),
}
