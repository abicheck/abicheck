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

"""Probe-harness: compile-and-snapshot driver for header-only libraries.

The premise: a header-only library has no ``.so`` to snapshot, but a
consumer that includes its headers and instantiates a few templates
produces an object file with mangled symbols, DWARF type info, and
vtables. We synthesize that consumer from a YAML *probe spec*, compile
it under one or more *configurations* (compiler × language standard ×
macro set), and feed the resulting ``.o`` files into the existing
snapshot pipeline.

Public API (the schema types -- ``ProbeSpec``, ``ProbeConfiguration``,
``Probe``, ``ProbeResult``, ``MatrixSnapshot`` -- live in
:mod:`abicheck.model.probe_matrix`):

* :func:`load_probe_spec` — parse YAML into ``ProbeSpec``.
* :func:`run_probe_matrix` — compile each (configuration × probe) and
  return ``MatrixSnapshot``.

The actual compilation uses :mod:`subprocess` and the configured
compiler binary; if the binary is missing or returns non-zero, the
corresponding ``ProbeResult`` is recorded with ``snapshot=None`` and
the error captured in ``error``. Callers decide how to surface the
failure.

This module deliberately does NOT depend on the existing dumper /
checker code at import time; the dumper is imported lazily inside
:func:`_snapshot_object_file` so unit tests that only exercise YAML
parsing and matrix bookkeeping don't pay the import cost.

JSON (de)serialization of a ``MatrixSnapshot`` -- which needs
``AbiSnapshot``'s own ``storage``-owned codec (``serialization.
snapshot_to_dict``/``snapshot_from_dict``) -- deliberately does NOT
live here (ADR-061 gap E): ``abicheck.workflows.findings`` owns
``matrix_snapshot_to_json``/``matrix_snapshot_from_dict``/
``write_matrix_snapshot``/``load_matrix_snapshot``. This module is
classified ``workflows`` (it compiles probes and runs the dumper); the
schema it fills is ``model``-owned so the compare-layer detectors in
``diff_build_config`` read it without importing a workflows module.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from .model.language_standard import (
    language_standard_is_cxx,
    language_standard_year,
    last_language_standard,
)
from .model.probe_matrix import (
    MatrixSnapshot,
    Probe,
    ProbeConfiguration,
    ProbeResult,
    ProbeSpec,
    plain_probe_diagnostic,
    structured_probe_error,
)

if TYPE_CHECKING:
    from .model import AbiSnapshot


# ---------------------------------------------------------------------------
# YAML parsing
# ---------------------------------------------------------------------------


_CXX_STD_FLAG = "-std=c++"
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_SAFE_COMPILER_RE = re.compile(
    r"^(?:[A-Za-z0-9_.+-]+-)?"
    r"(?:g\+\+|gcc|clang\+\+|clang|c\+\+|cc)"
    r"(?:-[0-9][A-Za-z0-9_.-]*)?$"
)

# Keep manifest-provided flags to inert compiler options. Options that make
# GCC/Clang load plugins, specs, wrappers, or arbitrary frontend arguments are
# deliberately omitted because they can execute local code before compilation.
_SAFE_FLAG_PREFIXES = (
    "-D",
    "-I",
    "-O",
    "-Werror=",
    "-Wno-",
    "-g",
    "-march=",
    "-mcpu=",
    "-mfpu=",
    "-mtune=",
    "-stdlib=",
)
_SAFE_FLAG_EXACT = {
    "-ansi",
    "-fcontracts",
    "-fexceptions",
    "-fdiagnostics-format=json",
    "-fdiagnostics-format=sarif-stderr",
    "-fno-exceptions",
    "-frtti",
    "-fno-rtti",
    "-fPIC",
    "-fopenmp",
    "-fpic",
    "-fsycl",
    "-pipe",
    "-pedantic",
    "-pedantic-errors",
    "-pthread",
    "-Wall",
    "-Werror",
    "-Wextra",
    "-Wpedantic",
    "-m32",
    "-m64",
}


def _validate_manifest_id(kind: str, value: Any) -> str:
    if not isinstance(value, str) or not _SAFE_ID_RE.fullmatch(value):
        raise ValueError(
            f"probe spec {kind} must be a non-empty identifier containing only "
            "letters, digits, '_', '.', or '-'"
        )
    if value in {".", ".."}:
        raise ValueError(f"probe spec {kind} must not be {value!r}")
    return value


def _validate_compiler_name(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("probe spec compiler must be a non-empty string")
    if Path(value).name != value:
        raise ValueError(
            "probe spec compiler must be a compiler executable name on PATH, not a path"
        )
    if not _SAFE_COMPILER_RE.fullmatch(value):
        raise ValueError(
            "probe spec compiler must name a C/C++ compiler such as g++, gcc, "
            "clang++, clang, c++, or cc"
        )
    return value


def _validate_flag(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("probe spec flags must be non-empty strings")
    if value.startswith(_CXX_STD_FLAG) or (
        value.startswith("-std=") and language_standard_year(value[5:]) is not None
    ):
        return value
    if value in _SAFE_FLAG_EXACT:
        return value
    if value.startswith(_SAFE_FLAG_PREFIXES):
        return value
    raise ValueError(f"probe spec compiler flag {value!r} is disallowed")


def _validate_string_sequence(kind: str, value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list | tuple):
        raise ValueError(f"probe spec {kind} must be a sequence of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"probe spec {kind} must be a sequence of strings")
        out.append(item)
    return tuple(out)


def _parse_cxx_std(flags: list[str]) -> int | None:
    """The C++ standard a flag list selects, as its two-digit number
    (``-std=gnu++2a`` -> 20).

    Read the way the compiler reads it -- the last ``-std=``/``--std=``/
    ``/std:`` wins, GNU and draft spellings included -- through the shared
    :mod:`abicheck.model.language_standard` owner rather than a private
    first-match parse.
    """
    value = last_language_standard(flags)
    if not language_standard_is_cxx(value):
        return None
    year = language_standard_year(value)
    return None if year is None else year % 100


def load_probe_spec(path: str | Path) -> ProbeSpec:
    """Parse a YAML probe manifest. Accepts JSON too (a YAML subset)."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        import yaml

        data = yaml.safe_load(text)
    except ImportError:
        # Fallback: PyYAML isn't required as a runtime dep for abicheck,
        # so we accept JSON-shaped files unchanged.
        data = json.loads(text)
    return parse_probe_spec(data)


def parse_probe_spec(data: dict[str, Any]) -> ProbeSpec:
    """Parse an already-loaded mapping into a ProbeSpec.

    Strict on the *shape* (every required field must be present) but
    forgiving on extras (unrecognized keys are silently ignored so the
    schema can grow without breaking existing manifests).
    """
    if not isinstance(data, dict):
        raise ValueError("probe spec must be a mapping at the top level")
    for required in ("name", "configurations", "probes"):
        if required not in data:
            raise ValueError(f"probe spec missing required key {required!r}")

    release_root = data.get("release_root")
    if release_root is not None and not isinstance(release_root, str):
        raise ValueError("probe release_root must be a path string")

    configs: list[ProbeConfiguration] = []
    for c in data["configurations"]:
        raw_flags = _validate_string_sequence("flags", c.get("flags", []))
        flags = tuple(_validate_flag(f) for f in raw_flags)
        configs.append(
            ProbeConfiguration(
                id=_validate_manifest_id("configuration id", c["id"]),
                compiler=_validate_compiler_name(c["compiler"]),
                flags=flags,
                defines=dict(c.get("defines", {})),
                include_dirs=_validate_string_sequence(
                    "include_dirs", c.get("include_dirs", [])
                ),
                cxx_std=_parse_cxx_std(list(flags)),
            )
        )

    probes: list[Probe] = []
    for p in data["probes"]:
        probes.append(
            Probe(
                name=_validate_manifest_id("probe name", p["name"]),
                headers=_validate_string_sequence("headers", p.get("headers", [])),
                body=p["body"],
            )
        )

    return ProbeSpec(
        release_root=release_root,
        name=data["name"],
        configurations=tuple(configs),
        probes=tuple(probes),
        defaults=dict(data.get("defaults", {})),
    )


# ---------------------------------------------------------------------------
# Compilation
# ---------------------------------------------------------------------------


def _compile_probe(
    probe: Probe,
    cfg: ProbeConfiguration,
    work_dir: Path,
    *,
    diagnostic_locale: str | None = None,
) -> tuple[Path | None, str | None]:
    """Compile one probe under one configuration. Returns (object_path, error)."""
    src_path = work_dir / f"{cfg.id}__{probe.name}.cpp"
    obj_path = work_dir / f"{cfg.id}__{probe.name}.o"
    src_path.write_text(probe.render(), encoding="utf-8")

    std = last_language_standard(cfg.flags)
    # An explicit C standard also selects C with a C++ driver or .cpp input.
    language_args = ["-x", "c"] if std and not language_standard_is_cxx(std) else []
    cmd = (
        cfg.as_command_args()
        + language_args
        + [
            "-c",
            "-o",
            str(obj_path),
            str(src_path),
        ]
    )

    if shutil.which(cfg.compiler) is None:
        return None, f"compiler {cfg.compiler!r} not found on PATH"

    try:
        proc = run_bounded(
            cmd,
            capture_output=True,
            text=True,
            timeout=PROBE_HANG_TIMEOUT_S,
            env={**os.environ, "LC_ALL": diagnostic_locale}
            if diagnostic_locale
            else None,
        )
    except subprocess.TimeoutExpired:
        return None, f"compilation timed out ({PROBE_HANG_TIMEOUT_S:g}s)"
    except OSError as e:
        return None, f"failed to invoke {cfg.compiler}: {e}"
    if proc.returncode != 0:
        # GCC often ends with a caret and Clang with an error count. Keep
        # the actionable error (including its location) in the matrix.
        diagnostic = plain_probe_diagnostic(proc.stderr).strip()
        if structured := structured_probe_error(diagnostic):
            format_name, headline = structured
            reason = headline or f"no source-located {format_name} error"
        else:
            lines = diagnostic.splitlines()
            reason = next(
                (
                    line
                    for line in lines
                    if ": error:" in line or ": fatal error:" in line
                ),
                lines[-1] if lines else "",
            )
        return None, f"compilation failed (rc={proc.returncode}): {reason}"
    return obj_path, None


def _snapshot_object_file(obj_path: Path) -> AbiSnapshot:
    """Pass a .o file through the existing dumper to produce an AbiSnapshot.

    A standalone .o is dumped with no headers (the probe TU IS the
    consumer; we don't want to re-parse library headers separately).
    """
    # Lazy import — keeps unit tests that don't compile fast.
    from .dumper import dump

    return dump(obj_path, headers=[], dwarf_only=True)


# ---------------------------------------------------------------------------
# Matrix execution
# ---------------------------------------------------------------------------


def _configuration_identity(
    cfg: ProbeConfiguration, release_root: str | None
) -> str | None:
    """Relocate only explicitly identified release headers between checkouts."""
    from .extract.headers.toolchain import _resolved_tool

    try:
        _, _, _, digest = _resolved_tool(cfg.compiler)
    except OSError:
        return None
    root = Path(release_root).resolve() if release_root else None
    includes = []
    for directory in cfg.include_dirs:
        path = Path(directory).resolve()
        if root is not None and path.is_relative_to(root):
            includes.append(("release", str(path.relative_to(root))))
        else:
            includes.append(("external", str(path)))
    return json.dumps(
        [cfg.compiler, digest, cfg.flags, sorted(cfg.defines.items()), includes]
    )


def run_probe_matrix(
    spec: ProbeSpec,
    *,
    library_name: str,
    version: str,
    work_dir: str | Path | None = None,
    snapshot: bool = True,
    diagnostic_locale: str | None = None,
) -> MatrixSnapshot:
    """Compile every (configuration × probe) and return a MatrixSnapshot.

    When ``snapshot=False`` the .o files are kept but not run through
    the dumper — useful in tests that exercise compilation routing
    without paying the dumper cost.

    Set ``diagnostic_locale`` to match the locale of separate compiler probes
    when comparing diagnostic text across the two paths.

    Failures are captured per-result; an overall ``OSError`` is raised
    only if the work_dir cannot be created.
    """
    if work_dir is None:
        work_dir_path = Path(tempfile.mkdtemp(prefix="abicheck-probe-"))
        owns_dir = True
    else:
        work_dir_path = Path(work_dir)
        work_dir_path.mkdir(parents=True, exist_ok=True)
        owns_dir = False

    results: list[ProbeResult] = []
    cxx_stds: dict[str, int | None] = {}
    try:
        for cfg in spec.configurations:
            identity = _configuration_identity(cfg, spec.release_root)
            cxx_stds[cfg.id] = cfg.cxx_std
            for probe in spec.probes:
                obj_path, err = _compile_probe(
                    probe, cfg, work_dir_path, diagnostic_locale=diagnostic_locale
                )
                snap = None
                if obj_path is not None and snapshot:
                    try:
                        snap = _snapshot_object_file(obj_path)
                    except (OSError, ValueError, RuntimeError) as e:  # pragma: no cover
                        # Dumper raises one of these on malformed objects;
                        # everything else propagates.
                        err = f"dumper failed on {obj_path.name}: {e}"
                results.append(
                    ProbeResult(
                        configuration_id=cfg.id,
                        probe_id=probe.name,
                        object_path=str(obj_path) if obj_path else None,
                        snapshot=snap,
                        witness_digest=hashlib.sha256(
                            json.dumps([probe.render(), identity]).encode()
                        ).hexdigest()
                        if identity
                        else None,
                        error=err,
                    )
                )
    finally:
        # Don't tear down a user-supplied dir; ours is throwaway but
        # may be useful for debug, so leave it on disk and rely on the
        # OS tmpdir cleanup policy.
        _ = owns_dir

    return MatrixSnapshot(
        library=library_name,
        version=version,
        spec_name=spec.name,
        cxx_stds=cxx_stds,
        defaults=dict(spec.defaults),
        results=results,
    )


# ---------------------------------------------------------------------------
# Re-export helpers used by tests
# ---------------------------------------------------------------------------


__all__ = [
    "MatrixSnapshot",
    "Probe",
    "ProbeConfiguration",
    "ProbeResult",
    "ProbeSpec",
    "load_probe_spec",
    "parse_probe_spec",
    "run_probe_matrix",
]


# Keep `asdict` and `os` imported for downstream callers that re-export
# them from this module (the CLI uses both when serializing for human
# display). Re-export is explicit so the imports are not flagged
# unused by ruff while still serving as a stable surface.
_unused = (asdict, os)
