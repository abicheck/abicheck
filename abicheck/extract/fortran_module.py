# SPDX-License-Identifier: Apache-2.0
"""Extract public declarations from Intel and GNU compiler modules."""

from __future__ import annotations

import gzip
import os
import re
import shutil
import struct
import subprocess
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import replace
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from ..deadline import run_bounded
from ..errors import SnapshotError
from ..model.fortran_module import (
    FortranArgument,
    FortranCallback,
    FortranComponent,
    FortranGeneric,
    FortranIntegerParameter,
    FortranLogicalParameter,
    FortranModule,
    FortranProcedure,
    FortranRecord,
)
from .fortran_ifx_procedures import IFX_PROCEDURE_TAGS, read_ifx_procedures

_IDENTIFIER = re.compile(rb"[A-Za-z][A-Za-z0-9_]{0,62}")
_INTEL_GENERIC_MEMBER = re.compile(rb"#([A-Za-z][A-Za-z0-9_]{0,62})\0")
_TABLE_ROW = struct.Struct("<4I")
_INTEL_INTEGER_KINDS = {5: 1, 6: 2, 7: 4, 8: 8}
_INTEL_LOGICAL_KINDS = {0: 1, 1: 2, 2: 4, 3: 8}
_INTEL_PARAMETER_TAG = 0x12
_INTEL_ARRAY_DESCRIPTOR = 0x20
_INTEL_DEFINITION_TYPE = 64
_INTEL_CONSTANT_TYPE = 85
_INTEL_CONSTANT_VALUE = 104
_INTEL_CONSTANT_RECORD_BYTES = 120
_INVALID_IMPORT = re.compile(r"error #6580:.*?\[([A-Za-z0-9_]+)\]", re.IGNORECASE)
_ERROR_CODE = re.compile(r"\berror #(\d+)")
_MAX_MODULE_BYTES = 64 << 20
_BATCH_SIZE = 36
_GNU_HEADER = re.compile(rb"GFORTRAN module version '(?:14|15|16)' created from .+\n")
_GNU_TOKEN = re.compile(rb"'(?:[^']|'')*'|[()]|[^()'\s]+")
_GNU_PUBLIC_ENTRY = re.compile(rb"'([^']*)'\s+(\d+)\s+(\d+)\s*")
_GNU_GENERIC_ENTRY = re.compile(rb"\(\s*'([^']*)'\s+'[^']*'((?:\s+\d+)*)\s*\)\s*")
_GNU_OPERATOR_ROW = re.compile(rb"\s*\(\s*((?:\d+\s*)*)\)")
# GNU module versions 14–16 store symbolic and dotted comparison operators
# in separate slots. Both spellings select the same public generic.
_GNU_INTRINSIC_OPERATORS = (
    None,
    None,
    "+",
    "-",
    "*",
    "/",
    "**",
    "//",
    ".and.",
    ".or.",
    ".eqv.",
    ".neqv.",
    "==",
    "/=",
    ">",
    ">=",
    "<",
    "<=",
    "==",
    "/=",
    ">",
    ">=",
    "<",
    "<=",
    ".not.",
    "=",
    None,
)
_GNU_PROCEDURE = re.compile(rb"\(\s*\(\s*PROCEDURE\s+([^()]*)\)")
_GNU_INTERFACE_REFERENCE = re.compile(rb"\(\s*[A-Z-]+\s+\d+\s+([1-9]\d*)\s")
_GNU_DERIVED_TYPE = re.compile(rb"\(\s*\(\s*DERIVED\s+[^()]*\)")
_GNU_ARGUMENT_TYPE = re.compile(
    rb"\(\s*(INTEGER|REAL|COMPLEX|LOGICAL|CHARACTER|DERIVED|CLASS)\s+(\d+)\s"
)
_GNU_ARRAY_SHAPE = re.compile(rb"\(\s*(-?\d{1,2})\s+\d+\s+([A-Z_]+)(?:\s|\))")
_GNU_ARGUMENT_ATTRIBUTES = frozenset(
    {b"ALLOCATABLE", b"OPTIONAL", b"POINTER", b"VALUE"}
)
_GNU_RESULT_TYPE = re.compile(rb"\(\s*(INTEGER|REAL|COMPLEX|LOGICAL)\s+([1-9]\d?)\s")
_GnuDeclaration = tuple[bytes, bytes, int, int]
# A PARAMETER declaration has attributes, components, typespec, namespace
# references, formal arguments and then its value. Require scalar type and
# value records that agree on the intrinsic family and kind.
_GNU_SCALAR_PARAMETER = re.compile(
    rb"\(\s*\(\s*PARAMETER\s+[^()]*\)\s*\(\s*\)\s*"
    rb"\(\s*(?P<type>INTEGER|LOGICAL)\s+(?P<kind>[1-9][0-9]?)\s+[^()]*\(\s*\)\s*\)\s*"
    rb"\d+\s+\d+\s*\(\s*\)\s*\(\s*CONSTANT\s*"
    rb"\(\s*(?P=type)\s+(?P=kind)\s+[^()]*\(\s*\)\s*\)\s+0\s+"
    rb"(?P<value>'-?[0-9]{1,39}'|[01])(?=[\s)])"
)


def _intel_name_table(
    data: bytes,
) -> tuple[int, dict[str, set[int]], dict[str, set[int]]]:
    """Read the version 13 indexed-name table, including named generics and USE associations."""
    if len(data) < 12 or data[:4] != b"\x0d\x00\x01\x00":
        raise SnapshotError("Unsupported Intel Fortran module format")
    table, count = struct.unpack_from("<II", data, 4)
    if not 12 <= table <= len(data) or count > (len(data) - table) // 17:
        raise SnapshotError("Invalid Intel Fortran module name table")
    definitions: dict[str, set[int]] = {}
    generics: dict[str, set[int]] = {}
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
        is_generic = name.startswith(b"gen@")
        spelling, sep, owner = name[:-1].removeprefix(b"gen@").partition(b"+")
        owner, renamed, original = owner.partition(b"=")
        if _IDENTIFIER.fullmatch(spelling) and (
            not sep
            or (
                _IDENTIFIER.fullmatch(owner)
                and (not renamed or _IDENTIFIER.fullmatch(original))
            )
        ):
            key = spelling.decode("ascii").lower()
            offsets = definitions.setdefault(key, set())
            if is_generic:
                generics.setdefault(key, set()).add(definition)
            else:
                offsets.add(definition)
        cursor = end
    if cursor != len(data):
        raise SnapshotError("Unexpected bytes after Intel Fortran module name table")
    return table, definitions, generics


def _intel_generic_members(
    data: bytes, table: int, offset: int, procedures: set[tuple[str, int]]
) -> tuple[str, ...] | None:
    # A v13 generic stores tag 15, a 32-bit member count, and ordered name/index pairs.
    cursor = offset + 72
    if cursor > table or data[offset + 63] != 15:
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


def _intel_generics(
    data: bytes,
    table: int,
    confirmed: set[str],
    definitions: dict[str, set[int]],
    generics: dict[str, set[int]],
) -> tuple[FortranGeneric, ...]:
    procedures = {
        (name, struct.unpack_from("<I", data, offset + 56)[0])
        for name, offsets in definitions.items()
        for offset in offsets
        if offset + 63 < table and data[offset + 63] in IFX_PROCEDURE_TAGS
    }
    result = []
    for name in sorted(confirmed & generics.keys()):
        alternatives = generics[name]
        if len(alternatives) == 1:
            members = _intel_generic_members(
                data, table, next(iter(alternatives)), procedures
            )
            if members is not None:
                result.append(FortranGeneric(name, members))
    return tuple(result)


def _intel_scalar_parameter(
    data: bytes, offset: int, table: int, name: str
) -> FortranIntegerParameter | FortranLogicalParameter | None:
    # Version 13 stores the declared type and constant type separately. A
    # scalar INTEGER or LOGICAL parameter has the same intrinsic type at both
    # positions, followed by an eight-byte payload. Arrays have a descriptor.
    if offset + _INTEL_CONSTANT_RECORD_BYTES > table:
        return None
    declared = offset + _INTEL_DEFINITION_TYPE
    constant = offset + _INTEL_CONSTANT_TYPE
    type_code = data[declared]
    if (
        data[declared - 1] != _INTEL_PARAMETER_TAG
        or data[declared : declared + 4] != data[constant : constant + 4]
        or any(data[declared + 1 : declared + 4])
        or data[offset + 10] & _INTEL_ARRAY_DESCRIPTOR
    ):
        return None
    value = struct.unpack_from("<q", data, offset + _INTEL_CONSTANT_VALUE)[0]
    if (kind := _INTEL_INTEGER_KINDS.get(type_code)) is not None:
        if -(1 << (kind * 8 - 1)) <= value < (1 << (kind * 8 - 1)):
            return FortranIntegerParameter(name, kind, value)
    elif (kind := _INTEL_LOGICAL_KINDS.get(type_code)) is not None and value in (
        -1,
        0,
        1,
    ):
        return FortranLogicalParameter(name, kind, value != 0)
    return None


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
    """Extract facts for public names confirmed by closed USE ONLY probes."""
    module = _module_name(path)
    try:
        with path.open("rb") as stream:
            data = stream.read(_MAX_MODULE_BYTES + 1)
    except OSError as exc:
        raise SnapshotError(f"Cannot read Fortran module: {exc}") from exc
    if len(data) > _MAX_MODULE_BYTES:
        raise SnapshotError("Intel Fortran module exceeds the size limit")
    table, definitions, generics = _intel_name_table(data)
    candidates = sorted(definitions)
    compiler = shutil.which(os.environ.get("ABICHECK_IFX", "ifx"))
    if compiler is None:
        raise SnapshotError(
            "Intel Fortran module inspection requires ifx. Set ABICHECK_IFX to the compiler path."
        )
    command = [
        os.path.abspath(compiler),
        "-I",
        str(path.resolve().parent),
    ]
    for include in includes:
        command.extend(("-I", str(include.resolve())))
    confirmed = set()
    with TemporaryDirectory(prefix="abicheck-ifx-") as directory:
        source = Path(directory) / "abi_probe.f90"
        syntax_command = [command[0], "-syntax-only", *command[1:]]
        # A successful module-only import distinguishes an empty public name
        # inventory from a probe failing before it reaches any USE ONLY names.
        _probe(syntax_command, source, module, ())
        for start in range(0, len(candidates), _BATCH_SIZE):
            confirmed.update(
                _probe(
                    syntax_command,
                    source,
                    module,
                    candidates[start : start + _BATCH_SIZE],
                )
            )
        machine_procedures = read_ifx_procedures(
            command, source, module, data, table, definitions, confirmed
        )
    imports = tuple(sorted(confirmed))
    integers, logicals = [], []
    for name in imports:
        offsets = definitions[name]
        if len(offsets) != 1:
            continue
        parameter = _intel_scalar_parameter(data, next(iter(offsets)), table, name)
        if isinstance(parameter, FortranIntegerParameter):
            integers.append(parameter)
        elif isinstance(parameter, FortranLogicalParameter):
            logicals.append(parameter)
    return FortranModule(
        module,
        imports,
        tuple(integers),
        logical_parameters=tuple(logicals),
        machine_procedures=machine_procedures,
        generics=_intel_generics(data, table, confirmed, definitions, generics),
    )


def _module_name(path: Path) -> str:
    module = path.stem.lower()
    if not _IDENTIFIER.fullmatch(module.encode("utf8")):
        raise SnapshotError(f"Invalid Fortran module filename: {path.name}")
    return module


def _gnu_tables(module: bytes) -> list[tuple[int, int]]:
    header = _GNU_HEADER.match(module)
    if header is None:
        raise SnapshotError("Unsupported GNU Fortran module format")
    # GNU's last top-level list is the public symtree. Its rows hold a
    # spelling, an ambiguity flag and a reference into the declaration table.
    depth = 0
    start = 0
    tables = []
    previous = header.end()
    for match in _GNU_TOKEN.finditer(module, previous):
        if module[previous : match.start()].strip():
            raise SnapshotError("Malformed GNU Fortran module token")
        previous = match.end()
        token = match.group()
        if token == b"(":
            if not depth:
                start = match.end()
            depth += 1
        elif token == b")" and depth:
            depth -= 1
            if not depth:
                tables.append((start, match.start()))
        elif not depth:
            raise SnapshotError("Malformed GNU Fortran module table")
    if depth or len(tables) != 8 or module[previous:].strip():
        raise SnapshotError("Truncated GNU Fortran module")
    return tables


def _gnu_name_entries(
    module: bytes, cursor: int, end: int, entry: re.Pattern[bytes]
) -> Iterator[tuple[str, re.Match[bytes]]]:
    while cursor < end:
        while cursor < end and module[cursor : cursor + 1].isspace():
            cursor += 1
        if cursor == end:
            break
        row = entry.match(module, cursor, end)
        if row is None:
            raise SnapshotError("Invalid GNU Fortran public-name entry")
        if _IDENTIFIER.fullmatch(row[1]):
            yield row[1].decode("ascii").lower(), row
        cursor = row.end()


def _gnu_declarations(
    module: bytes, start: int, end: int
) -> Iterator[tuple[bytes, bytes, bytes, int, int]]:
    # The declaration table is a sequence of records consisting of the ID,
    # three quoted strings, namespace reference, and one balanced list.
    header: list[bytes] = []
    depth = 0
    body_start = start
    for token in _GNU_TOKEN.finditer(module, start, end):
        value = token.group()
        if value == b"(":
            if not depth:
                if (
                    len(header) != 5
                    or not header[0].isdigit()
                    or not all(item.startswith(b"'") for item in header[1:3])
                ):
                    raise SnapshotError("Invalid GNU Fortran declaration header")
                body_start = token.start()
            depth += 1
        elif value == b")":
            depth -= 1
            if not depth:
                yield (
                    header[0],
                    header[1][1:-1],
                    header[2][1:-1],
                    body_start,
                    token.end(),
                )
                header.clear()
        elif not depth:
            header.append(value)
            if len(header) > 5:
                raise SnapshotError("Invalid GNU Fortran declaration header")
    if header:
        raise SnapshotError("Truncated GNU Fortran declaration")


def _gnu_fields(module: bytes, start: int, end: int) -> Iterator[bytes]:
    depth = 0
    field_start = start
    for token in _GNU_TOKEN.finditer(module, start, end):
        value = token.group()
        if value == b"(":
            if not depth:
                field_start = token.start()
            depth += 1
        elif value == b")":
            if not depth:
                return
            depth -= 1
            if not depth:
                yield module[field_start : token.end()]
        elif not depth:
            yield value


def _gnu_type_spec(field: bytes, qualified_names: dict[bytes, str]) -> str:
    match = _GNU_ARGUMENT_TYPE.match(field)
    if match is None:
        return ""
    family, kind_or_type = match.groups()
    if family in (b"DERIVED", b"CLASS"):
        if kind_or_type in qualified_names:
            return f"{family.decode('ascii')} {qualified_names[kind_or_type]}"
        return ""
    return b" ".join(match.groups()).decode("ascii")


def _gnu_argument(
    data: bytes, start: int, end: int, qualified_names: dict[bytes, str]
) -> FortranArgument | None:
    fields = tuple(islice(_gnu_fields(data, start + 1, end), 7))
    if len(fields) != 7 or not fields[0].startswith(b"("):
        return None
    attributes = fields[0][1:-1].split()
    if not attributes or b"DUMMY" not in attributes:
        return None
    flags = tuple(
        flag.decode("ascii")
        for flag in sorted(_GNU_ARGUMENT_ATTRIBUTES.intersection(attributes))
    )
    if attributes[0] == b"PROCEDURE":
        return FortranArgument("PROCEDURE", None, flags)
    if attributes[0] != b"VARIABLE":
        return None
    type_spec = _gnu_type_spec(fields[2], qualified_names)
    if b"DIMENSION" not in attributes:
        return FortranArgument(type_spec, 0, flags)
    array = _GNU_ARRAY_SHAPE.match(fields[6])
    if array is None:
        return FortranArgument(type_spec, None, flags)
    return FortranArgument(type_spec, int(array[1]), flags, array[2].decode("ascii"))


def _gnu_procedure(
    data: bytes, start: int, end: int, names: dict[bytes, str]
) -> tuple[str, list[bytes], str] | None:
    procedure = _GNU_PROCEDURE.match(data, start, end)
    if procedure is None:
        return None
    attributes = set(procedure[1].split())
    if b"GENERIC" in attributes:
        return None
    if b"SUBROUTINE" in attributes:
        flavor = "subroutine"
    elif b"FUNCTION" in attributes:
        flavor = "function"
    else:
        return None
    fields = tuple(islice(_gnu_fields(data, procedure.end(), end), 5))
    if len(fields) != 5 or not fields[4].startswith(b"("):
        return None
    references = fields[4][1:-1].split()
    if any(ref != b"0" and ref not in names for ref in references):
        return None
    result = _GNU_RESULT_TYPE.match(fields[1]) if flavor == "function" else None
    result_type = b" ".join(result.groups()).decode("ascii") if result else ""
    return flavor, references, result_type


def _gnu_callback(
    data: bytes,
    start: int,
    end: int,
    declarations: dict[bytes, _GnuDeclaration],
    names: dict[bytes, str],
) -> FortranCallback | None:
    fields = tuple(islice(_gnu_fields(data, start + 1, end), 3))
    attributes = set(fields[0][1:-1].split()[1:])
    # PROCEDURE(iface) stores its interface reference in the typespec. Inline
    # interfaces carry their own formal list directly in the dummy declaration.
    if b"PROCEDURE" in attributes and (
        reference := _GNU_INTERFACE_REFERENCE.match(fields[2])
    ):
        if reference[1] not in declarations:
            return None
        _, _, start, end = declarations[reference[1]]
    elif b"EXTERNAL" in attributes and not attributes.intersection({b"BODY", b"DECL"}):
        signature = _gnu_procedure(data, start, end, names)
        return FortranCallback(
            "implicit", result_type=signature[2] if signature else ""
        )
    signature = _gnu_procedure(data, start, end, names)
    if signature is None:
        return None
    flavor, refs, result = signature
    # Read the declared callback interface through its immediate formal list.
    # A further procedure-valued formal retains its category without expansion.
    arguments = tuple(
        _gnu_argument(data, *declarations[ref][2:], names) if ref != b"0" else None
        for ref in refs
    )
    return FortranCallback(flavor, arguments, result)


def _gnu_formal(
    data: bytes,
    ref: bytes,
    declarations: dict[bytes, _GnuDeclaration],
    names: dict[bytes, str],
) -> FortranArgument | None:
    if ref == b"0":
        return None
    _, _, start, end = declarations[ref]
    argument = _gnu_argument(data, start, end, names)
    if argument is not None and argument.type_spec == "PROCEDURE":
        return replace(
            argument, callback=_gnu_callback(data, start, end, declarations, names)
        )
    return argument


def _gnu_components(
    data: bytes, start: int, end: int, names: dict[bytes, str]
) -> tuple[FortranComponent, ...] | None:
    derived = _GNU_DERIVED_TYPE.match(data, start, end)
    if derived is None:
        return None
    fields = next(_gnu_fields(data, derived.end(), end), b"")
    if not fields.startswith(b"("):
        return None
    components = []
    for field in _gnu_fields(fields, 1, len(fields)):
        leading = tuple(islice(_gnu_fields(field, 1, len(field)), 3))
        if (
            len(leading) != 3
            or not leading[1].startswith(b"'")
            or not _IDENTIFIER.fullmatch(leading[1][1:-1])
        ):
            return None
        components.append(
            FortranComponent(
                leading[1][1:-1].decode("ascii").lower(),
                _gnu_type_spec(leading[2], names),
            )
        )
    if len({item.name for item in components}) != len(components):
        return None
    return tuple(components)


def _gnu_module_facts(module: str, data: bytes) -> FortranModule:
    tables = _gnu_tables(data)
    generics = {
        name: row[2].split()
        for name, row in _gnu_name_entries(data, *tables[2], _GNU_GENERIC_ENTRY)
    }
    names = set(generics)
    public_ids: dict[bytes, set[str]] = {}
    for name, row in _gnu_name_entries(data, *tables[-1], _GNU_PUBLIC_ENTRY):
        names.add(name)
        if row[2] == b"0":
            public_ids.setdefault(row[3], set()).add(name)
    declarations = {
        ref: (name, owner, start, end)
        for ref, name, owner, start, end in _gnu_declarations(data, *tables[6])
    }
    spellings = {
        ref: name.decode("ascii").lower()
        for ref, (name, _, _, _) in declarations.items()
        if name.isascii() and name
    }
    qualified_names = dict(spellings)
    for ref, (_, owner, _, _) in declarations.items():
        if ref in spellings and owner and owner.isascii():
            qualified_names[ref] = f"{owner.decode('ascii').lower()}::{spellings[ref]}"
    parameters: list[FortranIntegerParameter] = []
    logicals: list[FortranLogicalParameter] = []
    procedures: list[FortranProcedure] = []
    records: list[FortranRecord] = []
    for reference, aliases in public_ids.items():
        if reference not in declarations:
            continue
        _, _, start, end = declarations[reference]
        if value := _GNU_SCALAR_PARAMETER.match(data, start, end):
            kind, literal = int(value["kind"]), value["value"]
            if value["type"] == b"INTEGER" and literal.startswith(b"'"):
                parameters.extend(
                    FortranIntegerParameter(name, kind, int(literal[1:-1]))
                    for name in aliases
                )
            elif value["type"] == b"LOGICAL" and literal in (b"0", b"1"):
                logicals.extend(
                    FortranLogicalParameter(name, kind, literal == b"1")
                    for name in aliases
                )
        elif signature := _gnu_procedure(data, start, end, spellings):
            flavor, refs, result = signature
            # Reference zero denotes an alternate return, printed as * by gfortran.
            arguments = tuple(spellings[ref] if ref != b"0" else "*" for ref in refs)
            details = tuple(
                _gnu_formal(data, ref, declarations, qualified_names) for ref in refs
            )
            procedures.extend(
                FortranProcedure(name, flavor, arguments, result, details)
                for name in aliases
                if name not in generics
            )
        elif (
            components := _gnu_components(data, start, end, qualified_names)
        ) is not None:
            records.extend(FortranRecord(name, components) for name in aliases)
    interfaces = [
        FortranGeneric(name, tuple(sorted(spellings[ref] for ref in refs)))
        for name, refs in generics.items()
        if refs and all(ref in spellings for ref in refs)
    ]
    return FortranModule(
        module,
        tuple(sorted(names)),
        tuple(sorted(parameters, key=lambda p: p.name)),
        tuple(sorted(procedures, key=lambda p: p.name)),
        tuple(sorted(interfaces, key=lambda p: p.name)),
        tuple(sorted(records, key=lambda p: p.name)),
        _gnu_operator_interfaces(data, tables[:2], spellings),
        tuple(sorted(logicals, key=lambda p: p.name)),
    )


def _gnu_operator_interfaces(
    data: bytes, tables: Sequence[tuple[int, int]], spellings: dict[bytes, str]
) -> tuple[FortranGeneric, ...] | None:
    start, end = tables[0]
    rows = []
    cursor = start
    while row := _GNU_OPERATOR_ROW.match(data, cursor, end):
        rows.append(row[1].split())
        cursor = row.end()
    if len(rows) != len(_GNU_INTRINSIC_OPERATORS) or data[cursor:end].strip():
        return None
    references: dict[str, set[bytes]] = {}
    for name, ids in zip(_GNU_INTRINSIC_OPERATORS, rows, strict=True):
        if not ids:
            continue
        if name is None:
            return None
        label = "assignment(=)" if name == "=" else f"operator({name})"
        references.setdefault(label, set()).update(ids)
    for name, row in _gnu_name_entries(data, *tables[1], _GNU_GENERIC_ENTRY):
        references.setdefault(f"operator(.{name}.)", set()).update(row[2].split())
    if any(ref not in spellings for ids in references.values() for ref in ids):
        return None
    return tuple(
        FortranGeneric(name, tuple(sorted({spellings[ref] for ref in ids})))
        for name, ids in sorted(references.items())
        if ids
    )


def read_gnu_fortran_module(path: Path, includes: Sequence[Path] = ()) -> FortranModule:
    module = _module_name(path)
    try:
        with gzip.open(path, "rb") as stream:
            data = stream.read(_MAX_MODULE_BYTES + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise SnapshotError(f"Cannot decompress GNU Fortran module: {exc}") from exc
    if len(data) > _MAX_MODULE_BYTES:
        raise SnapshotError("GNU Fortran module exceeds the size limit")
    facts = _gnu_module_facts(module, data)
    if facts.records and (compiler := os.environ.get("ABICHECK_GFORTRAN")):
        from .fortran_record_layout import read_record_layouts

        return replace(
            facts, records=read_record_layouts(compiler, path, includes, facts)
        )
    return facts
