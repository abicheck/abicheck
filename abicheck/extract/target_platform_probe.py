# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Run the compiler probe behind :mod:`.target_platform` (the pure part)
for a header-AST parse, as ``dumper_toolchain._stamp_ast_parser`` records it.
"""

from __future__ import annotations

import subprocess
from collections.abc import Hashable
from pathlib import Path
from tempfile import TemporaryDirectory

from .._compiler_options import split_gcc_options
from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..errors import SnapshotError
from ..model.call_interface import CLANG_VECTOR_TARGET_FLAGS
from ..model.execution_cache import memoized, path_witness
from .build.compile_db_flags import has_vector_selection
from .builtin_abi import sysv_long_double_from_macros
from .castxml_compiler_emulation import emulation_arguments
from .dpcpp_jobs import sycl_context_replay_jobs
from .target_platform import (
    effective_triple,
    explicit_target,
    platform_from_macros,
    target_platform_metadata,
)


def recorded_target_platform(
    metadata: dict[str, str],
    producer: str,
    executable: str,
    dialect: str | None,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...],
    target_triple: str | None,
    cxx: bool,
    *,
    frontend_context: str | None = None,
) -> dict[str, str]:
    """The parse's effective target platform (``extract.target_platform``):
    clang probes itself; castxml probes its emulated compiler with the
    arguments castxml forwards to it. MSVC dialect: nothing recorded."""
    try:
        args = [*split_gcc_options(gcc_options or ""), *gcc_option_tokens]
    except ValueError:
        return {}
    cc = executable if producer == "clang" else metadata.get("compiler_selected")
    if not cc or dialect != "gnu":
        return {}
    if producer == "clang" and frontend_context == "device":
        platform = _probe_sycl_device_platform(cc, tuple(args), cxx)
        return {**platform, "target_frontend_context": "device"} if platform else {}
    probe_args = args
    if producer != "clang":
        probe_args = emulation_arguments(args, cc_bin=cc, cc_id=dialect)
        requested = explicit_target(args)
        if (
            requested
            and explicit_target(probe_args) is None
            and requested != metadata.get("compiler_target_triple")
        ):
            # The CastXML parser still receives the explicit target. Host
            # compiler macros cannot establish properties of that target.
            return target_platform_metadata(requested, None, None)
    width, endian = _probe_target_platform(cc, tuple(probe_args), cxx)
    resolved = target_triple or metadata.get("compiler_target_triple")
    platform = target_platform_metadata(
        effective_triple(resolved, args, width), width, endian
    )
    if width == 64 and endian == "little":
        macros = frozenset(
            _probe_target_macros(cc, tuple(probe_args), cxx).splitlines()
        )
        platform.update(_sysv_scalar_encodings(macros, cxx))
        platform.update(_clang_vector_metadata(macros, probe_args, producer, cxx))
    return platform


def _clang_vector_metadata(
    macros: frozenset[str], args: list[str], producer: str, cxx: bool
) -> dict[str, str]:
    if cxx and producer != "clang":
        return {}
    width = _clang_sysv_vector_width(macros)
    if not width:
        return {}
    metadata = {"clang_sysv_vector_register_bytes": str(width)}
    if has_vector_selection(args):
        metadata[CLANG_VECTOR_TARGET_FLAGS] = "explicit"
    return metadata


def _sysv_scalar_encodings(macros: frozenset[str], cxx: bool) -> dict[str, str]:
    sysv = {"#define __linux__ 1", "#define __x86_64__ 1", "#define __LP64__ 1"}
    if not sysv <= macros:
        return {}
    encodings = {
        "sysv_plain_char_encoding": (
            "unsigned" if "#define __CHAR_UNSIGNED__ 1" in macros else "signed"
        )
    }
    encoding = None if cxx else sysv_long_double_from_macros(macros)
    if encoding is not None:
        for size in ("8", "16"):
            if f"#define __SIZEOF_LONG_DOUBLE__ {size}" in macros:
                encodings["sysv_long_double_encoding"] = encoding.value
                encodings["sysv_long_double_bytes"] = size
                break
    return encodings


def _option_file_contents(args: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """Content witness of every ``@response-file``/``--config=`` file in
    *args*: the compiler reads them at probe time, so a rewrite in place --
    same path, different flags -- must invalidate the memo. Nested
    ``@file`` references inside them are followed (bounded)."""
    import hashlib
    from pathlib import Path

    out: list[tuple[str, str]] = []
    pending = [
        a[1:] if a.startswith("@") else a.split("=", 1)[1]
        for a in args
        if (a.startswith("@") and len(a) > 1) or a.startswith("--config=")
    ]
    seen: set[str] = set()
    while pending and len(seen) < 64:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        try:
            data = Path(name).read_bytes()
        except OSError:
            out.append((name, ""))
            continue
        out.append((name, hashlib.sha256(data).hexdigest()))
        try:
            nested = split_gcc_options(data.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        pending.extend(t[1:] for t in nested if t.startswith("@") and len(t) > 1)
    return tuple(sorted(out))


def _probe_witness(cc: str, args: tuple[str, ...], cxx: bool) -> Hashable:  # noqa: ARG001 -- memoized witness mirrors the probe's signature
    return (path_witness(cc), _option_file_contents(args))


@memoized(maxsize=32, witness=_probe_witness)
def _probe_target_platform(
    cc: str, args: tuple[str, ...], cxx: bool
) -> tuple[int | None, str | None]:
    """``(pointer_width, endianness)`` *cc* predefines under *args*."""
    return platform_from_macros(_probe_target_macros(cc, args, cxx))


@memoized(maxsize=32, witness=_probe_witness)
def _probe_target_macros(cc: str, args: tuple[str, ...], cxx: bool) -> str:
    cmd = [cc, *args, "-E", "-dM", "-x", "c++" if cxx else "c", "-"]
    try:
        r = run_bounded(
            cmd, input="", capture_output=True, text=True, timeout=PROBE_HANG_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout if r.returncode == 0 else ""


def _clang_sysv_vector_width(definitions: frozenset[str]) -> int | None:
    required = ("__clang__", "__linux__", "__x86_64__", "__LP64__", "__SSE2__")
    if any(f"#define {name} 1" not in definitions for name in required):
        return None
    if "#define __AVX512F__ 1" in definitions:
        return 64
    return 32 if "#define __AVX__ 1" in definitions else 16


@memoized(maxsize=32, witness=_probe_witness)
def _probe_sycl_device_platform(
    cc: str, args: tuple[str, ...], cxx: bool
) -> dict[str, str]:
    """Read the target and predefines of the selected SYCL cc1 device job."""
    try:
        with TemporaryDirectory(prefix="abicheck-sycl-platform-") as directory:
            scratch = Path(directory)
            source = scratch / ("empty.cpp" if cxx else "empty.c")
            source.touch()
            replay = sycl_context_replay_jobs(
                [cc, *args, "-fsyntax-only", "-Xclang", "-ast-dump=json", str(source)],
                scratch,
                "device",
            )
            if not replay or "-triple" not in replay[-1][:-1]:
                return {}
            selected = replay[-1]
            triple = selected[selected.index("-triple") + 1]
            preprocess = [
                flag
                for flag in selected[:-1]
                if flag not in ("-fsyntax-only", "-ast-dump=json")
            ]
            try:
                result = run_bounded(
                    [*preprocess, "-E", "-dM", selected[-1]],
                    capture_output=True,
                    text=True,
                    timeout=PROBE_HANG_TIMEOUT_S,
                )
            except (OSError, subprocess.TimeoutExpired):
                return target_platform_metadata(triple, None, None)
    except (OSError, subprocess.TimeoutExpired, SnapshotError):
        return {}
    width, endian = (
        platform_from_macros(result.stdout) if result.returncode == 0 else (None, None)
    )
    return target_platform_metadata(triple, width, endian)
