# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Ask the selected compiler for non-fixed enum representations, without running code."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....dumper_ast_config_cpp20 import _detect_cpp20_headers
from ....model.identity import Anonymous, LocalToFunction, Record
from ... import cache_dep_manifest
from ...path_aliases import absolutize_include_roots
from ..ast_config import _build_clang_header_command, clang_aggregate_text
from ..backend_protocol import HeaderParseRequest
from ..sysinc import _resolve_clang_system_includes
from .ast_inner import MalformedClangAstError, ast_inner
from .context import _Decl, is_builtin_file

_TYPES = (
    "char",
    "signed char",
    "unsigned char",
    "short",
    "unsigned short",
    "int",
    "unsigned int",
    "long",
    "unsigned long",
    "long long",
    "unsigned long long",
)
_PREFIX = "__abicheck_enum_representation_"
_DIAGNOSTIC_ERROR = re.compile(r"(?:^|: )(?:fatal )?error: ")
_UNSUPPORTED_SCOPE_TOKEN = re.compile(r"[^A-Za-z0-9_:<>, \t]")
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*", re.ASCII)
log = logging.getLogger(__name__)


def _cpp_enum_type(entry: _Decl) -> tuple[str, tuple[str, ...]]:
    name = entry.node.get("name")
    if name:
        return "::" + "::".join((*entry.scope, name)), ()
    # A public C++ enumerator has the enum's actual type.
    if entry.access in ("private", "protected") or any(
        isinstance(segment, (Anonymous, LocalToFunction))
        or isinstance(segment, Record)
        and segment.access in ("private", "protected")
        for segment in entry.scope_path
    ):
        return "", ()
    owner = "::".join(entry.scope)
    specialized = not all(part.isidentifier() for part in entry.scope)
    if entry.in_template or specialized:
        if "<" not in owner or _UNSUPPORTED_SCOPE_TOKEN.search(owner):
            return "", ()
    for child in ast_inner(entry.node):
        if isinstance(child, dict) and child.get("kind") == "EnumConstantDecl":
            name = child.get("name", "")
            if name.isidentifier() and not name.startswith("__"):
                if specialized:
                    # Instantiations reached through the primary template
                    # retain in_template too. The enumerator's canonical
                    # type must name this exact concrete owner.
                    enum_type = (child.get("type") or {}).get("qualType", "")
                    if not isinstance(enum_type, str) or not enum_type.startswith(
                        f"{owner}::("
                    ):
                        return "", ()
                qualified = "::".join((*entry.scope, name))
                identifiers = (
                    tuple(dict.fromkeys(_IDENTIFIER.findall(owner)))
                    if specialized
                    else entry.scope
                )
                return f"decltype(::{qualified})", (*identifiers, name)
    return "", ()


def _only_probe_access_errors(stderr: str, source: Path, probe_lines: range) -> bool:
    """Recognize access rejections confined to the generated probe expressions."""
    access_error = re.compile(
        rf"^{re.escape(str(source))}:(\d+):\d+: error: "
        r".+ is a (?:private|protected) member of .+"
    )
    errors = [line for line in stderr.splitlines() if _DIAGNOSTIC_ERROR.search(line)]
    for error in errors:
        match = access_error.fullmatch(error)
        if match is None or int(match[1]) not in probe_lines:
            return False
    return bool(errors)


def probe_enum_types(
    request: HeaderParseRequest,
    enums: list[_Decl],
    *,
    clang_bin: str,
    force_cpp: bool,
    run_ast: Callable[..., Any],
) -> dict[str, str]:
    """Return AST declaration id -> compiler-confirmed underlying integer type.

    C's generic selection matches an enum's compatible integer type; C++'s
    underlying-type builtin supplies the exact type. The same target, language,
    includes and ABI flags as the original parse apply. No host executable is
    built or run, so cross compilation is supported. One batched pass per dump.
    """
    selected: list[_Decl] = []
    probes = []
    for entry in enums:
        if entry.node.get("fixedUnderlyingType") or is_builtin_file(entry.file):
            continue
        name, identifiers = (
            _cpp_enum_type(entry) if force_cpp else (entry.node.get("name"), ())
        )
        if not name:
            continue
        if force_cpp:
            expr = (
                "".join(
                    f"__is_same(__underlying_type({name}), {t}) ? {j} : "
                    for j, t in enumerate(_TYPES, 1)
                )
                + "0"
            )
        else:
            expr = (
                "_Generic((enum "
                + name
                + ")0, "
                + ", ".join(f"{t}: {j}" for j, t in enumerate(_TYPES, 1))
                + ", default: 0)"
            )
        probe = f"enum {{ {_PREFIX}{len(selected)} = {expr} }};\n"
        if identifiers:
            # Macros visible after the include must not redirect the probe
            # to an unrelated declaration.
            condition = " && ".join(f"!defined({part})" for part in identifiers)
            probe = f"#if {condition}\n{probe}#endif\n"
        probes.append(probe)
        selected.append(entry)
    if not selected:
        return {}
    system_includes = _resolve_clang_system_includes(
        request.compiler,
        gcc_path=request.gcc_path,
        gcc_prefix=request.gcc_prefix,
        sysroot=request.sysroot,
        nostdinc=request.nostdinc,
        force_cpp=force_cpp,
        gcc_options=request.gcc_options,
        gcc_option_tokens=request.gcc_option_tokens,
    )
    paths: list[Path] = []
    aggregate = clang_aggregate_text(request.headers)
    first_probe_line = aggregate.count("\n") + 1
    with tempfile.NamedTemporaryFile(
        encoding="utf-8", suffix=".cpp" if force_cpp else ".c", mode="w", delete=False
    ) as source:
        source.write(aggregate + "".join(probes))
        path = Path(source.name)
    try:
        cmd = _build_clang_header_command(
            clang_bin,
            "gnu",
            absolutize_include_roots(list(request.extra_includes)),
            path,
            sysroot=request.sysroot,
            nostdinc=request.nostdinc,
            gcc_options=request.gcc_options,
            gcc_option_tokens=request.gcc_option_tokens,
            force_cpp=force_cpp,
            force_cpp20=force_cpp and _detect_cpp20_headers(request.headers),
            system_includes=system_includes,
        )
        cmd.extend(["-Xclang", "-ast-dump-filter", "-Xclang", _PREFIX])
        run = run_ast(cmd, timeout=120, on_created=paths.append)
        if not paths:
            cache_dep_manifest.note_uncacheable()
            return {}
        text = paths[-1].read_text(encoding="utf-8")
        if not text or text.isspace():
            cache_dep_manifest.note_uncacheable()
            return {}
        decoder = json.JSONDecoder()
        answer = {}
        offset = 0
        while offset < len(text):
            while offset < len(text) and text[offset].isspace():
                offset += 1
            if offset == len(text):
                break
            node, offset = decoder.raw_decode(text, offset)
            if not isinstance(node, dict):
                raise MalformedClangAstError(
                    f"enum probe AST record is {type(node).__name__}, expected an object"
                )
            name = node.get("name", "")
            if not name.startswith(_PREFIX):
                continue
            i = int(name.removeprefix(_PREFIX))
            cursor = node
            while cursor.get("kind") in (
                "EnumConstantDecl",
                "ImplicitCastExpr",
                "ParenExpr",
            ):
                children = ast_inner(cursor)
                if len(children) != 1:
                    break
                if not isinstance(children[0], dict):
                    raise MalformedClangAstError(
                        f"clang AST node {cursor.get('kind')!r} has a non-object child"
                    )
                cursor = children[0]
            value = (
                cursor.get("value") if cursor.get("kind") == "ConstantExpr" else None
            )
            if value is not None and 0 < int(value) <= len(_TYPES):
                answer[str(selected[i].node["id"])] = _TYPES[int(value) - 1]
        status = getattr(run, "returncode", 0)
        if status and not (
            status == 1
            and answer
            and _only_probe_access_errors(
                getattr(run, "stderr", "") or "",
                path,
                range(
                    first_probe_line,
                    first_probe_line + sum(p.count("\n") for p in probes),
                ),
            )
        ):
            cache_dep_manifest.note_uncacheable()
        return answer
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        IndexError,
    ) as exc:
        log.debug("Enum representation probe unavailable: %s", exc)
        cache_dep_manifest.note_uncacheable()
        return {}
    finally:
        path.unlink(missing_ok=True)
        for output in paths:
            output.unlink(missing_ok=True)
