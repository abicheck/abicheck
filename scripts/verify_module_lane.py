# SPDX-License-Identifier: Apache-2.0
"""Verification steps for standalone binary modules."""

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
                "-m",
                "integration",
                "--tb=short",
                "-q",
                "-rs",
            ),
            profiles,
            env_defaults={"ABICHECK_MIN_EXECUTED": "5"},
            precondition=_need_linux_and_all_bins("llvm-as", "gfortran"),
            description="LLVM bitcode and GNU Fortran module CLI integrations",
        ),
    )
