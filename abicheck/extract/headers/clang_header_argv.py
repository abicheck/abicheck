# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Clang header-AST argv for the L2 aggregate parse (ADR-061 extract layer).

The L2 header backend has no :class:`~abicheck.buildsource.build_evidence.CompileUnit`,
so its include directories and pass-through options are typed here as
:class:`HeaderCompileContext` and rendered by :func:`render_clang_header_argv`.
``extract`` may not import ``buildsource`` (architecture/modules.yaml), so the
renderer lives beside its only caller rather than in the compile-invocation model.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from ..._compiler_options import (
    clang_ast_dump_tail,
    has_explicit_std,
    split_gcc_options,
)
from ...header_utils import drop_include_tokens_duplicating_paths
from ...model.option_macros import gcc_sized_deallocation
from ..compiler_driver import needs_sycl_host_only, sycl_host_selector
from ..openmp_header import with_omp_header
from ..target_cpu import known_target_cpu


@dataclass(frozen=True)
class HeaderCompileContext:
    """The clang header-AST argv inputs for one L2 aggregate parse.

    The L2 header backend has no :class:`~..build_evidence.CompileUnit`: its
    include directories (already resolved by the header compile context) and
    pass-through options arrive as these typed fields. The renderer is
    :func:`render_clang_header_argv`.
    """

    cc_bin: str
    extra_includes: tuple[Path, ...] = ()
    sysroot: Path | None = None
    nostdinc: bool = False
    gcc_options: str | None = None
    gcc_option_tokens: tuple[str, ...] = ()
    force_cpp: bool = False
    force_cpp20: bool = False
    system_includes: tuple[str, ...] = ()
    dpcpp_multi_context: bool = False
    dpcpp_host_context: bool = False


def _reads_a_pch(cmd: list[str]) -> bool:
    """Whether Clang loads its own PCH file for an ``-include`` of *cmd*.

    ``-include a.h`` reads ``a.h.pch`` or ``a.h.gch`` when there is one. That
    file fixes the language settings of the parse; GCC's own is ignored.
    """
    for option, header in zip(cmd, cmd[1:]):
        if option != "-include":
            continue
        for suffix in (".pch", ".gch"):
            pch = Path(header + suffix)
            if pch.is_dir():
                return True
            with suppress(OSError), pch.open("rb") as stream:
                if stream.read(4) == b"CPCH":
                    return True
    return False


def _forwarded_language_selected(tokens: list[str]) -> bool:
    """Whether the last forwarded ``-x`` (separate or joined) selects a
    language; a later ``-x none`` resets the selection."""
    language: str | None = None
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "-x" and index + 1 < len(tokens):
            language = tokens[index + 1]
            index += 2
            continue
        if token.startswith("-x") and len(token) > 2:
            language = token[2:]
        index += 1
    return language not in (None, "none")


def render_clang_header_argv(
    context: HeaderCompileContext, agg_path: Path
) -> list[str]:
    """Build the ``clang -ast-dump=json`` command for the aggregate header.

    Mirrors :func:`_build_castxml_command`'s flag handling (includes, sysroot,
    ``-nostdinc``, pass-through options, C-vs-C++ language mode and the C++20
    bump) so the clang backend parses the same TU under the same context.
    ``-fsyntax-only``/``-ferror-limit=0`` keeps parsing past recoverable
    errors so a single bad decl does not blank the whole dump.

    ``system_includes`` are host-compiler-probed system dirs (see
    :func:`_probe_gnu_system_includes`) injected as ``-isystem`` so clang
    finds the same libstdc++/libc headers castxml gets via
    ``--castxml-cc-gnu``. Emitted **last** (after the user's ``-I`` and
    pass-through ``--compiler-option``) so a user-supplied
    ``-isystem`` for a cross/hermetic SDK wins. Skipped under ``-nostdinc``.

    On an Intel oneAPI driver, ``-fsycl-host-only`` is appended per
    :func:`needs_sycl_host_only` (PR #643) -- skipped when
    ``dpcpp_multi_context`` is set, since that request wants both passes.

    ``dpcpp_host_context`` requests the same SYCL-enabled host compilation
    directly, rather than producing a complete device AST only to frame and
    discard it. ``dpcpp_multi_context`` (ADR-050 D5, G32 Phase D) adds ``-fsycl -v``
    when *cc_bin* is DPC++-capable (:func:`is_dpcpp_family_binary`) --
    ``-fsycl`` splits the driver into a host + one-or-more-device
    compilation passes, and ``-v`` emits the ``-cc1 ... -triple <T> ...
    -fsycl-is-(host|device)`` stderr lines :mod:`abicheck.sycl_context`
    needs to correlate each stdout document back to a host/device ``kind``.
    """
    cmd = [context.cc_bin]
    for inc in context.extra_includes:
        cmd += ["-I", str(inc)]
    if context.sysroot:
        cmd += [f"--sysroot={context.sysroot.as_posix()}"]
    if context.nostdinc:
        cmd += ["-nostdinc"]
    if context.gcc_options:
        cmd += split_gcc_options(context.gcc_options)
    # Repeatable --compiler-option: one literal argument each (no shlex split).
    # Dropped when an entry duplicates a directory already emitted above via
    # `extra_includes` — see `drop_include_tokens_duplicating_paths`'s own
    # docstring for why this can otherwise happen and what it broke.
    cmd += drop_include_tokens_duplicating_paths(context.gcc_option_tokens, cmd)
    if context.dpcpp_host_context:
        if "-fsycl" not in cmd:
            cmd.append("-fsycl")
        selector = sycl_host_selector(cmd)
        if selector not in cmd:
            cmd.append(selector)
    elif not context.dpcpp_multi_context and needs_sycl_host_only(context.cc_bin, cmd):
        cmd.append(sycl_host_selector(cmd))
    # Auto-probed host system dirs go *after* the user's pass-through flags, so a
    # user-supplied -isystem (cross/hermetic SDK) keeps higher priority (Codex review).
    for sysinc in context.system_includes:
        cmd += ["-isystem", sysinc]
    explicit_std = has_explicit_std(context.gcc_options, context.gcc_option_tokens)
    # The language is always selected explicitly, whether or not the build
    # supplied its own ``-std``: the default driver is ``clang++``, which reads a
    # ``.h`` aggregate as ``c++-header``, so a C build's ``-std=gnu11`` from a
    # compile database was rejected ("not allowed with 'C++'") when ``-x`` was
    # only emitted alongside the default standard. Likewise the C→C++ retry
    # reuses a ``.h`` aggregate a C driver would read as C. Only the default
    # standard is conditional; gnu++20 only when C++20 syntax was detected.
    # A language the build itself forwards (``-x objective-c++``) is kept when
    # it also set the standard: appending ours after it would override it.
    keep_forwarded = explicit_std and _forwarded_language_selected(cmd)
    if not context.force_cpp:
        if not keep_forwarded:
            cmd += ["-x", "c"]
        if not explicit_std:
            cmd += ["-std=gnu11"]
    else:
        if not keep_forwarded:
            cmd += ["-x", "c++"]
        if not explicit_std and context.force_cpp20:
            cmd += ["-std=gnu++20"]
        if "clang-cl" not in Path(context.cc_bin).name and not _reads_a_pch(cmd):
            cmd += gcc_sized_deallocation(cmd)
    if context.dpcpp_multi_context:
        cmd += ["-fsycl", "-v"]
    cmd = known_target_cpu(cmd, context.cc_bin)
    cmd = with_omp_header(cmd, context.cc_bin)
    cmd += clang_ast_dump_tail(str(agg_path))
    return cmd
