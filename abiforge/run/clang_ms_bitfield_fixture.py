"""Observe compiled bit-field masks and ABI signatures on real Linux ELFs."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.model.clang_ms_bitfields import BASE_BITS, RECORDS, Profile
from abiforge.model.layout_model import Layout, Record
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.single_factors import run

LIBRARY = "libclang_bitfields.so"
_PROBE_NAMES = {"bitfield_size", "bitfield_alignment", "bitfield_byte"}
_EXPORTS = _PROBE_NAMES | {f"echo_{record.name}" for record in RECORDS}


def _echo(record: Record) -> str:
    return f"{record.spelling} echo_{record.name}({record.spelling} value)"


def _byte_probe(index: int, record: Record) -> str:
    writes = []
    for idx, field in enumerate(m for m in record.members if m.name is not None):
        bits = BASE_BITS[field.ctype] if field.width is None else field.width
        value = "-1" if field.ctype.startswith("signed") else f"0x{(1 << bits) - 1:x}u"
        writes.append(f"case {idx}: value.{field.name} = {value}; break;")
    return (
        f"case {index}: {{ {record.spelling} value; memset(&value, 0, sizeof(value));\n"
        f"    switch (member) {{ {' '.join(writes)} default: return 0; }}\n"
        "    if (index >= sizeof(value)) return 0;\n"
        "    return ((const unsigned char *)&value)[index];\n"
        "}"
    )


def write_sources(work: Path) -> None:
    work.mkdir(parents=True)
    records = "\n".join(record.render() for record in RECORDS)
    declarations = "\n".join(_echo(record) + ";" for record in RECORDS)
    (work / "api.h").write_text(
        records + "\n"
        '#ifdef __cplusplus\nextern "C" {\n#endif\n' + declarations + "\n"
        "unsigned bitfield_size(unsigned record);\n"
        "unsigned bitfield_alignment(unsigned record);\n"
        "unsigned bitfield_byte(unsigned record, unsigned member, unsigned index);\n"
        "#ifdef __cplusplus\n}\n#endif\n",
        encoding="utf-8",
    )
    echoes = "\n".join(_echo(record) + " { return value; }" for record in RECORDS)
    size_cases = "\n".join(
        f"case {idx}: return sizeof({record.spelling});"
        for idx, record in enumerate(RECORDS)
    )
    align_cases = "\n".join(
        f"case {idx}: return __alignof__({record.spelling});"
        for idx, record in enumerate(RECORDS)
    )
    byte_cases = "\n".join(
        _byte_probe(idx, record) for idx, record in enumerate(RECORDS)
    )
    (work / "provider.c").write_text(
        '#include "api.h"\n#include <string.h>\n' + echoes + "\n"
        f"unsigned bitfield_size(unsigned record) {{ switch (record) {{ {size_cases}\n"
        "    default: return 0; } }\n"
        f"unsigned bitfield_alignment(unsigned record) {{ switch (record) {{ {align_cases}\n"
        "    default: return 0; } }\n"
        "unsigned bitfield_byte(unsigned record, unsigned member, unsigned index) {\n"
        f"    switch (record) {{ {byte_cases}\n    default: return 0; }}\n"
        "}\n",
        encoding="utf-8",
    )
    fields = ", ".join(str(sum(m.name is not None for m in r.members)) for r in RECORDS)
    (work / "client.c").write_text(
        '#include "api.h"\n#include <stdio.h>\n'
        "int main(void) {\n"
        f"    static const unsigned fields[] = {{{fields}}};\n"
        "    for (unsigned record = 0; record < sizeof(fields) / sizeof(*fields); ++record) {\n"
        "        unsigned size = bitfield_size(record);\n"
        '        printf("%u %u", size, bitfield_alignment(record));\n'
        "        for (unsigned field = 0; field < fields[record]; ++field) {\n"
        "            putchar(' ');\n"
        "            for (unsigned byte = 0; byte < size; ++byte)\n"
        '                printf("%02x", bitfield_byte(record, field, byte));\n'
        "        }\n"
        "        putchar('\\n');\n"
        "    }\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )


def _build_flags(profile: Profile) -> list[str]:
    return [
        "-m64",
        "-x",
        profile.language,
        *profile.flags,
        "-fPIC",
        "-fno-color-diagnostics",
    ]


def build_provider(
    driver: str, work: Path, out: Path, profile: Profile
) -> tuple[Path, Path, Path, list[str]]:
    out.mkdir()
    obj = out / "provider.o"
    compiled = run(
        [
            driver,
            *_build_flags(profile),
            "-gdwarf-5",
            "-fdebug-compilation-dir=/abiforge/clang-ms-bitfields",
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
    )
    diagnostics = compiled.stderr.splitlines()
    if compiled.stdout or any(
        "[-Wunused-command-line-argument]" not in line for line in diagnostics
    ):
        raise ValueError(f"{profile.name}: unexpected compiler output {compiled}")
    library = out / LIBRARY
    run(
        [
            driver,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{LIBRARY}",
            "-Wl,-z,defs",
            obj,
            "-o",
            library,
        ],
        out,
    )
    stripped = out / "stripped" / LIBRARY
    stripped.parent.mkdir()
    run(["strip", "--strip-debug", "-o", stripped, library], out)
    if set(dynamic_symbols(stripped, "--defined-only")) != _EXPORTS:
        raise ValueError(f"{stripped}: unexpected exported symbols")
    with stripped.open("rb") as stream:
        if ELFFile(stream).has_dwarf_info(strict=True):
            raise ValueError(f"{stripped}: expected a stripped L2 input")
    return obj, library, stripped, diagnostics


def freeze_client(driver: str, work: Path, baseline: Path) -> Path:
    client = work / "client"
    run(
        [driver, "-std=c11", "-O2", "client.c", baseline, "-Wl,-z,now", "-o", client],
        work,
    )
    if not _PROBE_NAMES <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError("the frozen bit-field client did not import the layout probes")
    return client


def _field_masks(record: Record, layout: Layout) -> list[int]:
    return [
        ((1 << (m.width if m.width is not None else BASE_BITS[m.ctype])) - 1)
        << layout.offsets[m.name]
        for m in record.members
        if m.name is not None
    ]


def observe_client(client: Path, library: Path, profile: Profile) -> dict[str, Any]:
    result = subprocess.run(
        [client],
        env={**os.environ, "LD_LIBRARY_PATH": str(library.parent), "LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    if result.stderr:
        raise ValueError(f"{profile.name}: unexpected client stderr: {result.stderr}")
    layouts = profile.layouts()
    observed = {}
    for record, line in zip(RECORDS, result.stdout.splitlines(), strict=True):
        size, align, *masks = line.split()
        want = layouts[record.name]
        actual = [int.from_bytes(bytes.fromhex(value), "little") for value in masks]
        if (int(size) * 8, int(align) * 8, actual) != (
            want.size,
            want.align,
            _field_masks(record, want),
        ):
            raise ValueError(
                f"{profile.name}, {record.name}: unexpected storage bytes {line}"
            )
        observed[record.name] = {"size": int(size), "align": int(align), "masks": masks}
    return observed


def _raw_member(die: Any) -> tuple[str, int, int | None]:
    attrs = die.attributes
    name = attrs["DW_AT_name"].value.decode()
    if "DW_AT_bit_size" in attrs:
        return name, attrs["DW_AT_data_bit_offset"].value, attrs["DW_AT_bit_size"].value
    return name, 8 * attrs["DW_AT_data_member_location"].value, None


def observe_dwarf(binary: Path, profile: Profile) -> dict[str, Any]:
    expected = profile.layouts()
    observed = {}
    with binary.open("rb") as stream:
        elf = ELFFile(stream)
        if (elf.elfclass, elf["e_machine"]) != (64, "EM_X86_64"):
            raise ValueError(f"{binary}: unexpected target")
        for unit in elf.get_dwarf_info().iter_CUs():
            for die in unit.iter_DIEs():
                if (
                    die.tag != "DW_TAG_structure_type"
                    or "DW_AT_byte_size" not in die.attributes
                ):
                    continue
                name = die.attributes["DW_AT_name"].value.decode()
                if name in expected:
                    observed[name] = {
                        "size": die.attributes["DW_AT_byte_size"].value * 8,
                        "members": [
                            _raw_member(child)
                            for child in die.iter_children()
                            if child.tag == "DW_TAG_member"
                            and "DW_AT_name" in child.attributes
                        ],
                    }
    want = {
        name: {
            "size": layout.size,
            "members": [
                (field, offset, layout.widths.get(field))
                for field, offset in layout.offsets.items()
            ],
        }
        for name, layout in expected.items()
    }
    if observed != want:
        raise ValueError(
            f"{profile.name}: unexpected raw DWARF in {binary}: {observed}"
        )
    return observed


_SIGNATURE = re.compile(r"^define .*?(\{[^}]+\}|i\d+|void) @echo_(\w+)\((.*)\)", re.M)
_IR_TYPE = re.compile(r"ptr|i\d+")


def _expected_call(
    record: Record, layout: Layout, microsoft: bool
) -> tuple[str, list[str], bool]:
    misaligned = any(
        layout.offsets[m.name] % BASE_BITS[m.ctype]
        for m in record.members
        if m.width is None and m.name is not None
    )
    if misaligned:
        return "void", ["ptr", "ptr"], True
    if layout.size <= 64:
        direct = f"i{layout.size}"
        return direct, [direct], False
    if layout.size > 128:
        # SysV passes an aggregate larger than two eightbytes in memory.
        return "void", ["ptr", "ptr"], True
    # All fixture members are integer-class: two INTEGER eightbytes. Clang
    # narrows each to the bits that can hold user data. Only a Microsoft
    # bit-field unit ends at its declared type's width; a SysV access unit
    # reaches the next barrier, so the first eightbyte stays i64.
    spans = [
        (layout.offsets[m.name], m.width or BASE_BITS[m.ctype], m.width is not None)
        for m in record.members
        if m.name is not None
    ]
    low = (
        "i64"
        if not microsoft or any(o < 64 and o + w > 32 for o, w, _ in spans)
        else "i32"
    )
    high_members = [(o, w, bit) for o, w, bit in spans if o >= 64]
    if len(high_members) == 1 and not high_members[0][2]:
        # A lone scalar member: its own IR type.
        high = f"i{high_members[0][1]}"
    else:
        # Bit-field storage: an integer that fits the rest of the record.
        high = f"i{min(-(-(layout.size - 64) // 8), 8) * 8}"
    return f"{{ {low}, {high} }}", [low, high], False


def observe_calls(driver: str, work: Path, profile: Profile) -> dict[str, Any]:
    ir = run(
        [driver, *_build_flags(profile), "-S", "-emit-llvm", "provider.c", "-o", "-"],
        work,
    ).stdout
    signatures = {}
    for ret, name, params in _SIGNATURE.findall(ir):
        # Parameter attributes can carry a type in parentheses, which is
        # distinct from the parameter's own LLVM type.
        arguments = [p.strip().split()[0] for p in params.split(",")]
        if not all(_IR_TYPE.fullmatch(arg) for arg in arguments):
            raise ValueError(f"{profile.name}, {name}: unknown parameters {params}")
        indirect = (
            f"sret(%struct.{name})" in params and f"byval(%struct.{name})" in params
        )
        signatures[name] = (ret, arguments, indirect)
    layouts = profile.layouts()
    expected = {
        record.name: _expected_call(record, layouts[record.name], profile.microsoft)
        for record in RECORDS
    }
    if signatures != expected:
        raise ValueError(
            f"{profile.name}: call signatures {signatures}, expected {expected}"
        )
    return signatures


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
