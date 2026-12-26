# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Collect compiler record layouts from a generated sizeof translation unit."""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ....deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ....errors import AstContextAmbiguousError
from ...dpcpp_jobs import run_sycl_prerequisites, sycl_context_replay_jobs
from ..ast_config import _build_clang_header_command
from .record_layout_dump import parse_record_layout_dump, probe_source

log = logging.getLogger(__name__)


def run_builtin_layout_dump(
    clang_bin: str,
    cc_id: str,
    resolved_headers: list[Path],
    extra_includes: list[Path],
    probe_names: list[str],
    *,
    sysroot: Path | None,
    nostdinc: bool,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...],
    force_cpp: bool,
    force_cpp20: bool,
    system_includes: tuple[str, ...],
    sycl_context: str | None = None,
) -> list[dict[str, Any]] | None:
    """Run clang ``-fdump-record-layouts`` over a ``sizeof`` probe TU.

    The exit status is not consulted: a probe clang rejects (an incomplete
    or inaccessible record, or a C spelling that names no record) costs only
    that probe, and every layout clang did dump is the one it computed (the
    shared tail sets ``-ferror-limit=0``, so rejected probes never stop it).
    A fatal error is different: after a header that is not found, clang lays
    records out without the members whose types it could not name.
    Returns ``None`` then, and when the run itself fails or dumps nothing.
    """
    suffix = ".cpp" if force_cpp else ".c"
    with tempfile.NamedTemporaryFile(
        encoding="utf-8", suffix=suffix, mode="w", delete=False
    ) as probe:
        probe_path = Path(probe.name)
    try:
        includes = "".join(f'#include "{h.resolve()}"\n' for h in resolved_headers)
        probe_body = probe_source("", probe_names, c_mode=not force_cpp)
        if sycl_context == "host":
            # The device integration pass also reads this file. It needs the
            # original headers but cannot instantiate host-only record names.
            probe_body = f"#ifndef __SYCL_DEVICE_ONLY__\n{probe_body}#endif\n"
        probe_path.write_text(includes + probe_body, encoding="utf-8")
        full_cmd = _build_clang_header_command(
            clang_bin,
            cc_id,
            extra_includes,
            probe_path,
            sysroot=sysroot,
            nostdinc=nostdinc,
            gcc_options=gcc_options,
            gcc_option_tokens=gcc_option_tokens,
            force_cpp=force_cpp,
            force_cpp20=force_cpp20,
            system_includes=system_includes,
            dpcpp_multi_context=sycl_context is not None,
        )
        cmd = [
            "-fdump-record-layouts" if tok == "-ast-dump=json" else tok
            for tok in full_cmd
        ]
        try:
            with tempfile.TemporaryDirectory(prefix="abicheck-layout-sycl-") as scratch:
                if sycl_context is not None:
                    replay = sycl_context_replay_jobs(
                        cmd,
                        Path(scratch),
                        sycl_context,
                        frontend_flag="-fdump-record-layouts",
                    )
                    if replay is None:
                        log.debug("no unambiguous DPC++ %s layout job", sycl_context)
                        return None
                    if failure := run_sycl_prerequisites(
                        replay, timeout=PROBE_HANG_TIMEOUT_S
                    ):
                        log.debug(
                            "DPC++ layout integration job failed: %s", failure.stderr
                        )
                        return None
                    cmd = replay[-1]
                result = run_bounded(
                    cmd, capture_output=True, text=True, timeout=PROBE_HANG_TIMEOUT_S
                )
        except (subprocess.SubprocessError, OSError, AstContextAmbiguousError) as exc:
            log.debug("clang record-layout dump failed: %s", exc)
            return None
        if re.search(r": fatal error: ", result.stderr or ""):
            log.debug("clang layout run stopped: %s", result.stderr)
            return None
        records = parse_record_layout_dump(result.stdout or "", probe_names)
        if not records:
            log.debug("clang produced no record layouts: %s", result.stderr)
        return records or None
    finally:
        probe_path.unlink(missing_ok=True)
