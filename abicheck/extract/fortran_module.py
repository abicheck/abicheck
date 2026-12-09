# SPDX-License-Identifier: Apache-2.0
"""Extract named imports from Intel version 13 modules using ifx witnesses."""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

from ..deadline import run_bounded
from ..errors import SnapshotError
from ..model.fortran_module import FortranModule

_IDENTIFIER = re.compile(rb"[A-Za-z][A-Za-z0-9_]{0,62}")
_TABLE_ROW = struct.Struct("<4I")
_INVALID_IMPORT = re.compile(r"error #6580:.*?\[([A-Za-z0-9_]+)\]", re.IGNORECASE)
_ERROR_CODE = re.compile(r"\berror #(\d+)")
_MAX_MODULE_BYTES = 64 << 20
_BATCH_SIZE = 36


def _named_candidates(data: bytes) -> set[str]:
    """Read the version 13 indexed-name table, including named generics and USE associations."""
    if len(data) < 12 or data[:4] != b"\x0d\x00\x01\x00":
        raise SnapshotError("Unsupported Intel Fortran module format")
    table, count = struct.unpack_from("<II", data, 4)
    if not 12 <= table <= len(data) or count > (len(data) - table) // 17:
        raise SnapshotError("Invalid Intel Fortran module name table")
    names = set()
    cursor = table
    for _ in range(count):
        if cursor + _TABLE_ROW.size >= len(data):
            raise SnapshotError("Truncated Intel Fortran module name entry")
        size, definition, _, _ = _TABLE_ROW.unpack_from(data, cursor)
        end = cursor + size
        if (
            not _TABLE_ROW.size < size <= len(data) - cursor
            or not 12 <= definition < table
        ):
            raise SnapshotError("Invalid Intel Fortran module name entry")
        name = data[cursor + _TABLE_ROW.size : end]
        if not name.endswith(b"\0") or b"\0" in name[:-1]:
            raise SnapshotError("Unterminated Intel Fortran module name entry")
        spelling, sep, owner = name[:-1].removeprefix(b"gen@").partition(b"+")
        owner, renamed, original = owner.partition(b"=")
        if _IDENTIFIER.fullmatch(spelling) and (
            not sep
            or (
                _IDENTIFIER.fullmatch(owner)
                and (not renamed or _IDENTIFIER.fullmatch(original))
            )
        ):
            names.add(spelling.decode("ascii").lower())
        cursor = end
    if cursor != len(data):
        raise SnapshotError("Unexpected bytes after Intel Fortran module name table")
    return names


def _probe(
    command: list[str], source: Path, module: str, names: Sequence[str]
) -> set[str]:
    imports = (
        "".join(f"use {module}, only: {name}\n" for name in names)
        if names
        else f"use {module}\n"
    )
    source.write_text(f"program abi_probe\n{imports}implicit none\nend program\n")
    try:
        result = run_bounded(
            [*command, str(source)],
            cwd=str(source.parent),
            env={**os.environ, "LC_ALL": "C"},
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SnapshotError(
            f"Cannot read Fortran module {module} with ifx: {exc}"
        ) from exc
    if result.returncode == 0:
        return set(names)
    rejected = {name.lower() for name in _INVALID_IMPORT.findall(result.stderr)}
    if (
        rejected
        and rejected <= set(names)
        and set(_ERROR_CODE.findall(result.stderr)) == {"6580"}
    ):
        return set(names) - rejected
    raise SnapshotError(
        f"ifx could not import Fortran module {module}: {result.stderr.strip()[-2000:]}"
    )


def read_intel_fortran_module(path: Path, includes: Sequence[Path]) -> FortranModule:
    """Confirm syntactically addressable module names using closed USE ONLY probes."""
    module = path.stem.lower()
    if not _IDENTIFIER.fullmatch(module.encode("utf8")):
        raise SnapshotError(f"Invalid Fortran module filename: {path.name}")
    try:
        with path.open("rb") as stream:
            data = stream.read(_MAX_MODULE_BYTES + 1)
    except OSError as exc:
        raise SnapshotError(f"Cannot read Fortran module: {exc}") from exc
    if len(data) > _MAX_MODULE_BYTES:
        raise SnapshotError("Intel Fortran module exceeds the size limit")
    candidates = sorted(_named_candidates(data))
    compiler = shutil.which(os.environ.get("ABICHECK_IFX", "ifx"))
    if compiler is None:
        raise SnapshotError(
            "Intel Fortran module inspection requires ifx. Set ABICHECK_IFX to the compiler path."
        )
    command = [
        os.path.abspath(compiler),
        "-syntax-only",
        "-I",
        str(path.resolve().parent),
    ]
    for include in includes:
        command.extend(("-I", str(include.resolve())))
    confirmed = set()
    with TemporaryDirectory(prefix="abicheck-ifx-") as directory:
        source = Path(directory) / "abi_probe.f90"
        # A successful module-only import distinguishes an empty public name
        # inventory from a probe failing before it reaches any USE ONLY names.
        _probe(command, source, module, ())
        for start in range(0, len(candidates), _BATCH_SIZE):
            confirmed.update(
                _probe(command, source, module, candidates[start : start + _BATCH_SIZE])
            )
    return FortranModule(module, tuple(sorted(confirmed)))
