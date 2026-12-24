# SPDX-License-Identifier: Apache-2.0
"""Read public GNU Fortran record layouts from a compiler-generated object."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..errors import SnapshotError
from ..model.fortran_module import FortranModule, FortranRecord, FortranRecordLayout
from .dwarf_subtree_index import open_indexed_dwarf_info


def _read_layouts(path: Path, count: int) -> dict[int, FortranRecordLayout]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        target = (
            f"{elf['e_machine']}:{elf.elfclass}:{'le' if elf.little_endian else 'be'}"
        )
        report = {}
        for unit in open_indexed_dwarf_info(elf).iter_CUs():
            for item in unit.iter_DIEs():
                if item.tag != "DW_TAG_variable" or "DW_AT_type" not in item.attributes:
                    continue
                attr = item.attributes.get("DW_AT_name")
                if attr is None or not isinstance(attr.value, bytes):
                    continue
                index = attr.value.removeprefix(b"abicheck_record_")
                if index == attr.value or not index.isdigit() or int(index) >= count:
                    continue
                record = item.get_DIE_from_attribute("DW_AT_type")
                size = record.attributes.get("DW_AT_byte_size")
                if (
                    record.tag != "DW_TAG_structure_type"
                    or size is None
                    or type(size.value) is not int
                ):
                    continue
                offsets = []
                for field in record.iter_children():
                    name = field.attributes.get("DW_AT_name")
                    position = field.attributes.get("DW_AT_data_member_location")
                    if (
                        field.tag == "DW_TAG_member"
                        and name is not None
                        and isinstance(name.value, bytes)
                        and name.value.isascii()
                        and position is not None
                        and type(position.value) is int
                    ):
                        offsets.append(
                            (name.value.decode("ascii").lower(), position.value)
                        )
                report[int(index)] = FortranRecordLayout(
                    target, size.value, tuple(sorted(offsets))
                )
        return report


def read_record_layouts(
    compiler: str, path: Path, includes: Sequence[Path], module: FortranModule
) -> tuple[FortranRecord, ...]:
    executable = shutil.which(compiler)
    if executable is None:
        raise SnapshotError(f"GNU Fortran layout compiler is unavailable: {compiler}")
    imports = [
        f"use {module.name}, only: abicheck_type_{i} => {record.name}"
        for i, record in enumerate(module.records)
    ]
    declarations = [
        f"type(abicheck_type_{i}), target :: abicheck_record_{i}"
        for i in range(len(module.records))
    ]
    with TemporaryDirectory(prefix="abicheck-gnu-fortran-") as temporary:
        work = Path(temporary)
        source, output = work / "layout.f90", work / "layout.o"
        source.write_text(
            "\n".join(
                (
                    "module abicheck_layout_probe",
                    *imports,
                    "implicit none",
                    *declarations,
                    "end module",
                    "",
                )
            ),
            encoding="ascii",
        )
        command = [
            str(Path(executable).absolute()),
            "-fno-use-linker-plugin",
            "-gdwarf-4",
            "-c",
            str(source),
            "-o",
            str(output),
        ]
        for directory in (path.parent, *includes):
            command.extend(("-I", str(directory.resolve())))
        try:
            process = run_bounded(
                command,
                cwd=temporary,
                timeout=PROBE_HANG_TIMEOUT_S,
                capture_output=True,
                text=True,
                env={**os.environ, "LC_ALL": "C"},
            )
            if process.returncode:
                raise SnapshotError(
                    f"GNU Fortran layout probe failed for {path.name}: {process.stderr.strip()[-2000:]}"
                )
            layouts = _read_layouts(output, len(module.records))
        except (ELFError, OSError, subprocess.TimeoutExpired) as exc:
            raise SnapshotError(
                f"Cannot read GNU Fortran layout for {path.name}: {exc}"
            ) from exc
    if len(layouts) != len(module.records):
        raise SnapshotError(
            f"GNU Fortran layout probe emitted {len(layouts)}/{len(module.records)} record layouts for {path.name}"
        )
    return tuple(
        replace(record, layout=layouts[i]) for i, record in enumerate(module.records)
    )
