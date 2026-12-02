# Copyright 2026 Nikolay Petrov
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

"""Probe-matrix schema: the data a header-only probe run produces.

A probe spec (configurations x consumer TUs), one compiled pair's result, and
the version-stamped matrix of results. Pure data, so the compare-layer
build-configuration detectors (``diff_build_config``) and the workflows-layer
driver that fills it (``probe_harness.run_probe_matrix``) share one owner
without an inward-pointing import. Moved from ``probe_harness`` (lane B).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .snapshot import AbiSnapshot


_DIAGNOSTIC_COLOR = re.compile(r"\x1b\[[0-9;:]*[Km]")
_GCC_DIAGNOSTIC_ARRAY = re.compile(r"\s*\[\s*(?:\{|\])")
_DIAGNOSTIC_OBJECT = re.compile(r'\s*\{\s*(?:"|\})')


def plain_probe_diagnostic(text: str) -> str:
    """Remove the color and erase-line sequences in GCC and Clang diagnostics."""
    return _DIAGNOSTIC_COLOR.sub("", text)


def is_gcc_json_probe_diagnostic(text: str) -> bool:
    """Whether stderr starts with GCC's array of diagnostic objects."""
    return _GCC_DIAGNOSTIC_ARRAY.match(text) is not None


def gcc_json_probe_error(text: str) -> str | None:
    """Render the first source-located GCC JSON error as a diagnostic line."""
    try:
        diagnostics = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(diagnostics, list):
        return None
    for diagnostic in diagnostics:
        if not isinstance(diagnostic, dict) or diagnostic.get("kind") != "error":
            continue
        locations = diagnostic.get("locations")
        if (
            not isinstance(locations, list)
            or not locations
            or not isinstance(locations[0], dict)
        ):
            continue
        caret = locations[0].get("caret")
        if not isinstance(caret, dict):
            continue
        headline = _located_error(
            caret.get("file"),
            caret.get("line"),
            caret.get("column"),
            diagnostic.get("message"),
        )
        if headline is not None:
            return headline
    return None


def _located_error(file: Any, line: Any, column: Any, message: Any) -> str | None:
    if not (
        isinstance(file, str)
        and file.strip()
        and file.splitlines() == [file]
        and type(line) is int
        and line > 0
        and isinstance(message, str)
    ):
        return None
    text = plain_probe_diagnostic(message).strip().splitlines()
    if not text:
        return None
    where = f"{file}:{line}"
    if type(column) is int and column > 0:
        where += f":{column}"
    return f"{where}: error: {text[0]}"


def _objects(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, list):
        yield from (entry for entry in value if isinstance(entry, dict))


def _sarif_error_location(
    physical: dict[str, Any], run: dict[str, Any], message: Any
) -> str | None:
    region, artifact = physical.get("region"), physical.get("artifactLocation")
    if not isinstance(region, dict) or not isinstance(artifact, dict):
        return None
    file = artifact.get("uri")
    if file is None:
        index = artifact.get("index")
        artifacts = run.get("artifacts")
        if (
            type(index) is not int
            or not isinstance(artifacts, list)
            or not 0 <= index < len(artifacts)
        ):
            return None
        entry = artifacts[index]
        location = entry.get("location") if isinstance(entry, dict) else None
        file = location.get("uri") if isinstance(location, dict) else None
    if not isinstance(file, str):
        return None
    file = unquote(file)
    if file.startswith("<") and file != "<stdin>":
        return None
    return _located_error(
        file, region.get("startLine"), region.get("startColumn"), message
    )


def _sarif_probe_error(text: str) -> str | None:
    try:
        log = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(log, dict) or log.get("version") != "2.1.0":
        return None
    for run in _objects(log.get("runs")):
        for result in _objects(run.get("results")):
            message = result.get("message")
            if result.get("level") != "error" or not isinstance(message, dict):
                continue
            for location in _objects(result.get("locations")):
                physical = location.get("physicalLocation")
                if isinstance(physical, dict):
                    headline = _sarif_error_location(physical, run, message.get("text"))
                    if headline is not None:
                        return headline
    return None


def structured_probe_error(text: str) -> tuple[str, str | None] | None:
    """Diagnostic format and first located error, or None for ordinary text."""
    if is_gcc_json_probe_diagnostic(text):
        return "GCC JSON", gcc_json_probe_error(text)
    if _DIAGNOSTIC_OBJECT.match(text):
        return "SARIF", _sarif_probe_error(text)
    return None


@dataclass(frozen=True)
class ProbeConfiguration:
    """A (compiler, flags, defines) tuple."""

    id: str
    compiler: str
    flags: tuple[str, ...] = ()
    defines: dict[str, str] = field(default_factory=dict)
    include_dirs: tuple[str, ...] = ()
    cxx_std: int | None = None  # 17, 20, 23 — parsed from -std=c++NN

    def as_command_args(self) -> list[str]:
        """Return the compiler invocation prefix (binary + flags + defines)."""
        out: list[str] = [self.compiler, *self.flags]
        for k, v in self.defines.items():
            out.append(f"-D{k}={v}" if v else f"-D{k}")
        for d in self.include_dirs:
            out.append(f"-I{d}")
        return out


@dataclass(frozen=True)
class Probe:
    """One consumer TU snippet."""

    name: str
    headers: tuple[str, ...]
    body: str

    def render(self) -> str:
        """Generate the full .cpp source the harness will compile."""
        lines = []
        for h in self.headers:
            # Bare angle/quote characters are accepted as-is; the
            # YAML author writes ``<acme/lib/algorithm>`` or
            # ``"my_header.h"`` exactly as they would in C++.
            if h.startswith("<") or h.startswith('"'):
                lines.append(f"#include {h}")
            else:
                lines.append(f"#include <{h}>")
        lines.append("")
        lines.append(self.body.rstrip())
        return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class ProbeSpec:
    """A parsed probe-harness YAML manifest."""

    name: str
    configurations: tuple[ProbeConfiguration, ...]
    probes: tuple[Probe, ...]
    defaults: dict[str, str] = field(default_factory=dict)
    release_root: str | None = None


@dataclass
class ProbeResult:
    """Outcome of compiling one (configuration × probe) pair."""

    configuration_id: str
    probe_id: str
    object_path: str | None = None
    snapshot: AbiSnapshot | None = None
    error: str | None = None
    witness_digest: str | None = None


@dataclass
class MatrixSnapshot:
    """A version-stamped set of ProbeResults — the matrix-aware analogue
    of ``AbiSnapshot``."""

    library: str
    version: str
    spec_name: str
    cxx_stds: dict[str, int | None] = field(default_factory=dict)
    defaults: dict[str, str] = field(default_factory=dict)
    results: list[ProbeResult] = field(default_factory=list)

    def by_configuration(self) -> dict[str, list[ProbeResult]]:
        out: dict[str, list[ProbeResult]] = {}
        for r in self.results:
            out.setdefault(r.configuration_id, []).append(r)
        return out
