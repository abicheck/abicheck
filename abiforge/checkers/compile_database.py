# SPDX-License-Identifier: Apache-2.0
"""Run the CLI dump pipeline with a real compile database as L2 input."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from abicheck.model.snapshot import AbiSnapshot


def database_snapshot(
    root: Path,
    driver: str,
    cpp: bool,
    side: str,
    *,
    options: tuple[str, ...] = (),
    build_info: Path | None = None,
    library_name: str = "lib.so",
) -> AbiSnapshot:
    from abicheck.compile_context import CompileContext
    from abicheck.workflows.dump.request import (
        DumpExecutionOptions,
        execute_dump_request,
        resolve_dump_request,
    )
    from abicheck.workflows.request_inputs import InputSpec
    from abicheck.workflows.service_requests import DumpRequest

    request = DumpRequest(
        input=InputSpec(
            path=root / library_name,
            headers=(root / "api.h",),
            version=side,
            build_info=build_info,
            compile=CompileContext(
                gcc_path=driver, frontend="clang", gcc_option_tokens=options
            ),
        ),
        lang="c++" if cpp else "c",
        lang_explicit=True,
        frontend="clang",
    )
    return execute_dump_request(
        resolve_dump_request(request),
        options=DumpExecutionOptions(compile_db=root / "compile_commands.json"),
    ).snapshot
