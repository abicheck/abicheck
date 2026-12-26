# SPDX-License-Identifier: Apache-2.0
"""Ask Clang to lower header declarations without generating a call or running them."""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ...._compiler_options import clang_ast_dump_tail
from ....deadline import run_bounded
from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text


def address_ir(
    headers: list[Path],
    command: Callable[[Path], list[str]],
    manifest: cache_dep_manifest.DepManifest,
    names: Iterable[str],
    *,
    cpp: bool,
) -> str | None:
    prefix = f"__abicheck_address_{uuid4().hex}_"
    anchors = [
        f"#if !defined({name.split('::')[-1]})\n"
        f"__attribute__((used)) __typeof__(&{name}) {prefix}{index} = &{name};\n"
        "#endif\n"
        for index, name in enumerate(names)
    ]
    try:
        with TemporaryDirectory(prefix="abicheck-address-") as scratch:
            source = Path(scratch) / ("addresses.cpp" if cpp else "addresses.c")
            source.write_text(
                clang_aggregate_text(headers) + "".join(anchors), encoding="utf-8"
            )
            cmd = command(source)
            tail = clang_ast_dump_tail(str(source))
            if cmd[-len(tail) :] != tail:
                return None
            result = run_bounded(
                [*cmd[: -len(tail)], "-S", "-emit-llvm", str(source), "-o", "-"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode or not cache_dep_manifest.verify(manifest):
                cache_dep_manifest.note_uncacheable()
                return None
            return result.stdout if isinstance(result.stdout, str) else None
    except (OSError, subprocess.SubprocessError, UnicodeError):
        cache_dep_manifest.note_uncacheable()
    return None
