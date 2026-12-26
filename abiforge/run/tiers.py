"""Which corpus cells run when: PR, nightly and weekly tiers.

- **PR** (``pr_cells``): a fixed, deterministic handful of cells, one per
  axis value worth guarding (each flag, each evidence level, a cross-family
  consumer, a feature-gated standard), so a PR pays seconds, not minutes;
  plus ``pr_consumer_cells``: a breaking and a compatible edit per (build
  family, seed) of a small pairwise array over (build family, consumer
  family, consumer standard), each library pair checked against all of its
  consumers, and one dual-ABI cell whose infeasible pair must be reported.
- **nightly** (``nightly_cells``): a seeded *pairwise covering array* over
  every axis, including the (operator, seed) cell itself and the consumer
  axes (toolchain, standard, flags): every pair of axis values appears in at
  least one row. Each row's build is checked against a consumer built like
  it *and* the drawn consumer. The seed comes from
  ``ABICHECK_EDIT_CORPUS_SEED`` (default 0), so a run is reproducible from
  its seed.
- **weekly** (``weekly_cells``): every applicable operator under the
  newest selected toolchain of each family, with the exotic settings the
  nightly does not draw (``-m32``, newest standards, -fabi-version,
  ``_GLIBCXX_USE_CXX11_ABI=0``, mismatched consumer flags) and, on the base
  build, the full consumer cross: every selected consumer toolchain at the
  build's, the oldest and the newest standard it accepts.

Toolchains come from ``build_toolchains()`` / ``consumer_toolchains()``
(``ABICHECK_EDIT_CORPUS_TOOLCHAIN`` / ``..._CONSUMER_TOOLCHAIN``); a selected
name that is not installed raises at generation, before any cell runs.

Tiers select cells; they never decide outcomes. A row whose toolchain is not
installed still appears and is reported unavailable.

Coverage is computed over the drawn rows. A row is then *repaired* where it
would be meaningless (the standard raised to one the operator's features need,
a rebuild's target flag reset when the row already has it); pairs that are
infeasible by construction (a gcc-only flag on clang, ``-fpack-struct`` with
the ``std::string`` seed) are not covered by any runnable cell.
"""

from __future__ import annotations

import itertools
import os
import random
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass, replace

from abiforge.model.api_basis import FAMILIES as API_FAMILIES
from abiforge.model.config import (
    EVIDENCE,
    HEADER_BACKENDS,
    STANDARDS,
    Config,
    Consumer,
    Flags,
    Standard,
    Toolchain,
    default_config,
)
from abiforge.model.seeds import SEED_BY_NAME, Seed
from abiforge.operators import OP_BY_NAME, EditOp, matrix
from abiforge.operators.api_names import API_NAME_OPERATORS
from abiforge.operators.build_data import BUILD_DATA_OPERATORS
from abiforge.operators.source_evidence import SOURCE_EVIDENCE_OPERATORS
from abiforge.operators.source_tree import SOURCE_TREE_OPERATORS
from abiforge.run.floor_guards import floor_guards
from abiforge.run.toolchains import (
    CONSUMER_TOOLCHAIN_ENV,
    TOOLCHAIN_ENV,
    build_toolchains,
    consumer_toolchains,
    std_flag,
    std_flag_for_driver,
)


@dataclass(frozen=True)
class Cell:
    op: EditOp
    seed: Seed
    config: Config

    @property
    def id(self) -> str:
        return f"{self.op.name}-{self.seed.name}-{self.config.id}"


def stds(lang: str) -> tuple[Standard, ...]:
    return tuple(s for s in STANDARDS if s.lang == lang)


# --- PR tier ----------------------------------------------------------------

# A config-only placeholder per producer family (``requires`` reads no host).
_FAMILY_PROBE: dict[str, Toolchain] = {
    "gcc": Toolchain("gcc", 0, "gcc", "g++"),
    "clang": Toolchain("clang", 0, "clang", "clang++"),
}


def _build_data_rows() -> tuple[tuple[str, str, str, dict[str, object]], ...]:
    """One PR row per build-data operator, alternating the producer family.

    An operator only one family can build takes that family.
    """
    rows: list[tuple[str, str, str, dict[str, object]]] = []
    for i, op in enumerate(BUILD_DATA_OPERATORS):
        order = ("gcc", "clang") if i % 2 == 0 else ("clang", "gcc")
        for seed in ("c_elf", "cxx_alt"):
            if not op.applies_to(SEED_BY_NAME[seed]):
                continue
            lang = SEED_BY_NAME[seed].lang
            fam = next(
                (
                    f
                    for f in order
                    if op.requires(
                        default_config(lang, _FAMILY_PROBE[f]).with_(build_data=True)
                    )
                    is None
                ),
                None,
            )
            if fam is not None:
                rows.append((op.name, seed, fam, {"build_data": True}))
    return tuple(rows)


#: The PR tier's L3 build-data guards (``abiforge.operators.build_data``).
BUILD_DATA_PR = _build_data_rows()

#: The sources evidence variant's config (``Config.sources``): clang header
#: backend, whose source replay records macros, bodies and call edges.
SOURCES_CONFIG: dict[str, object] = {"sources": True, "header_backend": "clang"}


def _source_evidence_rows() -> tuple[tuple[str, str, str, dict[str, object]], ...]:
    """One PR row per source-evidence operator (on its own seed) and per
    source-tree operator (``cxx_tree``), alternating the producer family."""
    ops = [
        (op, next(seed.name for seed in SEED_BY_NAME.values() if op.applies_to(seed)))
        for op in SOURCE_EVIDENCE_OPERATORS
    ]
    ops += [(op, "cxx_tree") for op in SOURCE_TREE_OPERATORS]
    return tuple(
        (op.name, seed, ("gcc", "clang")[i % 2], dict(SOURCES_CONFIG))
        for i, (op, seed) in enumerate(ops)
    )


#: The PR tier's L4/L5 source-evidence guards
#: (``abiforge.operators.source_evidence``).
SOURCE_EVIDENCE_PR = _source_evidence_rows()

#: The PR tier's dependency-resolution guards (``Config.follow_deps``,
#: ``abiforge.operators.dependencies``): an import no library in the DT_NEEDED
#: closure provides, from symbols alone and with headers, one family each.
DEPENDENCY_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    (
        "import_left_unprovided",
        "c_elf",
        "gcc",
        {"follow_deps": True, "evidence": "binary"},
    ),
    ("import_left_unprovided", "c_elf", "clang", {"follow_deps": True}),
)


#: The evidence axis value of the stripped primary configuration (plan §4 B0):
#: ``headers`` evidence on a stripped library. A row or factor names it as one
#: value, so it is one more axis value in every pair draw, not a side flag.
STRIPPED_HEADERS = "headers.stripped"


def _api_name_rows() -> tuple[tuple[str, str, str, dict[str, object]], ...]:
    """One PR row per ``cxx_names`` operator at the primary {B,H} evidence,
    alternating the producer family together with its header backend."""
    rows: list[tuple[str, str, str, dict[str, object]]] = []
    for i, op in enumerate(API_NAME_OPERATORS):
        family, backend = (("gcc", "castxml"), ("clang", "clang"))[i % 2]
        changes: dict[str, object] = {
            "evidence": STRIPPED_HEADERS,
            "header_backend": backend,
        }
        if op.standards:
            changes["std"] = "c++20"
        rows.append((op.name, "cxx_names", family, changes))
    return tuple(rows)


#: The PR tier's guards for names, overloads and templates a header offers
#: (``abiforge.operators.api_names``).
API_NAMES_PR = _api_name_rows()

#: One guard per seed of the common library edits (``abiforge.operators.common``),
#: each on another evidence level. The whole product runs over the three lanes
#: in ``tests/test_abi_edit_corpus_common.py``.
COMMON_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    ("c_sized_tail_added", "c_common", "gcc", {"evidence": "dwarf"}),
    (
        "c_versions_signature_changed_old_dropped",
        "c_versions",
        "gcc",
        {"evidence": "binary"},
    ),
    (
        "cxx_aggregate_constructor_added",
        "cxx_common",
        "clang",
        {"evidence": STRIPPED_HEADERS, "header_backend": "clang"},
    ),
    ("cxx_std_member_type_narrowed", "cxx_common_std", "gcc", {"evidence": "dwarf"}),
    (
        "cxx_implementation_swapped_containers",
        "cxx_common_body",
        "gcc",
        {"evidence": "dwarf"},
    ),
)


def _api_basis_rows() -> tuple[tuple[str, str, str, dict[str, object]], ...]:
    """One PR row per API basis edit at the primary {B,H} evidence, the two
    header readings (``goal.BACKENDS``) taken in turn; the nightly tier and
    ``abiforge.run.api_goal`` run both."""
    rows: list[tuple[str, str, str, dict[str, object]]] = []
    for family in API_FAMILIES:
        for i, edit in enumerate(family.edits):
            since = max(family.fixtures[edit.fixture].since, edit.since or 0)
            # GCC 13 has no C++23 explicit object parameter; clang 18 does.
            lane = 1 if since > 202002 else i % 2
            producer, backend = (("gcc", "castxml"), ("clang", "clang"))[lane]
            changes: dict[str, object] = {
                "evidence": STRIPPED_HEADERS,
                "header_backend": backend,
            }
            if since > 201703:
                changes["std"] = "c++20" if since <= 202002 else "c++23"
            rows.append((edit.name, family.seed, producer, changes))
    return tuple(rows)


#: The PR tier's guards for the declaration edits of
#: ``abiforge.model.api_basis``.
API_BASIS_PR = _api_basis_rows()

#: The PR tier's guards for the binary facts of
#: ``abiforge.operators.binary_facts``, from symbols (or BTF) alone.
BINARY_FACTS_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    ("object_alias_split", "c_facts", "clang", {"evidence": "binary"}),
    (
        "needed_library_misplaced",
        "c_facts",
        "gcc",
        {"evidence": "binary", "follow_deps": True},
    ),
    ("btf_record_grew", "c_btf", "gcc", {"evidence": "dwarf"}),
    ("btf_field_moved", "c_btf", "gcc", {"evidence": "dwarf"}),
    ("btf_field_removed", "c_btf", "gcc", {"evidence": "dwarf"}),
    ("btf_field_retyped", "c_btf", "gcc", {"evidence": "dwarf"}),
    (
        "spirv_kernel_needs_more_local_memory",
        "c_sycl_mod",
        "gcc",
        {"evidence": "binary"},
    ),
    ("spirv_builtin_became_input", "c_sycl_mod", "clang", {"evidence": "binary"}),
)

#: Rows that exist because a ChangeKind is reachable only in one corner of
#: the config space the axis guards never build, so the PR floor verifies it.
KIND_REACH_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    # A relaxed requires-clause (CONCEPT_CONSTRAINT_CHANGED), C++20.
    ("concept_constraint_relaxed", "cxx_classes", "gcc", {"std": "c++20"}),
    # -fshort-enums as the build records it (L3, ENUM_SIZE_FLAG_CHANGED).
    ("rebuild_short_enums", "c_core", "gcc", {"build_data": True}),
    # char8_t (C++20), a dynamic exception specification (pre-C++17), libc++.
    ("char_param_became_char8", "cxx_alt", "gcc", {"std": "c++20"}),
    ("func_exception_spec_widened", "cxx_more", "clang", {"std": "c++14"}),
    ("rebuild_against_libcxx", "cxx_stdlib", "clang", {}),
    # time_t widening needs an i386 build (gcc-multilib); header evidence,
    # whose parse differs only in the glibc ABI-selecting macros.
    ("time_bits_64", "c_elf_alt", "gcc", {"flags": Flags(bits=32)}),
)

#: The PR tier's entity-attribution guards (``abiforge.operators.attribution``):
#: one record mutation per exposure, at the primary {B,H} configuration that
#: decides the privacy claims, plus the mixed case at DWARF evidence, where the
#: claim on the private record is undecided (``evidence-limited``).
ATTRIBUTION_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    ("private_record_grew", "c_opaque", "gcc", {}),
    ("public_record_grew", "c_byval", "clang", {}),
    ("func_removed_and_private_record_grew", "c_opaque", "clang", {}),
    ("func_removed_and_private_record_grew", "c_opaque", "gcc", {"evidence": "dwarf"}),
)


#: Stripped C++ libraries whose public headers expose a change to base layout
#: or virtual dispatch. Adding an override is the
#: compatible control: it reuses an inherited slot.
CXX_L2_PR = tuple(
    (op, "cxx_more", family, {"evidence": STRIPPED_HEADERS})
    for op, family in (
        ("record_lost_trivially_copyable", "gcc"),
        ("record_lost_trivially_copyable", "clang"),
        ("virtual_appended_after_last_slot", "gcc"),
        ("base_became_nonvirtual", "clang"),
        ("method_became_nonvirtual", "gcc"),
        ("override_added", "clang"),
        ("constructor_defaulted_parameter_added", "gcc"),
        ("constructor_existing_parameter_defaulted", "clang"),
        ("pure_virtual_appended_to_abstract_base", "gcc"),
        ("field_moved_to_new_polymorphic_base", "gcc"),
        ("callback_field_signature_changed", "gcc"),
        ("typedef_unary_transform_retargeted", "gcc"),
        ("partial_specialization_member_default_changed", "gcc"),
    )
) + (
    *(
        (
            "callback_overload_accepts_empty_initializer",
            "cxx_callback",
            family,
            {"evidence": STRIPPED_HEADERS},
        )
        for family in ("gcc", "clang")
    ),
    (
        "typedef_unary_transform_retargeted",
        "cxx_more",
        "gcc",
        {"evidence": STRIPPED_HEADERS, "header_backend": "clang"},
    ),
    (
        "template_primary_default_with_friend_changed",
        "cxx_more",
        "gcc",
        {"evidence": STRIPPED_HEADERS, "header_backend": "clang"},
    ),
    (
        "callback_field_signature_changed",
        "cxx_more",
        "gcc",
        {"header_backend": "clang"},
    ),
    (
        "member_virtual_slots_reordered",
        "cxx_linux_map",
        "gcc",
        {"evidence": STRIPPED_HEADERS},
    ),
)


#: The PR tier's union/bit-field exact-assertion guards
#: (``abiforge.operators.fragments``): a unit spill that moves later fields at
#: a fixed sizeof, a packed union boundary under DWARF, and an -O2 control
#: (a required absence). The full family runs in the nightly/weekly draws
#: and in ``python -m abiforge.run.fragment_campaign``.
FRAGMENTS_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    # A union stays eight bytes while its alignment moves the enclosing fields.
    (
        "union_member_raises_alignment",
        "c_layout",
        "gcc",
        {"evidence": STRIPPED_HEADERS},
    ),
    (
        "union_member_lowers_alignment",
        "c_layout",
        "clang",
        {"evidence": STRIPPED_HEADERS},
    ),
    *(
        (op, "c_layout", family, {"evidence": STRIPPED_HEADERS})
        for op, family in (
            ("union_array_stride_grows", "clang"),
            ("union_array_stride_shrinks", "gcc"),
            ("union_array_stride_unchanged", "gcc"),
        )
    ),
    ("bitfield_width_16_to_17", "c_layout", "gcc", {}),
    (
        "union_char_extent_8_to_9",
        "c_layout",
        "clang",
        {"flags": Flags(pack=1), "evidence": "dwarf"},
    ),
    ("bitfield_rebuild_optimized", "c_layout", "gcc", {"evidence": "dwarf"}),
)

#: The PR tier's language-revision guards (``abiforge.operators.dialect``):
#: identical source rebuilt under a newer ``-std=`` renames one function
#: (C++14 -> 17 on clang, C++17 -> 20 on gcc), with the untouched functions
#: as forbidden-attribution controls.
DIALECT_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    (
        "dialect_cxx17_noexcept_in_function_type",
        "cxx_dialect",
        "clang",
        {"std": "c++14"},
    ),
    ("dialect_cxx20_char8_t_parameter", "cxx_dialect", "gcc", {}),
)

#: The PR tier's public-contract guards (``abiforge.operators.templates``):
#: an umbrella header over explicit class-template instantiations, judged
#: under ``--contract public`` on each header backend, so the export
#: placement (and every export resolving) holds whichever parser ran.
TEMPLATES_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    ("inline_base_destructor_export_removed", "cxx_lifetime", "gcc", {}),
    (
        "inline_base_destructor_export_removed",
        "cxx_lifetime",
        "gcc",
        {"header_backend": "clang"},
    ),
    ("inline_complete_destructor_export_removed", "cxx_lifetime", "gcc", {}),
    (
        "inline_complete_destructor_export_removed",
        "cxx_lifetime",
        "gcc",
        {"header_backend": "clang"},
    ),
    ("inline_template_helper_retyped", "cxx_tmpl", "gcc", {}),
    ("inline_template_helper_retyped", "cxx_tmpl", "gcc", {"header_backend": "clang"}),
    ("unreached_template_helper_retyped", "cxx_tmpl", "gcc", {}),
    ("public_template_instantiation_dropped", "cxx_tmpl", "gcc", {}),
    (
        "undeclared_template_instantiation_added",
        "cxx_tmpl",
        "clang",
        {"header_backend": "clang"},
    ),
)

# (op, seed, producer family, config changes). One guard per axis.
_PR: tuple[tuple[str, str, str, dict[str, object]], ...] = (
    ("struct_append_field", "c_core", "gcc", {}),
    ("virtual_reorder", "cxx_classes", "clang", {}),
    ("enum_append_wide_value", "c_core", "gcc", {"flags": Flags(short_enums=True)}),
    ("struct_array_shrink_in_padding", "c_core", "clang", {"flags": Flags(pack=1)}),
    (
        "func_lose_default_visibility",
        "c_core",
        "gcc",
        {"flags": Flags(visibility="hidden")},
    ),
    ("struct_append_field", "c_core", "gcc", {"evidence": "binary"}),
    # The primary L2 configuration (stripped, headers only), both families.
    ("struct_append_field", "c_core", "gcc", {"evidence": STRIPPED_HEADERS}),
    ("struct_append_field", "c_core", "clang", {"evidence": STRIPPED_HEADERS}),
    ("virtual_reorder", "cxx_classes", "gcc", {"evidence": STRIPPED_HEADERS}),
    ("func_param_type_change", "cxx_classes", "clang", {"evidence": STRIPPED_HEADERS}),
    ("enum_change_value", "c_core", "gcc", {"evidence": "dwarf"}),
    ("func_param_type_change", "cxx_classes", "gcc", {"evidence": "binary"}),
    ("no_unique_address_added", "cxx_classes", "gcc", {"std": "c++20"}),
    ("enum_underlying_narrow", "c_core", "clang", {"std": "c23"}),
    ("enum_change_value", "c_core", "gcc", {"std": "c89", "consumer": "clang"}),
    ("rebuild_cxx11_abi_off", "cxx_stdlib", "gcc", {}),
    ("method_noexcept_add", "cxx_classes", "gcc", {}),
    ("concept_constraint_added", "cxx_classes", "clang", {"std": "c++20"}),
    ("rebuild_optimized", "c_core", "gcc", {}),
    # c_elf / cxx_more: a link-level edit from symbols alone, a C type edit
    # under DWARF, a C++ hierarchy edit under headers.
    ("version_script_dropped", "c_elf", "clang", {"evidence": "binary"}),
    # c_sycl_rt: the SYCL runtime directory beside the library, from the
    # binary inventory alone.
    ("sycl_plugin_removed", "c_sycl_rt", "gcc", {"evidence": "binary"}),
    # cxx_sycl: a queue-overload family withdrawn, from the public headers.
    ("sycl_queue_overloads_withdrawn", "cxx_sycl", "clang", {}),
    ("union_member_retyped", "c_elf", "gcc", {"evidence": "dwarf"}),
    ("bases_reordered", "cxx_more", "gcc", {}),
    # c_elf_alt / cxx_alt: a reverse link edit from symbols alone, an
    # internal type reached through a public one under headers.
    ("executable_stack_removed", "c_elf_alt", "gcc", {"evidence": "binary"}),
    ("internal_type_grew", "cxx_alt", "clang", {}),
    # L3 build data: a compile mode only the build's compile commands record
    # (abiforge.operators.build_data), one row per operator.
    *BUILD_DATA_PR,
    # L4/L5 source evidence: what only source replay or the source graph
    # sees (abiforge.operators.source_evidence), one row per operator.
    *SOURCE_EVIDENCE_PR,
    *DEPENDENCY_PR,
    *API_NAMES_PR,
    *COMMON_PR,
    *API_BASIS_PR,
    *BINARY_FACTS_PR,
    *KIND_REACH_PR,
    *ATTRIBUTION_PR,
    *FRAGMENTS_PR,
    *CXX_L2_PR,
    *DIALECT_PR,
    *TEMPLATES_PR,
)


def _newest(family: str, toolchains: Sequence[Toolchain]) -> Toolchain | None:
    of = [t for t in toolchains if t.family == family]
    return of[-1] if of else None


def _toolchain(family: str) -> Toolchain | None:
    return _newest(family, build_toolchains())


def _missing(family: str, role: str) -> str:
    """Why no *role* toolchain of *family* is available: deselected or absent.

    Consumers follow ``CONSUMER_TOOLCHAIN_ENV`` when it is set, else the build
    selection (``consumer_toolchains``), so the reason names the variable
    that actually excluded the family.
    """
    names = (
        [CONSUMER_TOOLCHAIN_ENV, TOOLCHAIN_ENV]
        if role == "consumer"
        else [TOOLCHAIN_ENV]
    )
    for var in names:
        if os.environ.get(var, "").strip():
            return f"no selected {role} {family} toolchain ({var})"
    return f"no {role} {family} toolchain installed"


def evidence_fields(value: str) -> tuple[str, bool]:
    """The ``(evidence, stripped)`` pair one evidence axis value stands for."""
    if value == STRIPPED_HEADERS:
        return "headers", True
    return value, False


def pr_cells() -> list[Cell | tuple[str, str]]:
    """The PR tier; a ``(cell id, reason)`` pair where a toolchain is missing."""
    out: list[Cell | tuple[str, str]] = []
    for op_name, seed_name, family, changes in _PR:
        seed = SEED_BY_NAME[seed_name]
        tc = _toolchain(family)
        if tc is None:
            out.append((f"{op_name}-{seed_name}-{family}", _missing(family, "build")))
            continue
        cfg = default_config(seed.lang, tc)
        for key, value in changes.items():
            if key == "std":
                cfg = replace(cfg, std=next(s for s in STANDARDS if s.name == value))
            elif key == "evidence":
                evidence, stripped = evidence_fields(str(value))
                cfg = replace(cfg, evidence=evidence, stripped=stripped)
            elif key == "consumer":
                other = _newest(str(value), consumer_toolchains())
                if other is None:
                    out.append(
                        (
                            f"{op_name}-{seed_name}-{family}",
                            _missing(str(value), "consumer"),
                        )
                    )
                    break
                cfg = replace(cfg, consumers=(Consumer(toolchain=other),))
            else:
                cfg = replace(cfg, **{key: value})
        else:
            out.append(Cell(OP_BY_NAME[op_name], seed, cfg))
    return out


# --- PR tier: build x consumer pairs -----------------------------------------

# seed -> (an edit that must break some consumer, one that must break none).
_PR_CARRIERS: dict[str, tuple[str, str]] = {
    "c_core": ("struct_append_field", "func_add"),
    "cxx_classes": ("virtual_reorder", "enum_class_append"),
}
_PR_CONSUMER_FACTORS: dict[str, list[object]] = {
    "build": ["gcc", "clang"],
    "consumer": ["same", "other"],
    "std": ["same", "oldest", "newest"],
    "seed": sorted(_PR_CARRIERS),
}
# A cell whose second consumer is on the other side of libstdc++'s dual ABI:
# that pair must be reported infeasible, never run and never passed.
_PR_DUAL_ABI = ("func_param_append", "cxx_stdlib", "gcc")


def pr_consumer_rows() -> list[dict[str, object]]:
    """The PR tier's pairwise array over (build family, consumer family, standard, seed)."""
    return pairwise(_PR_CONSUMER_FACTORS, seed=0)


def consumer_std(op: EditOp, lang: str, which: str, tc: Toolchain) -> Standard | None:
    """The *oldest*/*newest* standard of *lang* that *tc* accepts and that has
    every feature *op*'s edited header needs; None for ``same``."""
    if which == "same":
        return None
    options = [
        s
        for s in stds(lang)
        if op.consumer_gap(s) is None and std_flag(tc, s) is not None
    ]
    if not options:
        return None
    return options[0] if which == "oldest" else options[-1]


def _pr_consumer_groups() -> dict[tuple[str, str], list[tuple[str, str]]]:
    groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for row in pr_consumer_rows():
        key = (str(row["build"]), str(row["seed"]))
        groups.setdefault(key, []).append((str(row["consumer"]), str(row["std"])))
    return dict(sorted(groups.items()))


def pr_consumer_ids() -> list[str]:
    """Stable test ids of ``pr_consumer_cells``, computed without probing a compiler."""
    ids = [
        f"{op}-{seed}-{family}-consumers"
        for family, seed in _pr_consumer_groups()
        for op in _PR_CARRIERS[seed]
    ]
    op_name, seed_name, family = _PR_DUAL_ABI
    return [*ids, f"{op_name}-{seed_name}-{family}-dual-abi"]


def pr_consumer_cells() -> list[Cell | tuple[str, str]]:
    """One library pair per (build family, seed), checked against all its consumers."""
    out: list[Cell | tuple[str, str]] = []
    users = consumer_toolchains()
    for (family, seed_name), specs in _pr_consumer_groups().items():
        seed = SEED_BY_NAME[seed_name]
        tc = _toolchain(family)
        for op_name in _PR_CARRIERS[seed_name]:
            ident = f"{op_name}-{seed_name}-{family}-consumers"
            if tc is None:
                out.append((ident, _missing(family, "build")))
                continue
            op = OP_BY_NAME[op_name]
            consumers: list[Consumer] = [Consumer()]
            missing = None
            for who, which in specs:
                fam = family if who == "same" else _other_family(family)
                user = _newest(fam, users)
                if user is None:
                    missing = _missing(fam, "consumer")
                    break
                std = consumer_std(op, seed.lang, which, user)
                consumers.append(
                    Consumer(toolchain=None if user == tc else user, std=std)
                )
            if missing:
                out.append((ident, missing))
                continue
            cfg = replace(default_config(seed.lang, tc), consumers=tuple(consumers))
            out.append(Cell(op, seed, cfg))
    op_name, seed_name, family = _PR_DUAL_ABI
    tc = _toolchain(family)
    if tc is None:
        out.append(
            (f"{op_name}-{seed_name}-{family}-dual-abi", _missing(family, "build"))
        )
    else:
        seed = SEED_BY_NAME[seed_name]
        cfg = replace(
            default_config(seed.lang, tc),
            consumers=(Consumer(), Consumer(flags=Flags(cxx11_abi=0))),
        )
        out.append(Cell(OP_BY_NAME[op_name], seed, cfg))
    return out


def _other_family(family: str) -> str:
    return "clang" if family == "gcc" else "gcc"


# --- pairwise covering array -----------------------------------------------

# Standard slots, mapped onto each language's list so that every standard of
# both languages is some slot's value (C: 5 standards, C++: 6).
_STD_SLOTS = max(sum(1 for s in STANDARDS if s.lang == lang) for lang in ("c", "c++"))


def _m32_buildable(toolchains: Sequence[Toolchain]) -> bool:
    from abiforge.run.toolchains import _flags_build

    return any(_flags_build(t, "c", Flags(bits=32)) is None for t in toolchains)


def _factors(
    toolchains: Sequence[Toolchain], users: Sequence[Toolchain] | None = None
) -> dict[str, list[object]]:
    """Every nightly axis. A value the host cannot build still appears and its
    cells are reported unavailable; -m32 is drawn only where some installed
    toolchain links it (otherwise every such row would be skipped).

    *toolchains* build libraries, *users* (default: the same) build consumers.
    """
    cells = [f"{op.name}@{seed.name}" for op, seed in matrix()]
    tc_ids = [t.id for t in toolchains] or ["none"]
    user_ids = [t.id for t in (toolchains if users is None else users)] or ["none"]
    return {
        "cell": cells,
        "producer": tc_ids,
        "consumer": ["same", *user_ids],
        "consumer_std": ["same", "oldest", "newest"],
        "std": list(range(_STD_SLOTS)),
        "opt": ["O0", "O2"],
        "visibility": ["default", "hidden"],
        "bits": [64, 32] if _m32_buildable(toolchains) else [64],
        "short_enums": [False, True],
        "pack": [None, 1],
        "cxx11_abi": [None, 0],
        "abi_version": [None, 11],
        "consumer_flags": ["same", "flip_short_enums"],
        "evidence": [*EVIDENCE, STRIPPED_HEADERS],
        # Read only when evidence is headers (Config normalizes it otherwise).
        "header_backend": list(HEADER_BACKENDS),
    }


def std_for_slot(lang: str, slot: int) -> Standard:
    options = stds(lang)
    return options[min(slot * len(options) // _STD_SLOTS, len(options) - 1)]


def pairwise(
    factors: dict[str, list[object]], seed: int, candidates: int = 40
) -> list[dict[str, object]]:
    """A greedy seeded covering array: every pair of factor values in some row."""
    rng = random.Random(seed)
    names = list(factors)
    axes = tuple(itertools.combinations(names, 2))
    uncovered = {
        (a, va, b, vb) for a, b in axes for va in factors[a] for vb in factors[b]
    }
    # Give each pair a fixed rank in the seeded selection order. Removing
    # covered ranks preserves the order without sorting again for every row.
    ranked = sorted(uncovered, key=repr)
    ranks = {pair: i for i, pair in enumerate(ranked)}
    active = list(range(len(ranked)))
    rows: list[dict[str, object]] = []
    while active:
        # Anchor each row on one uncovered pair so every row makes progress.
        a, va, b, vb = ranked[rng.choice(active) if rows else active[0]]
        best, best_gain = None, -1
        for _ in range(candidates):
            row = {n: rng.choice(factors[n]) for n in names}
            row[a], row[b] = va, vb
            gain = sum((x, row[x], y, row[y]) in uncovered for x, y in axes)
            if gain > best_gain:
                best, best_gain = row, gain
        assert best is not None
        rows.append(best)
        for x, y in axes:
            pair = (x, best[x], y, best[y])
            if pair in uncovered:
                uncovered.remove(pair)
                active.pop(bisect_left(active, ranks[pair]))
    return rows


def uncovered_pairs(
    factors: dict[str, list[object]], rows: list[dict[str, object]]
) -> set[tuple]:
    """Pairs no row covers (empty for a covering array). An independent check."""
    need = {
        (a, va, b, vb)
        for a, b in itertools.combinations(list(factors), 2)
        for va in factors[a]
        for vb in factors[b]
    }
    for row in rows:
        for a, b in itertools.combinations(list(factors), 2):
            need.discard((a, row[a], b, row[b]))
    return need


def _repair_std(op: EditOp, lang: str, slot: int, tc: Toolchain) -> Standard:
    """The row's standard, moved into the op's standard ranges (raised to the
    first one that has its features and introduced, capped at the newest one
    that still has it), then lowered to one the producer accepts."""
    options = stds(lang)
    idx = options.index(std_for_slot(lang, slot))
    inside = [i for i, s in enumerate(options) if op.standard_ok(s)] or [
        0,
        len(options) - 1,
    ]
    floor = inside[0]
    idx = min(max(idx, floor), inside[-1])
    while idx > floor and std_flag(tc, options[idx]) is None:
        idx -= 1
    return options[idx]


def _repair_rebuild(op: EditOp, flags: Flags) -> Flags:
    """Reset a flag a rebuild edit would set to the value the row already has.

    A rebuild row drawn with its target flag already on (``rebuild_short_enums``
    with ``short_enums=True``) is a no-op the operator rejects, which would
    drop every pair that row covers. Resetting just that flag keeps the rest of
    the row, so those pairs stay covered by a runnable cell.
    """
    if op.rebuild is None:
        return flags
    base = Flags()
    sets = op.rebuild(base)  # what the rebuild changes, read off the defaults
    reset = {
        name: getattr(base, name)
        for name in Flags.__dataclass_fields__
        if getattr(sets, name) != getattr(base, name)
        and getattr(flags, name) == getattr(sets, name)
    }
    return replace(flags, **reset) if reset else flags  # type: ignore[arg-type]


def row_to_cell(
    row: dict[str, object],
    toolchains: Sequence[Toolchain],
    users: Sequence[Toolchain] | None = None,
) -> Cell | None:
    op_name, seed_name = str(row["cell"]).split("@")
    op, seed = OP_BY_NAME[op_name], SEED_BY_NAME[seed_name]
    by_id = {t.id: t for t in toolchains}
    tc = by_id.get(str(row["producer"]))
    if tc is None:
        return None
    user_by_id = {t.id: t for t in (toolchains if users is None else users)}
    consumer = user_by_id.get(str(row["consumer"]))
    if consumer == tc:
        consumer = None
    lang = seed.lang
    flags = Flags(
        opt=str(row["opt"]),
        visibility=str(row["visibility"]),
        bits=int(row["bits"]),  # type: ignore[call-overload]
        short_enums=bool(row["short_enums"]),
        pack=row["pack"],  # type: ignore[arg-type]
        cxx11_abi=row["cxx11_abi"] if lang == "c++" else None,  # type: ignore[arg-type]
        abi_version=row["abi_version"] if tc.family == "gcc" else None,  # type: ignore[arg-type]
    )
    flags = _repair_rebuild(op, flags)
    consumer_flags = None
    if row["consumer_flags"] == "flip_short_enums":
        consumer_flags = replace(
            flags,
            short_enums=not flags.short_enums,
            abi_version=flags.abi_version if (consumer or tc).family == "gcc" else None,
        )
    drawn = Consumer(
        toolchain=consumer,
        std=consumer_std(
            op, lang, str(row.get("consumer_std", "same")), consumer or tc
        ),
        flags=consumer_flags,
    )
    evidence, stripped = evidence_fields(str(row["evidence"]))
    cfg = Config(
        std=_repair_std(op, lang, int(row["std"]), tc),  # type: ignore[call-overload]
        producer=tc,
        flags=flags,
        # The build's own consumer and the drawn one: one library pair, two checks.
        consumers=(Consumer(), drawn) if drawn != Consumer() else (),
        header_backend=str(row.get("header_backend", "castxml")),
        evidence=evidence,
        stripped=stripped,
    )
    return Cell(op, seed, cfg)


def nightly_seed() -> int:
    return int(os.environ.get("ABICHECK_EDIT_CORPUS_SEED", "0"))


def nightly_cells(seed: int | None = None) -> list[Cell]:
    toolchains, users = build_toolchains(), consumer_toolchains()
    rows = pairwise(
        _factors(toolchains, users), nightly_seed() if seed is None else seed
    )
    cells = [c for r in rows if (c := row_to_cell(r, toolchains, users)) is not None]
    newest = [_newest(f, toolchains) for f in sorted({t.family for t in toolchains})]
    guards = floor_guards(
        [(c.op, c.config) for c in cells],
        matrix(),
        [tc for tc in newest if tc is not None],
        lambda lang, tc: [s for s in stds(lang) if std_flag(tc, s) is not None],
    )
    return shard([*cells, *(Cell(*guard) for guard in guards)])


def shard_spec() -> tuple[int, int]:
    """``ABICHECK_EDIT_CORPUS_SHARD=K/N`` (1-based); default 1/1."""
    raw = os.environ.get("ABICHECK_EDIT_CORPUS_SHARD", "1/1")
    k, n = (int(x) for x in raw.split("/"))
    if not 1 <= k <= n:
        raise ValueError(f"ABICHECK_EDIT_CORPUS_SHARD={raw!r}: need 1 <= K <= N")
    return k, n


def shard(cells: list[Cell]) -> list[Cell]:
    """This shard's cells: every N-th cell from K-1, so shards partition the list."""
    k, n = shard_spec()
    return cells[k - 1 :: n]


def enabled_tiers() -> frozenset[str]:
    """Tiers ``ABICHECK_EDIT_CORPUS_TIER`` (comma-separated) asks to generate."""
    raw = os.environ.get("ABICHECK_EDIT_CORPUS_TIER", "")
    return frozenset(t.strip() for t in raw.split(",") if t.strip())


# --- weekly -----------------------------------------------------------------


def weekly_consumers(
    op: EditOp, lang: str, tc: Toolchain, users: Sequence[Toolchain]
) -> tuple[Consumer, ...]:
    """The full consumer cross: every consumer toolchain at the build's standard,
    the oldest and the newest it accepts for *op*'s edited header."""
    out: list[Consumer] = [Consumer()]
    for user in users:
        for which in ("same", "oldest", "newest"):
            std = consumer_std(op, lang, which, user)
            out.append(Consumer(toolchain=None if user == tc else user, std=std))
    return tuple(dict.fromkeys(out))


def _weekly_configs(
    lang: str,
    tc: Toolchain,
    consumers: tuple[Consumer, ...] = (),
    op: EditOp | None = None,
) -> list[Config]:
    # Newest standard both the producer and the header frontend's system
    # compiler accept (castxml emulates the system cc/c++), and that the edit is
    # defined in (a feature the standard removed is not in the edit's range).
    driver = "c++" if lang == "c++" else "cc"
    top = [
        s
        for s in stds(lang)
        if std_flag(tc, s) is not None and std_flag_for_driver(driver, s) is not None
    ]
    defined = [s for s in top if op is None or op.standard_ok(s)]
    newest_std = (defined or top or stds(lang))[-1]
    base = Config(std=newest_std, producer=tc)
    out = [
        replace(base, consumers=consumers),
        # The stripped primary configuration ({B,H}): the weekly tier's own
        # base build, with the consumer cross, so every operator meets it.
        replace(base, consumers=consumers, evidence="headers", stripped=True),
        replace(base, flags=Flags(bits=32)),
        replace(base, flags=Flags(opt="O2", visibility="hidden")),
        replace(base, flags=Flags(short_enums=True, pack=1)),
        replace(base, consumers=(Consumer(flags=Flags(short_enums=True)),)),
    ]
    if tc.family == "gcc":
        out.append(replace(base, flags=Flags(abi_version=11)))
    if lang == "c++":
        out.append(replace(base, flags=Flags(cxx11_abi=0)))
    # The baseline once more per non-reference header backend: every operator
    # under clang and the native gcc plugin, not only where the draw lands.
    out.extend(replace(base, header_backend=b) for b in HEADER_BACKENDS[1:])
    return out


def weekly_cells() -> list[Cell]:
    cells: list[Cell] = []
    toolchains, users = build_toolchains(), consumer_toolchains()
    for fam in sorted({t.family for t in toolchains}):
        tc = _newest(fam, toolchains)
        assert tc is not None
        for op, seed in matrix():
            cross = weekly_consumers(op, seed.lang, tc, users)
            for cfg in _weekly_configs(seed.lang, tc, cross, op):
                cells.append(Cell(op, seed, cfg))
    return shard(cells)
