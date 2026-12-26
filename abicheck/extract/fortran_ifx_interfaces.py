# SPDX-License-Identifier: Apache-2.0
"""Named and operator interfaces in Intel's version 13 Fortran modules."""

from __future__ import annotations

import os
import re
import struct
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..errors import SnapshotError
from ..model.fortran_module import FortranGeneric, FortranMachineProcedure
from .fortran_ifx_procedures import IFX_PROCEDURE_TAGS

_IDENTIFIER = re.compile(rb"[A-Za-z][A-Za-z0-9_]{0,62}")
_INTEL_GENERIC_MEMBER = re.compile(rb"#([A-Za-z][A-Za-z0-9_]{0,62})\0")
_INTEL_SCOPED_FORMAL_LINK = re.compile(
    rb"#([A-Za-z][A-Za-z0-9_]{0,62})(?:%[A-Za-z][A-Za-z0-9_]{0,62})+\0"
)
_TABLE_ROW = struct.Struct("<4I")
_MAX_PROVIDER_MODULE_BYTES = 64 << 20
_OPERATOR_CODES = {
    0x7C: "assignment(=)",
    0x102: "operator(//)",
    0x103: "operator(-)",
    0x104: "operator(/)",
    0x105: "operator(+)",
    0x106: "operator(*)",
    0x10A: "operator(**)",
    0x10B: "operator(==)",
    0x10C: "operator(>=)",
    0x10D: "operator(>)",
    0x10E: "operator(<=)",
    0x10F: "operator(<)",
    0x110: "operator(/=)",
    0x116: "operator(.eqv.)",
    0x117: "operator(.neqv.)",
    0x118: "operator(.not.)",
    0x119: "operator(.and.)",
    0x11A: "operator(.or.)",
}
_OPERATOR_ERROR = re.compile(r"\((\d+)\): error #(\d+):")
_FORMAL_RECORD_KINDS = frozenset({0, 2, 8, 10})
_FORMAL_OPTIONAL_FLAG = 0x02


@dataclass(frozen=True, slots=True)
class IntelNameIndex:
    table: int
    definitions: dict[str, set[int]]
    generics: dict[str, set[int]]
    operators: dict[str, set[tuple[int, int]]]
    providers: frozenset[str]
    formals: dict[str, dict[str, set[int]]]


def _operator_label(name: bytes) -> tuple[str, int] | None:
    label = name[2:]
    if name.startswith(b"i@") and len(label) in (1, 2):
        code = int.from_bytes(label, "little")
        if spelling := _OPERATOR_CODES.get(code):
            return spelling, code
    if name.startswith(b"u@") and 0 < len(label) <= 63 and label.isalpha():
        return f"operator(.{label.decode('ascii').lower()}.)", 0x16F
    return None


def intel_name_table(data: bytes) -> IntelNameIndex:
    """Read the version 13 indexed-name table, including named generics and USE associations."""
    if len(data) < 12 or data[:4] != b"\x0d\x00\x01\x00":
        raise SnapshotError("Unsupported Intel Fortran module format")
    table, count = struct.unpack_from("<II", data, 4)
    if not 12 <= table <= len(data) or count > (len(data) - table) // 17:
        raise SnapshotError("Invalid Intel Fortran module name table")
    definitions: dict[str, set[int]] = {}
    generics: dict[str, set[int]] = {}
    operators: dict[str, set[tuple[int, int]]] = {}
    formals: dict[str, dict[str, set[int]]] = {}
    imported_formals: dict[tuple[str, str], dict[str, set[int]]] = {}
    origins: dict[str, set[str]] = {}
    providers = set()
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
        if operator := _operator_label(name[:-1]):
            operator_name, code = operator
            operators.setdefault(operator_name, set()).add((definition, code))
        is_generic = name.startswith(b"gen@")
        spelling, sep, owner = name[:-1].removeprefix(b"gen@").partition(b"+")
        owner, renamed, original = owner.partition(b"=")
        valid_origin = not sep or (
            _IDENTIFIER.fullmatch(owner)
            and (not renamed or _IDENTIFIER.fullmatch(original))
        )
        procedure, member, formal = spelling.partition(b"%")
        if (
            not is_generic
            and member
            and valid_origin
            and _IDENTIFIER.fullmatch(procedure)
            and _IDENTIFIER.fullmatch(formal)
        ):
            procedure_name, formal_name = (
                part.decode("ascii").lower() for part in (procedure, formal)
            )
            if sep:
                named = imported_formals.setdefault(
                    (procedure_name, owner.decode("ascii").lower()), {}
                )
            else:
                named = formals.setdefault(procedure_name, {})
            named.setdefault(formal_name, set()).add(definition)
        if _IDENTIFIER.fullmatch(spelling) and valid_origin:
            key = spelling.decode("ascii").lower()
            offsets = definitions.setdefault(key, set())
            if sep:
                providers.add(owner.decode("ascii").lower())
            if is_generic:
                generics.setdefault(key, set()).add(definition)
            else:
                offsets.add(definition)
                if sep:
                    origins.setdefault(key, set()).add(owner.decode("ascii").lower())
        cursor = end
    if cursor != len(data):
        raise SnapshotError("Unexpected bytes after Intel Fortran module name table")
    for (procedure_name, provider), named in imported_formals.items():
        if (
            origins.get(procedure_name) == {provider}
            and len(definitions.get(procedure_name, ())) == 1
        ):
            formals.setdefault(procedure_name, named)
    return IntelNameIndex(
        table, definitions, generics, operators, frozenset(providers), formals
    )


def intel_formal_optionality(
    data: bytes, index: IntelNameIndex, procedure: FortranMachineProcedure
) -> FortranMachineProcedure:
    """Attach named OPTIONAL facts from a complete Intel formal record table."""
    formals = index.formals.get(procedure.name, {})
    if not formals or len(formals) > len(procedure.arguments):
        return procedure
    flags = []
    formal_ids: dict[str, int] = {}
    for formal, offsets in sorted(formals.items()):
        if len(offsets) != 1:
            return procedure
        (offset,) = offsets
        if offset + 12 >= index.table or data[offset + 11] not in _FORMAL_RECORD_KINDS:
            return procedure
        flags.append((formal, bool(data[offset + 12] & _FORMAL_OPTIONAL_FLAG)))
        if offset + 60 <= index.table:
            formal_ids[formal] = struct.unpack_from("<I", data, offset + 56)[0]
    if len(formals) != len(procedure.arguments) and (
        len(formal_ids) != len(formals)
        or not _indexed_source_formals(
            data,
            index.table,
            procedure.name,
            index.definitions.get(procedure.name, set()),
            formal_ids,
        )
    ):
        return procedure
    return replace(procedure, formal_optionality=tuple(flags))


def _indexed_source_formals(
    data: bytes,
    table: int,
    procedure: str,
    offsets: set[int],
    formal_ids: dict[str, int],
) -> bool:
    """Check each source formal ID before disregarding compiler-added parameters."""
    if len(offsets) != 1:
        return False
    (definition,) = offsets
    if definition + 80 > table or data[definition + 63] not in IFX_PROCEDURE_TAGS:
        return False
    dependency_count, _, count = struct.unpack_from("<III", data, definition + 68)
    if count != len(formal_ids):
        return False
    cursor = definition + 80 + (8 if data[definition + 63] in (8, 13) else 0)
    for _ in range(dependency_count):
        link = _INTEL_SCOPED_FORMAL_LINK.match(data, cursor, min(table, cursor + 257))
        if (
            link is None
            or link.end() + 4 > table
            or link[1].decode("ascii").lower() != procedure
        ):
            return False
        cursor = link.end() + 4
    seen = set()
    for _ in range(count):
        formal = _INTEL_GENERIC_MEMBER.match(data, cursor, table)
        if formal is None or formal.end() + 4 > table:
            return False
        name = formal[1].decode("ascii").lower()
        symbol = struct.unpack_from("<I", data, formal.end())[0]
        if name in seen or formal_ids.get(name) != symbol:
            return False
        seen.add(name)
        cursor = formal.end() + 4
    return True


def _intel_interface_members(
    data: bytes, table: int, offset: int, procedures: set[tuple[str, int]]
) -> tuple[str, ...] | None:
    cursor = offset + 72
    if cursor > table:
        return None
    count = struct.unpack_from("<I", data, offset + 64)[0]
    if not 0 < count <= (table - cursor) // 7:
        return None
    members = set()
    for _ in range(count):
        target = _INTEL_GENERIC_MEMBER.match(data, cursor, table)
        if target is None or target.end() + 4 > table:
            return None
        cursor = target.end()
        name = target[1].decode("ascii").lower()
        index = struct.unpack_from("<I", data, cursor)[0]
        if (name, index) not in procedures or name in members:
            return None
        members.add(name)
        cursor += 4
    return tuple(sorted(members))


def _procedure_ids(data: bytes, index: IntelNameIndex) -> set[tuple[str, int]]:
    return {
        (name, struct.unpack_from("<I", data, offset + 56)[0])
        for name, offsets in index.definitions.items()
        for offset in offsets
        if offset + 63 < index.table and data[offset + 63] in IFX_PROCEDURE_TAGS
    }


def intel_generics(
    data: bytes, index: IntelNameIndex, confirmed: set[str]
) -> tuple[FortranGeneric, ...]:
    procedures = _procedure_ids(data, index)
    result = []
    for name in sorted(confirmed & index.generics.keys()):
        alternatives = index.generics[name]
        if len(alternatives) == 1:
            offset = next(iter(alternatives))
            if offset + 63 >= index.table or data[offset + 63] != 15:
                continue
            members = _intel_interface_members(data, index.table, offset, procedures)
            if members is not None:
                result.append(FortranGeneric(name, members))
    return tuple(result)


def _local_operators(data: bytes, index: IntelNameIndex) -> dict[str, tuple[str, ...]]:
    if not index.operators:
        return {}
    ids = _procedure_ids(data, index)
    result = {}
    for name, variants in index.operators.items():
        if len(variants) != 1:
            continue
        offset, code = next(iter(variants))
        if (
            offset + 70 > index.table
            or struct.unpack_from("<H", data, offset + 68)[0] != code
        ):
            continue
        if members := _intel_interface_members(data, index.table, offset, ids):
            result[name] = members
    return result


def _load_provider(
    name: str, directories: Sequence[Path]
) -> dict[str, tuple[str, ...]]:
    for directory in directories:
        path = directory / f"{name}.mod"
        if not path.is_file():
            continue
        try:
            with path.open("rb") as stream:
                data = stream.read(_MAX_PROVIDER_MODULE_BYTES + 1)
            if len(data) <= _MAX_PROVIDER_MODULE_BYTES:
                return _local_operators(data, intel_name_table(data))
        except (OSError, SnapshotError):
            pass
        break
    return {}


def _confirmed_operators(
    command: Sequence[str], source: Path, module: str, candidates: list[str]
) -> tuple[str, ...] | None:
    # ifx merges USE clauses for the same module within one program unit
    # and reports a single error there. Separate units give each its own line.
    source.write_text(
        "".join(
            f"subroutine abi_probe_{i}\nuse {module}, only: {name}\nend subroutine\n"
            for i, name in enumerate(candidates)
        ),
        encoding="utf-8",
    )
    try:
        completed = run_bounded(
            [*command, "-noerror-limit", str(source)],
            cwd=str(source.parent),
            env={**os.environ, "LC_ALL": "C"},
            capture_output=True,
            text=True,
            timeout=PROBE_HANG_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if not completed.returncode:
        return tuple(candidates)
    errors = _OPERATOR_ERROR.findall(completed.stderr)
    import_lines = {i * 3 + 2: name for i, name in enumerate(candidates)}
    rejected = {int(line) for line, code in errors if code == "7161"}
    if (
        not rejected
        or any(code != "7161" for _, code in errors)
        or not rejected <= import_lines.keys()
    ):
        return None
    return tuple(name for line, name in import_lines.items() if line not in rejected)


def intel_operators(
    command: Sequence[str],
    source: Path,
    path: Path,
    includes: Sequence[Path],
    module: str,
    data: bytes,
    index: IntelNameIndex,
) -> tuple[FortranGeneric, ...] | None:
    local = _local_operators(data, index)
    inherited: dict[str, list[tuple[str, ...]]] = {}
    for provider in sorted(index.providers - {module}):
        for name, members in _load_provider(
            provider, (path.resolve().parent, *includes)
        ).items():
            inherited.setdefault(name, []).append(members)
    candidates = sorted(
        set(_OPERATOR_CODES.values()) | index.operators.keys() | inherited.keys()
    )
    confirmed = _confirmed_operators(command, source, module, candidates)
    if confirmed is None:
        return None
    result = []
    for name in confirmed:
        versions = inherited.get(name, [])
        if name in local:
            versions = [*versions, local[name]]
        members = versions[0] if len(versions) == 1 else ()
        result.append(FortranGeneric(name, members))
    return tuple(result)
