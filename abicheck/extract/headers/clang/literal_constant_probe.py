# SPDX-License-Identifier: Apache-2.0
"""Collect evaluated values of supported direct literal initializers."""

from __future__ import annotations

import json
import logging
import math
import re
import struct
import subprocess
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text
from .ast_inner import ast_inner
from .integer_literal_value import initialized_int_value
from .string_literal_bytes import initialized_string_bytes

VALUES_KEY = "_abicheck_resolved_literal_values"
LiteralValue = int | str | list[int]
_EXACT_DOUBLE_TYPES = {"const _Float16", "const float", "const double"}
_BINARY64_GUARD = (
    "__has_builtin(__builtin_bit_cast) && __FLT_RADIX__ == 2 && "
    "__DBL_MANT_DIG__ == 53 && __DBL_MAX_EXP__ == 1024 && __DBL_MIN_EXP__ == -1021 && "
    "__SIZEOF_DOUBLE__ == 8 && __SIZEOF_LONG_LONG__ == 8 && "
    "__FLT_MANT_DIG__ == 24 && __FLT_MAX_EXP__ == 128 && __FLT_MIN_EXP__ == -125"
)
_IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_INTEGER = re.compile(r"-?[0-9]+")
_BYTE_ARRAY_TYPE = re.compile(r"const unsigned char\[([1-9][0-9]?)\]")
_MAX_BYTE_ARRAY_EXTENT = 64
_BYTES_PER_WORD = 8
_NONSPACE = re.compile(r"\S")
log = logging.getLogger(__name__)
Node = dict[str, Any]


@dataclass(frozen=True)
class _Probe:
    path: tuple[str, ...]
    floating: bool = False
    indices: range | None = None


def _declarations(
    node: Node,
    scope: tuple[str, ...] = (),
) -> Iterator[tuple[tuple[str, ...], Node]]:
    kind, name = node.get("kind"), node.get("name")
    if kind == "NamespaceDecl" and isinstance(name, str) and _IDENT.fullmatch(name):
        scope = (*scope, name)
    elif kind not in {"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"}:
        if kind == "VarDecl" and isinstance(name, str) and _IDENT.fullmatch(name):
            yield (*scope, name), node
        return
    for child in ast_inner(node):
        if isinstance(child, dict):
            yield from _declarations(child, scope)


def _type(node: Node) -> str:
    return str(node.get("type", {}).get("qualType", ""))


def _is_cooked_floating(node: Node) -> bool:
    if node.get("constexpr") is not True or _type(node) != "const int":
        return False
    parts = ast_inner(node)
    expr = parts[0] if len(parts) == 1 else None
    if isinstance(expr, dict) and expr.get("kind") == "ConstantExpr":
        parts = ast_inner(expr)
        expr = parts[0] if len(parts) == 1 else None
    if not isinstance(expr, dict) or expr.get("kind") != "UserDefinedLiteral":
        return False
    parts = ast_inner(expr)
    if len(parts) != 2 or not all(isinstance(part, dict) for part in parts):
        return False
    callee, argument = parts
    return (
        _type(callee) == "int (*)(long double)"
        and argument.get("kind") == "FloatingLiteral"
        and _type(argument) == "long double"
    )


def _is_builtin_floating(node: Node) -> bool:
    if node.get("constexpr") is not True or _type(node) not in _EXACT_DOUBLE_TYPES:
        return False
    while True:
        parts = ast_inner(node)
        if len(parts) != 1 or not isinstance(parts[0], dict):
            return False
        node = parts[0]
        kind = node.get("kind")
        if kind == "FloatingLiteral":
            return True
        if kind in {"ConstantExpr", "ParenExpr"}:
            continue
        if kind == "ImplicitCastExpr" and node.get("castKind") == "FloatingCast":
            continue
        if kind == "UnaryOperator" and node.get("opcode") in {"+", "-"}:
            continue
        return False


def _byte_array_extent(node: Node) -> int | None:
    if node.get("constexpr") is not True:
        return None
    match = _BYTE_ARRAY_TYPE.fullmatch(_type(node))
    children = ast_inner(node)
    if (
        match is None
        or len(children) != 1
        or not isinstance(children[0], dict)
        or children[0].get("kind") != "InitListExpr"
    ):
        return None
    extent = int(match[1])
    return extent if extent <= _MAX_BYTE_ARRAY_EXTENT else None


def _probe_declaration(name: str, probe: _Probe) -> str:
    guard = " && ".join(f"!defined({part})" for part in probe.path)
    underlying = "int"
    expr = "::" + "::".join(probe.path)
    if probe.indices is not None:
        guard += " && __CHAR_BIT__ == 8"
        underlying = "unsigned long long"
        # Pack up to eight initialized elements into one ConstantExpr. The
        # shifts define the order independently of the target's endianness.
        expr = " | ".join(
            f"(static_cast<{underlying}>({expr}[{index}]) << {8 * offset})"
            for offset, index in enumerate(probe.indices)
        )
    elif probe.floating:
        guard += " && " + _BINARY64_GUARD
        underlying = "unsigned long long"
        # A quiet NaN marks a target with a nonstandard bit ordering.
        expr = (
            f"__builtin_bit_cast({underlying}, 1.0) == 0x3ff0000000000000ULL"
            f" ? __builtin_bit_cast({underlying}, static_cast<double>({expr}))"
            " : 0x7ff8000000000000ULL"
        )
    return f"#if {guard}\nenum : {underlying} {{ {name} = {expr} }};\n#endif\n"


def _read_values(text: str, probes: dict[str, _Probe]) -> dict[str, int]:
    observed: dict[str, int] = {}
    decoder = json.JSONDecoder()
    offset = 0
    while match := _NONSPACE.search(text, offset):
        node, offset = decoder.raw_decode(text, match.start())
        if not isinstance(node, dict) or node.get("kind") != "EnumConstantDecl":
            continue
        name = node.get("name")
        children = ast_inner(node)
        if (
            name not in probes
            or len(children) != 1
            or not isinstance(children[0], dict)
        ):
            continue
        result = children[0]
        value = result.get("value")
        if (
            result.get("kind") == "ConstantExpr"
            and isinstance(value, str)
            and _INTEGER.fullmatch(value)
        ):
            observed[name] = int(value)
    return observed


def _resolve_values(text: str, probes: dict[str, _Probe]) -> dict[str, LiteralValue]:
    words = _read_values(text, probes)
    observed: dict[str, LiteralValue] = {}
    arrays: dict[str, bytearray] = defaultdict(bytearray)
    incomplete: set[str] = set()
    for name, probe in probes.items():
        value = words.get(name)
        path = "::".join(probe.path)
        if probe.indices is not None:
            size = len(probe.indices)
            if value is None or not 0 <= value < 1 << (size * 8):
                incomplete.add(path)
            else:
                arrays[path].extend(value.to_bytes(size, "little"))
        elif value is not None:
            if not probe.floating:
                observed[path] = value
            elif 0 <= value < 1 << 64:
                [number] = struct.unpack(">d", value.to_bytes(8, "big"))
                if math.isfinite(number):
                    observed[path] = repr(number)
    observed.update(
        (path, list(data)) for path, data in arrays.items() if path not in incomplete
    )
    return observed


def record_literal_values(
    root: object,
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest,
) -> None:
    """Collect values in one unchanged-target JSON pass over the same headers.

    The compiler returns integer, exact promoted floating-point bits or packed
    array elements as JSON ConstantExprs. Names must identify exactly one
    original VarDecl. A byte array is published only when all its words resolve.
    """
    if not isinstance(root, dict):
        return  # The graph-only acquisition can return a derived-cache sentinel.
    declarations = list(_declarations(root))
    seen = Counter(path for path, _ in declarations)
    probes: list[_Probe] = []
    observed: dict[str, LiteralValue] = {}
    for path, node in declarations:
        if seen[path] == 1:
            if (content := initialized_string_bytes(node)) is not None:
                observed["::".join(path)] = list(content)
            elif (integer := initialized_int_value(node)) is not None:
                observed["::".join(path)] = integer
            elif (extent := _byte_array_extent(node)) is not None:
                probes.extend(
                    _Probe(
                        path, indices=range(start, min(start + _BYTES_PER_WORD, extent))
                    )
                    for start in range(0, extent, _BYTES_PER_WORD)
                )
            elif _is_builtin_floating(node):
                probes.append(_Probe(path, floating=True))
            elif _is_cooked_floating(node):
                probes.append(_Probe(path))
    if observed:
        root[VALUES_KEY] = observed
    if not probes:
        return
    prefix = f"__abicheck_literal_{uuid4().hex}_"
    names = {f"{prefix}{index}": probe for index, probe in enumerate(probes)}
    try:
        with tempfile.TemporaryDirectory(prefix="abicheck-literal-") as work:
            source = Path(work) / "probe.hpp"
            source.write_text(
                clang_aggregate_text(headers)
                + "".join(
                    _probe_declaration(name, probe) for name, probe in names.items()
                ),
                encoding="utf-8",
            )
            cmd = command(source)
            cmd[-1:-1] = ["-Xclang", "-ast-dump-filter", "-Xclang", prefix]
            outputs: list[Path] = []
            try:
                result = run_ast(cmd, timeout=120, on_created=outputs.append)
                if result.returncode != 0 or not outputs:
                    raise ValueError("Clang did not produce the literal constant AST")
                if not cache_dep_manifest.verify(manifest):
                    raise ValueError(
                        "header inputs changed during the literal constant probe"
                    )
                observed.update(
                    _resolve_values(outputs[-1].read_text(encoding="utf-8"), names)
                )
                root[VALUES_KEY] = observed
            finally:
                for output in outputs:
                    output.unlink(missing_ok=True)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cache_dep_manifest.note_uncacheable()
        log.debug("Literal constant probe unavailable: %s", exc)
