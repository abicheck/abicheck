# SPDX-License-Identifier: Apache-2.0
"""Audit the ELF metadata and relocation destinations of owner_reads fixtures.

python -B -m formal.experiments.live_tables /tmp/owners/{c17,c++17} \
    --out /tmp/tables.json --boundary /tmp/boundary

All ranges are half-open link-time virtual addresses within a single image.
Check the actual files, including unselected candidates. The diagnostic
observer uses libc and is outside the profile. The probe is counted separately
from the modeled files. No fixture is executed. Optional boundary generation
uses GNU as and ld.bfd to place the relocation table immediately before .data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
from collections import Counter
from io import BytesIO
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from . import owner_reads as owners
from .alias_reads import LEFT, RIGHT, SHARED, Case, assembly
from .needed_graph import LINK

Report = dict[str, Any]
Span = tuple[int, int]
KINDS = {6: "GLOB_DAT", 7: "JUMP_SLOT", 8: "RELATIVE"}


def require(ok: bool, detail: object) -> None:
    if not ok:
        raise ValueError(detail)


def gap(a: Span, b: Span) -> int:
    return max(a[0] - b[1], b[0] - a[1])


def inspect(raw: bytes) -> Report:
    elf = ELFFile(BytesIO(raw))
    require(
        elf.elfclass == 64 and elf.little_endian and elf["e_machine"] == "EM_X86_64",
        "ELF profile",
    )
    fmt = elf.structs
    # Parse raw headers directly. DynamicSegment would search section headers
    # for a linked string table even when reading a program header.
    headers = [
        fmt.Elf_Phdr.parse(raw[elf["e_phoff"] + i * elf["e_phentsize"] :])
        for i in range(elf["e_phnum"])
    ]
    loads = [p for p in headers if p.p_type == "PT_LOAD"]
    (dyn,) = [p for p in headers if p.p_type == "PT_DYNAMIC"]

    def offset(addr: int, size: int, write: bool = False) -> int:
        (p,) = [
            p
            for p in loads
            if p.p_vaddr <= addr and addr + size <= p.p_vaddr + p.p_filesz
        ]
        pos = p.p_offset + addr - p.p_vaddr
        require(pos + size <= len(raw) and size > 0, (addr, size))
        require(p.p_filesz <= p.p_memsz and (p.p_flags & (2 if write else 4)) != 0, p)
        return pos

    def read(addr: int, size: int) -> bytes:
        pos = offset(addr, size)
        return raw[pos : pos + size]

    require(offset(dyn.p_vaddr, dyn.p_filesz) == dyn.p_offset, dyn)
    require(dyn.p_memsz == dyn.p_filesz and dyn.p_filesz % 16 == 0, dyn)
    tables = {"PT_DYNAMIC": (dyn.p_vaddr, dyn.p_vaddr + dyn.p_filesz)}
    tags: dict[str, int] = {}
    null_end = None
    for va in range(*tables["PT_DYNAMIC"], 16):
        row = fmt.Elf_Dyn.parse(read(va, 16))
        if row.d_tag == "DT_NULL":
            require(row.d_val == 0, row)
            null_end = null_end or va + 16
        else:
            require(
                null_end is None
                and (row.d_tag == "DT_NEEDED" or row.d_tag not in tags),
                row,
            )
            tags[row.d_tag] = row.d_val
    require(null_end is not None, "missing DT_NULL")
    require(not {"DT_REL", "DT_RELR", "DT_GNU_HASH"}.intersection(tags), tags)

    def table(name: str, size: int) -> bytes:
        addr = tags[name]
        tables[name] = (addr, addr + size)
        return read(addr, size)

    # The SysV chain count also counts the null symbol.
    buckets, count = struct.unpack("<II", read(tags["DT_HASH"], 8))
    require(buckets > 0 and count > 0 and tags["DT_SYMENT"] == 24, tags)
    table("DT_HASH", 4 * (2 + buckets + count))
    strings = table("DT_STRTAB", tags["DT_STRSZ"])
    syms = table("DT_SYMTAB", 24 * count)
    table("DT_VERSYM", 2 * count)
    names = []
    for i in range(count):
        start = fmt.Elf_Sym.parse(syms[24 * i :]).st_name
        names.append(strings[start : strings.index(b"\0", start)].decode("ascii"))

    # These profiles have one contiguous auxiliary record per definition or
    # requirement. Validate the links rather than counting inter-table padding.
    for key, head, aux, field in (
        ("DT_VERDEF", fmt.Elf_Verdef, fmt.Elf_Verdaux, "vd"),
        ("DT_VERNEED", fmt.Elf_Verneed, fmt.Elf_Vernaux, "vn"),
    ):
        if key not in tags:
            continue
        length = head.sizeof() + aux.sizeof()
        num = tags[key + "NUM"]
        buf = table(key, length * num)
        for i in range(num):
            rec = head.parse(buf[i * length :])
            item = aux.parse(buf[i * length + rec[field + "_aux"] :])
            require(
                rec[field + "_cnt"] == 1 and rec[field + "_aux"] == head.sizeof(), rec
            )
            require(rec[field + "_next"] == (length if i + 1 < num else 0), rec)
            require(item[field + "a_next"] == 0, item)

    writes = []
    for key, size_key in (("DT_RELA", "DT_RELASZ"), ("DT_JMPREL", "DT_PLTRELSZ")):
        if key not in tags:
            continue
        require(
            tags["DT_RELAENT"] == 24 if key == "DT_RELA" else tags["DT_PLTREL"] == 7,
            tags,
        )
        buf = table(key, tags[size_key])
        require(len(buf) % 24 == 0, key)
        for pos in range(0, len(buf), 24):
            r = fmt.Elf_Rela.parse(buf[pos:])
            kind = KINDS[r.r_info_type]
            require((kind == "JUMP_SLOT") == (key == "DT_JMPREL"), r)
            require(
                (kind == "RELATIVE") == (r.r_info_sym == 0) and r.r_offset % 8 == 0, r
            )
            writes.append(
                {
                    "source": key,
                    "row": tags[key] + pos,
                    "type": kind,
                    "symbol": names[r.r_info_sym] or None,
                    "addend": r.r_addend,
                    "target": (r.r_offset, r.r_offset + 8),
                    "file_offset": offset(r.r_offset, 8, write=True),
                }
            )

    require(bool(writes), "no relocations")
    spans = [*tables.values(), *(w["target"] for w in writes)]
    for a, b in combinations(spans, 2):
        require(gap(a, b) >= 0, ("overlap", a, b))
    return {
        "tables": tables,
        "first_null_end": null_end,
        "writes": writes,
        "min_gap": min(gap(w["target"], t) for w in writes for t in tables.values()),
        "min_gap_without_dynamic": min(
            gap(w["target"], t)
            for w in writes
            for k, t in tables.items()
            if k != "PT_DYNAMIC"
        ),
    }


def campaign(root: Path, images: dict[str, Report]) -> Report:
    receipt = json.loads((root / "receipt.json").read_text())
    host = receipt["host"]
    files = {
        "client": host["client"],
        "probe": host["probe"],
        LEFT: host["left"],
        RIGHT: host["right"],
    }
    for spec, case in zip(owners.CASES, receipt["cases"], strict=True):
        require(case["case"] == spec.name, case["case"])
        roles = {role for role in (*spec.order, "before") if getattr(spec, role)}
        require(case["files"].keys() == roles, spec.name)
        for role, offer in case["files"].items():
            name = getattr(spec, role)
            require(offer["name"] == name, offer)
            path = (
                f"preload/{name}/{owners.BEFORE}"
                if role == "before"
                else f"{spec.name}/{role}/{SHARED}"
            )
            require(files.setdefault(path, offer["sha256"]) == offer["sha256"], path)
    actual = {str(p.relative_to(root)) for p in root.rglob("*.so.1")}
    require(actual == files.keys() - {"client", "probe"}, root)
    for path, digest in files.items():
        raw = (root / path).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == digest, root / path)
        if digest not in images:
            images[digest] = inspect(raw)
        expected = {
            "client": ["JUMP_SLOT"] * 2,
            "probe": ["JUMP_SLOT"] * 2,
            LEFT: ["GLOB_DAT"],
            RIGHT: ["GLOB_DAT"],
        }.get(path, ["RELATIVE"] * 2)
        writes = images[digest]["writes"]
        require([w["type"] for w in writes] == expected, path)
        if path in (LEFT, RIGHT):
            require(writes[0]["target"][0] == host["got"], path)
    return {
        "compiler": receipt["compiler"],
        "standard": receipt["standard"],
        "linker": receipt["linker"],
        "cases": len(receipt["cases"]),
        "files": files,
    }


def totals(rows: list[Report]) -> Report:
    # LiveTags re-reads PT_DYNAMIC before each round of linked table reads.
    tables = sum(len(r["tables"]) for r in rows)
    pairs = sum(len(r["tables"]) * len(r["writes"]) for r in rows)
    writes = Counter(w["type"] for r in rows for w in r["writes"])
    return {
        "images": len(rows),
        "tables": tables,
        "tables_without_dynamic": tables - len(rows),
        "table_bytes": sum(b - a for r in rows for a, b in r["tables"].values()),
        "writes": writes,
        "table_write_pairs": pairs,
        "table_write_pairs_without_dynamic": pairs - writes.total(),
        "write_pairs": sum(
            len(r["writes"]) * (len(r["writes"]) - 1) // 2 for r in rows
        ),
        "min_gap": min(r["min_gap"] for r in rows),
        "min_gap_without_dynamic": min(r["min_gap_without_dynamic"] for r in rows),
    }


def boundary(directory: Path) -> Report:
    """Link a normal owner with no spare null rows and adjacent metadata."""
    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "owner.s").write_text(assembly(Case("boundary")), encoding="ascii")
        (base / "version").write_text("TAG_1.0 { global: *; };\n", encoding="ascii")
        (base / "layout.ld").write_text(
            "SECTIONS { .rela.dyn : { *(.rela.data*) } } INSERT BEFORE .data;\n",
            encoding="ascii",
        )
        subprocess.run(["as", "--64", "-o", "owner.o", "owner.s"], cwd=base, check=True)
        subprocess.run(
            [
                *LINK,
                "--spare-dynamic-tags=1",
                "-T",
                "layout.ld",
                "-shared",
                "-soname",
                SHARED,
                "--version-script",
                "version",
                "-o",
                SHARED,
                "owner.o",
            ],
            cwd=base,
            check=True,
        )
        raw = (base / SHARED).read_bytes()
    result = inspect(raw)
    tables = result["tables"]
    require(
        result["first_null_end"] == tables["PT_DYNAMIC"][1] == tables["DT_RELA"][0],
        tables,
    )
    require(tables["DT_RELA"][1] == result["writes"][0]["target"][0], result)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / SHARED
    if path.exists():
        require(path.read_bytes() == raw, f"refusing to replace {path}")
    else:
        path.write_bytes(raw)
    return {"sha256": hashlib.sha256(raw).hexdigest(), **result}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "roots", nargs="+", type=Path, help="owner_reads language directories"
    )
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--boundary", type=Path, help="also link a separate adjacent owner in DIR"
    )
    args = parser.parse_args()
    images: dict[str, Report] = {}
    runs = [campaign(root, images) for root in args.roots]
    modeled = [h for run in runs for path, h in run["files"].items() if path != "probe"]
    report = {
        "campaigns": runs,
        "images_by_sha256": images,
        "modeled_paths": totals([images[h] for h in modeled]),
        "modeled_distinct": totals([images[h] for h in set(modeled)]),
        "probe_paths": totals([images[r["files"]["probe"]] for r in runs]),
        "distinct_including_probe": totals(list(images.values())),
    }
    if args.boundary:
        report["boundary"] = boundary(args.boundary)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"{len(runs)} campaigns, {len(modeled)} modeled paths, {len(set(modeled))} distinct, all disjoint"
    )


if __name__ == "__main__":
    main()
