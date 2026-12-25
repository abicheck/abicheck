# SPDX-License-Identifier: Apache-2.0
"""Focused verification for integration tests that invoke the CLI."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from typing import Any

from verify_preconditions import _need_bins, _need_linux_and_all_bins

# Run by `standalone-module-coverage`, whose tools CI installs on one shard. On
# Linux the `integration` step leaves them to it.
STANDALONE_MODULE_FILES = (
    "tests/test_abiforge_elf_export_accounting.py",
    "tests/test_abiforge_pypi_constraint_plan.py",
    "tests/test_dwarf_callable_signatures.py",
    "tests/test_dwarf_member_functions.py",
    "tests/test_llvm_bitcode_cli.py",
    "tests/test_fortran_module.py",
    "tests/test_clang_partial_specialization_patterns.py",
    "tests/test_concept_constraints_l2.py",
    "tests/test_embedded_aggregate_cli.py",
    "tests/test_friend_template_grants.py",
    "tests/test_internal_namespace_template_base_gap_integration.py",
    "tests/test_unnamed_enum_cli.py",
    "tests/test_rust_cdylib_integration.py",
    "tests/test_sycl_device_images.py",
    "tests/test_sycl_spirv_linkage.py",
    "tests/test_template_acceptance.py",
    "tests/test_wheel_include_root.py",
)

# Integration files that read a PE or Mach-O file, drive the host's own
# compiler, or handle its paths. A pull request's macOS and Windows legs run
# these; the rest of the lane repeats Linux's checks there and runs nightly.
PLATFORM_INTEGRATION_FILES = (
    "tests/test_abiforge_build_flag_carrier.py",
    "tests/test_abiforge_mingw_import_contract.py",
    "tests/test_archive_graph.py",
    "tests/test_build_source_cli.py",
    "tests/test_capture_baselines.py",
    "tests/test_clang_type_evidence.py",
    "tests/test_cli_compare_added_public_header_live.py",
    "tests/test_cli_compare_removed_public_header_live.py",
    "tests/test_driver_tu_declared_order.py",
    "tests/test_macho_abiforge_cells.py",
    "tests/test_macho_real_dylib_layout.py",
    "tests/test_pe_macho_header_binding_integration.py",
    "tests/test_pe_read_forces_no_collection.py",
    "tests/test_toolchain_probe.py",
    "tests/test_type_graph_roles.py",
)


def standalone_module_ignores() -> tuple[str, ...]:
    """What the `integration` step leaves to `standalone-module-coverage`.

    Nothing off Linux, where that step does not run.
    """
    if not sys.platform.startswith("linux"):
        return ()
    return tuple(f"--ignore={path}" for path in STANDALONE_MODULE_FILES)


def standalone_module_tools() -> tuple[str, ...]:
    """The tools `standalone-module-coverage` requires.

    ``ABICHECK_MODULE_TOOLS_OPTIONAL`` keeps the compilers alone, for a lane
    that tests another tool: a test whose own tool is missing then skips.
    """
    compilers = ("clang++", "g++")
    if os.environ.get("ABICHECK_MODULE_TOOLS_OPTIONAL"):
        return compilers
    return ("llvm-as", "gfortran", *compilers, "spirv-as", "spirv-val")


def module_lane_steps(
    step: Callable[..., Any],
    py: Callable[..., tuple[str, ...]],
    profiles: frozenset[str],
) -> tuple[Any, ...]:
    return (
        step(
            "standalone-module-coverage",
            py(
                "pytest",
                *STANDALONE_MODULE_FILES,
                "-m",
                "integration",
                "--tb=short",
                "-q",
                "-rs",
            ),
            profiles,
            env_defaults={"ABICHECK_MIN_EXECUTED": "5"},
            precondition=_need_linux_and_all_bins(*standalone_module_tools()),
            description="Archive, debug, standalone module, SYCL and header CLI tests",
        ),
        step(
            "integration-platform",
            py(
                "pytest",
                *PLATFORM_INTEGRATION_FILES,
                "-m",
                "integration and not abiforge_full and not libabigail and not abicc and not msvc",
                "--tb=short",
                "--durations=30",
            ),
            profiles,
            env_defaults={"ABICHECK_MIN_EXECUTED": "10"},
            precondition=_need_bins("castxml"),
            description="Integration tests whose result depends on the host platform",
        ),
        step(
            "intel-fortran-module",
            py(
                "pytest",
                "tests/test_fortran_module.py::test_fortran_module_comparison_live_and_stored",
                "--tb=short",
                "-q",
                "-rs",
            ),
            profiles,
            env_defaults={"ABICHECK_MIN_EXECUTED": "1"},
            precondition=_need_linux_and_all_bins("ifx"),
            description="Intel Fortran module comparison with the ifx compiler",
        ),
    )
