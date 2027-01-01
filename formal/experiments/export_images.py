# SPDX-License-Identifier: Apache-2.0
"""Emit shared, kernel-checked ELF literals for export_native.load rows.

The sectionless files supply every field of the proposed receipts. Lean
checks them against the full images, independently of the Python decoder.
"""

from __future__ import annotations

import struct
from io import BytesIO

from elftools.elf.elffile import ELFFile

from . import export_native
from .graph_witness import literals, name_bytes


def _receipt(raw: bytes, app: bool) -> str:
    elf = ELFFile(BytesIO(raw))
    (dynamic,) = elf.iter_segments("PT_DYNAMIC")
    tags = {t.entry.d_tag: t.entry.d_val for t in dynamic.iter_tags()}

    def offset(va: int, size: int) -> int:
        (pos,) = elf.address_offsets(va, size)
        return pos

    # For the single version requirement use vna_name of its first aux
    # row. For the definition skip the base node and use its vda_name.
    aux = tags["DT_VERNEED"] + 16 + 8 if app else tags["DT_VERDEF"] + 28 + 20
    (index,) = struct.unpack_from("<I", raw, offset(aux, 4))
    strings = offset(tags["DT_STRTAB"], tags["DT_STRSZ"])
    version = list(
        raw[strings + index : raw.index(0, strings + index, strings + tags["DT_STRSZ"])]
    )
    if app:
        (rel,) = dynamic.get_relocation_tables()["RELA"].iter_relocations()
        symbol = dynamic.get_symbol(rel["r_info_sym"])
        (lib,) = dynamic.iter_tags("DT_NEEDED")
        pc = elf["e_entry"]
        (disp,) = struct.unpack_from("<i", raw, offset(pc + 1, 4))
        reader = pc + 5 + disp
        mode = raw[offset(reader + 8, 1)]
        width = {0: 0, 0x40: 1, 0x80: 4}[mode]
        pos = offset(reader + 9, width + 1)
        field = int.from_bytes(raw[pos : pos + width], "little", signed=True)
        need = f"⟨{name_bytes(lib.needed)}, {name_bytes(symbol.name)}, {version}, {rel['r_offset']}⟩"
        return f"Head := ⟨{need}, {field}⟩"

    (soname,) = dynamic.iter_tags("DT_SONAME")
    (obj,) = (s for s in dynamic.iter_symbols() if isinstance(s["st_shndx"], int))
    addr, size = obj["st_value"], obj["st_size"]
    start = offset(addr, size)
    data = list(raw[start : start + size])
    offer = f"⟨{name_bytes(soname.soname)}, {name_bytes(obj.name)}, {version}, {addr}, {size}⟩"
    return f"Body := ⟨{offer}, {data}⟩"


def images(
    rows: list[export_native.Export],
) -> tuple[str, dict[bytes, tuple[str, str, str]]]:
    """Return declarations inside a namespace and the three names per image."""
    apps = dict.fromkeys(raw for row in rows for raw in (row.oldApp, row.newApp))
    libs = dict.fromkeys(raw for row in rows for raw in (row.oldLib, row.newLib))
    names = {}
    checks = []
    for group, stem, result, scan in (
        (apps, "app", "head", "scanApp"),
        (libs, "lib", "body", "scanLib"),
    ):
        for i, raw in enumerate(group):
            if raw in names:
                raise ValueError("same bytes used as both executable and DSO")
            image, receipt, proof = f"{stem}{i}", f"{result}{i}", f"{stem}{i}_checked"
            names[raw] = image, receipt, proof
            checks.append(
                f"def {receipt} : {_receipt(raw, group is apps)}\n"
                f"theorem {proof} : {scan} {image} = some {receipt} := by decide +kernel"
            )
    shared = literals({raw: name for raw, (name, _, _) in names.items()})
    return "\n\n".join(
        ["open GnuImage ExportBuild ExportTables", shared, *checks]
    ), names
