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

"""Parse a Windows binary's headers for the C++ ABI the binary was built with.

A Windows clang defaults to ``*-windows-msvc``; a MinGW clang to
``*-windows-gnu``. The two mangle C++ differently (``?f@@YAHH@Z`` vs
``_Z1fi``) and lay some records out differently, so a header parsed for the
other ABI yields declarations that match none of the binary's exports. castxml
does not have the problem: it parses through the GNU driver it was handed. The
clang frontend took clang's own default instead, so on a Windows runner every
MinGW-built DLL lost its whole declared surface under ``--ast-frontend clang``.

:func:`binary_abi_target_token` reads the ABI off the binary's own exports and
returns the ``--target`` that matches it, or ``None`` to leave the parse
untouched: no Windows default, an explicit target already given, no mangled
C++ export (a C-only DLL), exports of both ABIs, or a default that already
matches. An ``@response-file`` or ``--config=`` may name a target this module
cannot see, and a token appended after it would override it, so either also
leaves the parse untouched. Only the environment (``-gnu``/``-msvc``) changes; the architecture
stays the default's.

On Linux there is one more case, and it needs no exports: the library's compiler
is a GNU cross compiler, which has its target in its name and in no option.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Iterable
from typing import Any

from ...._compiler_options import explicit_target_triple, forwards_response_file
from ....deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ....model.execution_cache import memoized
from ..toolchain import (
    _configured_target_triple,
    _resolved_tool,
    _tool_target_triple,
)

log = logging.getLogger(__name__)

__all__ = [
    "binary_abi_target_token",
    "exported_cxx_abi",
    "with_binary_abi_target",
    "binary_exported_names",
    "binary_abi_tokens",
    "compile_binary_abi_tokens",
    "lacks_binary_abi_target",
    "binary_abi_target_may_apply",
]

ITANIUM = "itanium"
MSVC = "msvc"


def exported_cxx_abi(exported: Iterable[str]) -> str | None:
    """The C++ ABI the exported names are mangled for, or ``None`` when they
    state none (no mangled C++ name) or both."""
    itanium = msvc = False
    for name in exported:
        # 32-bit MinGW prefixes a C symbol with "_", so "__Z" is Itanium too.
        if name.startswith(("_Z", "__Z")):
            itanium = True
        elif name.startswith("?"):
            msvc = True
        if itanium and msvc:
            return None
    return ITANIUM if itanium else MSVC if msvc else None


def _windows_abi(triple: str) -> str | None:
    if "-windows-msvc" in triple:
        return MSVC
    if "-windows-gnu" in triple or "-mingw" in triple:
        return ITANIUM
    return None


@memoized(maxsize=32)
def _default_triple(selected: str, digest: str) -> str | None:
    del digest  # part of the memo key: a replaced binary is re-probed
    return _configured_target_triple(None, (), selected)


def _probe_gnu_triple(probe_cc: str | None) -> str | None:
    if probe_cc is None:
        return None
    try:
        selected, _real, _stat, digest = _resolved_tool(probe_cc)
    except OSError:
        return None
    return _tool_target_triple(selected, digest)


@memoized(maxsize=32)
def _supports(selected: str, digest: str, triple: str) -> bool:
    """Whether this Clang has a backend for *triple*; it has none for ``sh4``."""
    del digest
    command = [selected, f"--target={triple}", "-E", "-x", "c", os.devnull]
    try:
        result = run_bounded(
            command, capture_output=True, text=True, timeout=PROBE_HANG_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode:
        log.warning(
            "Clang cannot read headers for %s, it reads them for this machine: %s",
            triple,
            result.stderr.strip(),
        )
    return result.returncode == 0


def _cross_triple(
    default: str | None, probe_cc: str | None, selected: str, digest: str
) -> str | None:
    """The Linux target of a GNU cross compiler, ``None`` for the host's own.

    ``aarch64-linux-gnu-g++`` takes no ``--target``, so its command line says
    nothing about the processor, and clang would read the headers for the host.

    A bare ``g++`` is only where the system headers come from: it says nothing
    about a selected clang that has another default.
    """
    if probe_cc in (None, "gcc", "g++"):
        return None
    probed = _probe_gnu_triple(probe_cc) or ""
    if default is None or "-linux" not in default or "-linux" not in probed:
        return None
    if _processor(probed) == _processor(default):
        return None
    return probed if _supports(selected, digest, probed) else None


def _processor(triple: str) -> str:
    name = triple.partition("-")[0]
    return "i686" if re.fullmatch(r"i[3-7]86", name) else name


def binary_abi_target_token(
    *,
    clang_bin: str,
    exported: Iterable[str],
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...],
    probe_cc: str | None,
) -> str | None:
    """``--target=<triple>`` for the binary's C++ ABI, or ``None``.

    For an Itanium-ABI binary the triple is *probe_cc*'s own ``-dumpmachine``
    when that GNU driver targets the same architecture's MinGW (its system
    headers are then the right ones), else ``<arch>-w64-windows-gnu``. A cross
    compiler for another Linux processor needs no export to say so.
    """
    if explicit_target_triple(gcc_options, gcc_option_tokens) or forwards_response_file(
        gcc_options, gcc_option_tokens
    ):
        return None
    try:
        selected, _real, _stat, digest = _resolved_tool(clang_bin)
    except OSError:
        return None
    default = _default_triple(selected, digest)
    if cross := _cross_triple(default, probe_cc, selected, digest):
        return f"--target={cross}"
    abi = exported_cxx_abi(exported)
    if abi is None:
        return None
    if default is None or _windows_abi(default) in (None, abi):
        return None
    arch = default.split("-", 1)[0]
    if abi == MSVC:
        return f"--target={arch}-pc-windows-msvc"
    probed = _probe_gnu_triple(probe_cc)
    if probed and probed.split("-", 1)[0] == arch and _windows_abi(probed) == ITANIUM:
        return f"--target={probed}"
    return f"--target={arch}-w64-windows-gnu"


def with_binary_abi_target(
    *,
    clang_bin: str,
    probe_cc: str | None,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...],
    exported: Iterable[str],
) -> tuple[str, ...]:
    """*gcc_option_tokens* plus the binary's ``--target`` when one applies.

    The one place every clang header parse of a binary gets its target: the
    primary snapshot pass and the header-graph attach both call it, so their
    AST cache keys agree. *clang_bin* is the already-resolved frontend and
    *probe_cc* the GNU driver whose ``-dumpmachine`` a MinGW target may take.
    """
    from ...._compiler_options import effective_driver_mode_is_cl
    from ...compiler_driver import is_cl_style_driver_name

    if effective_driver_mode_is_cl(
        is_cl_style_driver_name(clang_bin), gcc_options, gcc_option_tokens
    ):
        return gcc_option_tokens
    token = binary_abi_target_token(
        clang_bin=clang_bin,
        exported=exported,
        gcc_options=gcc_options,
        gcc_option_tokens=gcc_option_tokens,
        probe_cc=probe_cc,
    )
    return gcc_option_tokens if token is None else (*gcc_option_tokens, token)


def binary_exported_names(snap: Any) -> frozenset[str]:
    """*snap*'s binary-exported mangled names, the input
    :func:`with_binary_abi_target` reads the binary's ABI from.

    Only binary-exported names count: a header-only declaration's mangled
    name is clang's own default ABI, and mixing it in would read as "both
    ABIs" and drop the token the primary pass applied. The export table is
    read too, as in the primary pass: a header may declare none of the exports.
    """
    from ....model.export_index import snapshot_export_names
    from ....model.surface_facts import is_binary_exported

    decls = (*snap.declarations.functions, *snap.declarations.variables)
    declared = (d.mangled for d in decls if d.mangled and is_binary_exported(d))
    return snapshot_export_names(snap).union(declared)


def binary_abi_tokens(
    cc: Any, is_c: bool, tokens: tuple[str, ...], exported: frozenset[str]
) -> tuple[str, ...]:
    """*tokens* (already final, deferred include roots included) plus the
    target :func:`with_binary_abi_target` picks for *exported*.

    Appended last, the position the primary pass appends it in, so both
    parses key one AST. Without exports, or without a resolvable clang (a
    castxml-only host), the tokens are returned as they are and the parse
    that follows reports its own failure.
    """
    return compile_binary_abi_tokens(
        "cc" if is_c else "c++",
        gcc_path=cc.gcc_path,
        gcc_prefix=cc.gcc_prefix,
        gcc_options=cc.gcc_options,
        tokens=tokens,
        exported=exported,
    )


def compile_binary_abi_tokens(
    compiler: str,
    *,
    gcc_path: str | None,
    gcc_prefix: str | None,
    gcc_options: str | None,
    tokens: tuple[str, ...],
    exported: Iterable[str],
) -> tuple[str, ...]:
    """*tokens* plus the ``--target`` :func:`with_binary_abi_target` picks for
    *exported*, resolving clang and the GNU probe driver from *compiler*.

    For a clang parse that is not the primary one (castxml's clang side
    passes): without it, a Windows clang parses a MinGW binary's headers --
    and MinGW's libstdc++ -- for its MSVC default, which fails outright, so
    the facts only that pass reads (``noexcept``, constraints, template
    defaults, vector spellings) all read unknown. Without a clang, *tokens*
    are returned unchanged.
    """
    from ....errors import SnapshotError
    from ...compiler_driver import resolve_clang_bin
    from ..sysinc import _resolve_probe_compiler

    try:
        return with_binary_abi_target(
            clang_bin=resolve_clang_bin(compiler, gcc_path, gcc_prefix),
            probe_cc=_resolve_probe_compiler(compiler, gcc_path, gcc_prefix),
            gcc_options=gcc_options,
            gcc_option_tokens=tokens,
            exported=frozenset(exported),
        )
    except (SnapshotError, OSError):
        return tokens


def lacks_binary_abi_target(
    tokens: tuple[str, ...], cc: Any, is_c: bool, exported: frozenset[str]
) -> bool:
    """Whether a parse made with *tokens* missed the target *exported* implies.

    A header-graph prefetch runs before the snapshot exists, so it never has
    the binary's exports; when they imply a ``--target``, its AST is for the
    wrong ABI and the attach must acquire again with the target applied.
    """
    target = binary_abi_tokens(cc, is_c, (), exported)
    return bool(target) and target[-1] not in tokens


def binary_abi_target_may_apply(cc: Any, is_c: bool) -> bool:
    """Whether some binary could make :func:`with_binary_abi_target` add a
    ``--target`` for this compile context: when clang's own default is a Windows
    triple, whose ABI a binary's exports can contradict, or when the configured
    compiler builds for another processor.

    ``False`` when no clang resolves, since then there is no parse to target.
    """
    from ....errors import SnapshotError
    from ...compiler_driver import resolve_clang_bin
    from ..sysinc import _resolve_probe_compiler

    compiler = "cc" if is_c else "c++"
    try:
        clang_bin = resolve_clang_bin(compiler, cc.gcc_path, cc.gcc_prefix)
        selected, _real, _stat, digest = _resolved_tool(clang_bin)
    except (SnapshotError, OSError):
        return False
    if explicit_target_triple(cc.gcc_options, cc.gcc_option_tokens):
        return False
    default = _default_triple(selected, digest)
    if default is not None and _windows_abi(default) is not None:
        return True
    probe_cc = _resolve_probe_compiler(compiler, cc.gcc_path, cc.gcc_prefix)
    return _cross_triple(default, probe_cc, selected, digest) is not None
