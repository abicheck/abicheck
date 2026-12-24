# SPDX-License-Identifier: Apache-2.0
"""The compiler options a clang header command and its ABI probes share."""

from __future__ import annotations

from ...._compiler_options import split_gcc_options
from ...builtin_abi import builtin_layout_options


def parse_option_tokens(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...]
) -> tuple[str, ...]:
    """Match the header command's order so ABI probes see flags like ``-m32``."""
    return (*split_gcc_options(gcc_options or ""), *gcc_option_tokens)


def probe_option_tokens(
    gcc_options: str | None, gcc_option_tokens: tuple[str, ...]
) -> tuple[str, ...]:
    """The header's target and ABI options, for the C builtin-layout probe."""
    return builtin_layout_options(parse_option_tokens(gcc_options, gcc_option_tokens))
