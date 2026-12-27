# SPDX-License-Identifier: Apache-2.0
"""Read the active macro stream with the original Clang parse command."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from ...._compiler_options import clang_ast_dump_tail
from ....deadline import run_bounded
from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text
from ..castxml.function_type_cc import file_mentions_calling_convention
from ..convention_macros import CONVENTION_MACROS, convention_macros
from ..macro_constants import MACRO_TABLE, observe


def record_integer_macros(
    root: dict[str, Any],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    manifest: cache_dep_manifest.DepManifest,
    *,
    integers: bool = True,
) -> None:
    """Record the macros the headers define, and what each
    calling-convention macro stands for."""
    integers = integers and bool(headers) and MACRO_TABLE not in root
    # One run serves both, so asking for the macros asks for both.
    conventions = CONVENTION_MACROS not in root and (
        integers or any(file_mentions_calling_convention(str(h)) for h in headers)
    )
    if not integers and not conventions:
        return
    try:
        with TemporaryDirectory(prefix="abicheck-macros-") as scratch:
            source = Path(scratch) / "aggregate.h"
            source.write_text(clang_aggregate_text(headers), encoding="utf-8")
            argv = command(source)
            tail = clang_ast_dump_tail(str(source))
            if argv[-len(tail) :] != tail:
                return
            result = run_bounded(
                [*argv[: -len(tail)], "-E", "-dD", str(source)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode or not cache_dep_manifest.verify(manifest):
                cache_dep_manifest.note_uncacheable()
                return
            if conventions and (table := convention_macros(result.stdout)):
                root[CONVENTION_MACROS] = table
            if integers and (payload := observe(result.stdout, *headers)):
                root[MACRO_TABLE] = payload
    except (OSError, subprocess.SubprocessError, UnicodeError):
        cache_dep_manifest.note_uncacheable()
