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
from collections.abc import Callable, Container, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text
from .ast_inner import ast_inner
from .integer_literal_value import initialized_int_value
from .integral_constant_probe import (
    NOT_CONSTANT,
    integral_probe_declaration,
    integral_value,
    probed_constants,
)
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
    #: The companion enumerator of an integral constant's probe.
    state: str | None = None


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


def _probe_declaration(name: str, probe: _Probe, *, cxx: bool) -> str:
    if probe.state is not None:
        return integral_probe_declaration(name, probe.state, probe.path, cxx=cxx)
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
        if not cxx:
            expr = "::".join(probe.path)
        # A quiet NaN marks a target with a nonstandard bit ordering, a
        # run-time initializer, and a value that no double holds.
        expr = (
            f"__builtin_constant_p({expr}) ? "
            f"(__builtin_bit_cast({underlying}, 1.0) == 0x3ff0000000000000ULL"
            f" && (long double)(double)({expr}) == (long double)({expr})"
            f" ? __builtin_bit_cast({underlying}, (double)({expr}))"
            " : 0x7ff8000000000000ULL) : 0x7ff8000000000000ULL"
        )
    return f"#if {guard}\nenum : {underlying} {{ {name} = {expr} }};\n#endif\n"


def _read_values(text: str, probes: Container[str]) -> dict[str, int]:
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
            not isinstance(name, str)
            or name not in probes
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
    states = {probe.state for probe in probes.values() if probe.state is not None}
    words = _read_values(text, probes.keys() | states)
    observed: dict[str, LiteralValue] = {}
    arrays: dict[str, bytearray] = defaultdict(bytearray)
    incomplete: set[str] = set()
    for name, probe in probes.items():
        value = words.get(name)
        path = "::".join(probe.path)
        if probe.state is not None:
            integer = integral_value(value, words.get(probe.state, NOT_CONSTANT))
            if integer is not None:
                observed[path] = integer
        elif probe.indices is not None:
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
    *,
    cxx: bool = True,
) -> None:
    """Collect values in one unchanged-target JSON pass over the same headers.

    The compiler returns integers, exact promoted floating-point bits or packed
    array elements as JSON ConstantExprs. Names must identify exactly one
    original VarDecl. A byte array is published only when all its words resolve.
    A C header gets the integral and floating values only.
    """
    if not isinstance(root, dict):
        return  # The graph-only acquisition can return a derived-cache sentinel.
    probes: list[_Probe] = []
    observed: dict[str, LiteralValue] = {}
    if cxx:
        _literal_probes(root, probes, observed)
    literals = len(probes)
    known = {probe.path for probe in probes}
    integral, floating = probed_constants(root)
    probes.extend(
        _Probe(path, state="") for path in integral if "::".join(path) not in observed
    )
    probes.extend(_Probe(path, floating=True) for path in floating if path not in known)
    if observed:
        root[VALUES_KEY] = observed
    while probes:
        try:
            observed.update(
                _run_probes(probes, headers, command, run_ast, manifest, cxx=cxx)
            )
            root[VALUES_KEY] = observed
            return
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            cache_dep_manifest.note_uncacheable()
            log.debug("Literal constant probe unavailable: %s", exc)
            if len(probes) == literals:
                return
            # One constant the probe cannot spell must not cost the others.
            del probes[literals:]


def _literal_probes(
    root: Node, probes: list[_Probe], observed: dict[str, LiteralValue]
) -> None:
    declarations = list(_declarations(root))
    seen = Counter(path for path, _ in declarations)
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


def _run_probes(
    probes: list[_Probe],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest,
    *,
    cxx: bool,
) -> dict[str, LiteralValue]:
    prefix = f"__abicheck_literal_{uuid4().hex}_"
    names = {
        f"{prefix}{index}": probe
        if probe.state is None
        else replace(probe, state=f"{prefix}{index}_state")
        for index, probe in enumerate(probes)
    }
    with tempfile.TemporaryDirectory(prefix="abicheck-literal-") as work:
        source = Path(work) / ("probe.hpp" if cxx else "probe.h")
        source.write_text(
            clang_aggregate_text(headers)
            + "".join(
                _probe_declaration(name, probe, cxx=cxx)
                for name, probe in names.items()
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
            return _resolve_values(outputs[-1].read_text(encoding="utf-8"), names)
        finally:
            for output in outputs:
                output.unlink(missing_ok=True)
