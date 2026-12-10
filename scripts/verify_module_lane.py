# SPDX-License-Identifier: Apache-2.0
"""Focused verification for integration tests that invoke the CLI."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from verify_preconditions import _need_linux_and_all_bins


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
                "tests/test_llvm_bitcode_cli.py",
                "tests/test_fortran_module.py",
                "tests/test_clang_partial_specialization_patterns.py",
                "tests/test_embedded_aggregate_cli.py",
                "tests/test_friend_template_grants.py",
                "tests/test_internal_namespace_template_base_gap_integration.py",
                "tests/test_unnamed_enum_cli.py",
                "tests/test_sycl_device_images.py",
                "tests/test_sycl_spirv_linkage.py",
                "-m",
                "integration",
                "--tb=short",
                "-q",
                "-rs",
            ),
            profiles,
            env_defaults={"ABICHECK_MIN_EXECUTED": "5"},
            precondition=_need_linux_and_all_bins(
                "llvm-as", "gfortran", "clang++", "g++", "spirv-as", "spirv-val"
            ),
            description="Standalone modules, SYCL images and header extraction CLI tests",
        ),
    )
