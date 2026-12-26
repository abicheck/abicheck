# SPDX-License-Identifier: Apache-2.0
"""Read Intel procedure types by compiling pointers to imported interfaces."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..dwarf_utils import attr_int, attr_str, resolve_die_ref
from ..model.fortran_module import FortranMachineProcedure
from .dwarf_subtree_index import open_indexed_dwarf_info

_BATCH = 36
IFX_PROCEDURE_TAGS = frozenset((8, 9, 13, 14))
_POINTER_PREFIX = "abi_pointer_"
_INDIRECT = {
    "DW_TAG_pointer_type": "pointer",
    "DW_TAG_reference_type": "reference",
    "DW_TAG_const_type": "const",
    "DW_TAG_volatile_type": "volatile",
}


def _type_target(die: Any) -> Any:
    if "DW_AT_type" in die.attributes:
        return resolve_die_ref(die, "DW_AT_type", die.cu)
    return None


def _argument_types(procedure: Any, depth: int) -> tuple[str, ...]:
    return tuple(
        _type_spelling(_type_target(child), depth)
        for child in procedure.iter_children()
        if child.tag == "DW_TAG_formal_parameter"
    )


def _type_spelling(die: Any, depth: int = 0) -> str:
    if die is None or depth >= 8:
        return ""
    name = attr_str(die, "DW_AT_name")
    size = attr_int(die, "DW_AT_byte_size")
    if die.tag == "DW_TAG_base_type":
        return f"{name} [{size} bytes, encoding {attr_int(die, 'DW_AT_encoding')}]"
    if die.tag in (
        "DW_TAG_structure_type",
        "DW_TAG_union_type",
        "DW_TAG_enumeration_type",
    ):
        return f"{name} [{size} bytes]" if name else ""
    if die.tag == "DW_TAG_typedef":
        return _type_spelling(_type_target(die), depth + 1)
    if die.tag == "DW_TAG_string_type":
        if "DW_AT_byte_size" in die.attributes:
            return f"character [{size} bytes]"
        return ""
    if die.tag in _INDIRECT:
        target = _type_spelling(_type_target(die), depth + 1)
        return f"{_INDIRECT[die.tag]}({target})" if target else ""
    if die.tag == "DW_TAG_array_type":
        target = _type_spelling(_type_target(die), depth + 1)
        return f"array({target})" if target else ""
    if die.tag == "DW_TAG_subroutine_type":
        arguments = _argument_types(die, depth + 1)
        if not all(arguments):
            return ""
        result = _type_spelling(_type_target(die), depth + 1)
        if "DW_AT_type" in die.attributes:
            return f"function({', '.join(arguments)}) -> {result}" if result else ""
        return f"subroutine({', '.join(arguments)})"
    return ""


def _read_compiler_object(
    path: Path, names: Sequence[str]
) -> list[FortranMachineProcedure]:
    found = []
    with path.open("rb") as stream:
        info = open_indexed_dwarf_info(ELFFile(stream))
        for unit in info.iter_CUs():
            for die in unit.iter_DIEs():
                if die.tag != "DW_TAG_variable":
                    continue
                name = attr_str(die, "DW_AT_name")
                index = name.removeprefix(_POINTER_PREFIX)
                if not name.startswith(_POINTER_PREFIX) or not index.isdecimal():
                    continue
                position = int(index)
                if position >= len(names):
                    continue
                pointer = _type_target(die)
                procedure = _type_target(pointer) if pointer is not None else None
                if procedure is None or procedure.tag != "DW_TAG_subroutine_type":
                    continue
                found.append(
                    FortranMachineProcedure(
                        names[position],
                        "DW_AT_type" in procedure.attributes,
                        _type_spelling(_type_target(procedure)),
                        _argument_types(procedure, 0),
                    )
                )
    return found


def _measure_batch(
    command: Sequence[str], source: Path, module: str, names: Sequence[str]
) -> list[FortranMachineProcedure]:
    imports = [
        f"use {module}, only: abi_input_{i} => {name}" for i, name in enumerate(names)
    ]
    pointers = [
        f"procedure(abi_input_{i}), pointer :: {_POINTER_PREFIX}{i}"
        for i in range(len(names))
    ]
    use_pointers = [f"nullify({_POINTER_PREFIX}{i})" for i in range(len(names))]
    source.write_text(
        "\n".join(
            [
                "subroutine abi_probe",
                *imports,
                "implicit none",
                *pointers,
                *use_pointers,
                "end subroutine",
                "",
            ]
        ),
        encoding="utf-8",
    )
    obj = source.with_suffix(".o")
    try:
        completed = run_bounded(
            [*command, "-g", "-O0", "-c", str(source), "-o", str(obj)],
            cwd=str(source.parent),
            env={**os.environ, "LC_ALL": "C"},
            capture_output=True,
            text=True,
            timeout=PROBE_HANG_TIMEOUT_S,
        )
        if completed.returncode == 0:
            return _read_compiler_object(obj, names)
    except (OSError, ELFError, subprocess.TimeoutExpired):
        return []
    if len(names) == 1 or f"{source}(" not in completed.stderr:
        return []
    middle = len(names) // 2
    return _measure_batch(command, source, module, names[:middle]) + _measure_batch(
        command, source, module, names[middle:]
    )


def read_ifx_procedures(
    command: Sequence[str],
    source: Path,
    module: str,
    data: bytes,
    table: int,
    definitions: Mapping[str, set[int]],
    confirmed: set[str],
) -> tuple[FortranMachineProcedure, ...]:
    names = sorted(
        name
        for name in confirmed
        if any(
            offset + 63 < table and data[offset + 63] in IFX_PROCEDURE_TAGS
            for offset in definitions[name]
        )
    )
    observed = {}
    for start in range(0, len(names), _BATCH):
        for entry in _measure_batch(
            command, source, module, names[start : start + _BATCH]
        ):
            observed[entry.name] = entry
    return tuple(observed[name] for name in sorted(observed))
