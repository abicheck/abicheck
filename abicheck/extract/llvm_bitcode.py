# SPDX-License-Identifier: Apache-2.0
"""Read bitcode without running its code or loading LLVM into the checker."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from ctypes.util import find_library
from pathlib import Path
from typing import cast

from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..errors import SnapshotError
from ..model.llvm_bitcode import LlvmBitcodeModule
from ..storage.llvm_bitcode_facts import decode_llvm_bitcode


def _library_candidates() -> tuple[str, ...]:
    configured = os.environ.get("ABICHECK_LLVM_LIBRARY")
    if configured:
        return (configured,)
    return tuple(
        dict.fromkeys(
            lib
            for name in (
                "LLVM-23",
                "LLVM-22",
                "LLVM-21",
                "LLVM-20",
                "LLVM-19",
                "LLVM-18",
                "LLVM-17",
                "LLVM",
            )
            if (lib := find_library(name))
        )
    )


def read_llvm_bitcode(path: Path) -> LlvmBitcodeModule:
    data = _worker_output(path)
    try:
        return decode_llvm_bitcode(json.loads(data))
    except (ValueError, TypeError) as exc:
        raise SnapshotError(f"Unreadable LLVM bitcode inventory: {exc}") from exc


def _worker_output(path: Path) -> str:
    libraries = _library_candidates()
    if not libraries:
        raise SnapshotError(
            "LLVM bitcode requires libLLVM. Set ABICHECK_LLVM_LIBRARY to the matching library."
        )
    failures = []
    for library in libraries:
        try:
            result = run_bounded(
                [
                    sys.executable,
                    "-m",
                    "abicheck.extract.llvm_bitcode_reader",
                    library,
                    str(path.resolve()),
                ],
                timeout=PROBE_HANG_TIMEOUT_S,
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                return cast("str", result.stdout)
            failures.append(
                f"{library}: {result.stderr.strip()[-500:] or f'exit {result.returncode}'}"
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            failures.append(f"{library}: {exc}")
    raise SnapshotError("Cannot read LLVM bitcode: " + "; ".join(failures))
