# SPDX-License-Identifier: Apache-2.0
"""Acquire the regular Clang AST for a constraint-only header snapshot."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from ....errors import ValidationError
from ...compiler_driver import resolve_clang_bin
from ...declaration_provenance import build_public_set
from ...public_include_roots import public_include_roots
from ..toolchain import _configured_target_triple, _stamp_ast_parser
from .backend import clang_header_dump


def capture_constraint_parser(
    headers: list[Path],
    extra_includes: list[Path],
    *,
    backend: str,
    compiler: str,
    gcc_path: str | None,
    gcc_prefix: str | None,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...],
    sysroot: Path | None,
    nostdinc: bool,
    lang: str | None,
    exported_dynamic: set[str],
    exported_static: set[str],
    public_header_paths: list[str],
    public_dir_paths: list[str],
    extra_hash_dirs: tuple[Path, ...],
    frontend_context: str,
    pruning_header_roots: tuple[str, ...],
    no_binary_evidence: bool,
) -> SimpleNamespace:
    """Keep the AST, public scope and toolchain facts used by the constraint reader."""
    if (
        backend != "clang"
        or not no_binary_evidence
        or exported_dynamic
        or exported_static
    ):
        raise ValidationError(
            "constraint-only capture requires Clang header inputs without a binary"
        )
    root, context, cxx = clang_header_dump(
        headers,
        extra_includes,
        compiler=compiler,
        gcc_path=gcc_path,
        gcc_prefix=gcc_prefix,
        gcc_options=gcc_options,
        gcc_option_tokens=gcc_option_tokens,
        sysroot=sysroot,
        nostdinc=nostdinc,
        lang=lang,
        extra_hash_dirs=extra_hash_dirs,
        frontend_context=frontend_context,
        pruning_header_roots=pruning_header_roots,
        record_probes=False,
        cache_ast=False,
    )
    include_roots = public_include_roots(
        public_header_paths, public_dir_paths, extra_includes
    )
    files, dirs, have_scope = build_public_set(
        public_header_paths, [*public_dir_paths, *include_roots]
    )
    parser = SimpleNamespace(
        _root=root,
        _pub_header_segs=files,
        _pub_dir_segs=dirs,
        _have_public_set=have_scope,
        _abicheck_frontend_context_kind=context,
    )
    clang = resolve_clang_bin(compiler, gcc_path, gcc_prefix)
    _stamp_ast_parser(
        parser,
        producer="clang",
        executable=clang,
        compiler=compiler,
        gcc_path=gcc_path,
        gcc_prefix=gcc_prefix,
        gcc_options=gcc_options,
        gcc_option_tokens=gcc_option_tokens,
        resolved_force_cpp=cxx,
        target_triple=_configured_target_triple(gcc_options, gcc_option_tokens, clang),
        frontend_context=context,
    )
    return parser
