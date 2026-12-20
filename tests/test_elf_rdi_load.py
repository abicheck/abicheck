# SPDX-License-Identifier: Apache-2.0
"""Exercise the ELF load displacement observation independently of headers."""

from __future__ import annotations

import io
import platform
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from abicheck.elf_metadata import parse_elf_metadata
from abicheck.extract.elf_rdi_load import _displacement, read_rdi_load32_offsets
from abicheck.model.elf_facts import (
    ElfMetadata,
    ElfSymbol,
    ElfVersionBinding,
    SymbolBinding,
    SymbolType,
)


@pytest.mark.parametrize("prefix", [b"", bytes.fromhex("f3 0f 1e fa")])
def test_signed_displacements(prefix: bytes) -> None:
    for raw in range(256):
        code = prefix + b"\x8b\x47" + bytes([raw]) + b"\xc3"
        assert _displacement(code) == (raw if 1 <= raw <= 127 else None)
    for n in (-2147483648, -129, -1, 0, 128, 511, 65536, 2147483647):
        code = prefix + b"\x8b\x87" + n.to_bytes(4, "little", signed=True) + b"\xc3"
        assert _displacement(code) == (n if n > 0 else None)


@pytest.mark.parametrize(
    "encoding",
    [
        "8b 46 04 c3",  # second pointer
        "8b 4f 04 c3",  # destination ECX
        "89 47 04 c3",  # store
        "48 8b 47 04 c3",  # 64-bit
        "8b 47 04 90 c3",  # extra instruction
        "90 8b 47 04 c3",  # suffix only
        "8b 47 04 c3 90",  # prefix only
        "8b 47 04",  # missing return
        "8b 87 04 c3",  # truncated displacement
        "f3 0f 1e fb 8b 47 04 c3",  # ENDBR32
    ],
)
def test_only_complete_load_and_return(encoding: str) -> None:
    assert _displacement(bytes.fromhex(encoding)) is None


def _image() -> tuple[SimpleNamespace, SimpleNamespace, ElfMetadata]:
    seg = dict(p_flags=5, p_filesz=8, p_memsz=12, p_vaddr=4096, p_offset=32)
    elf = SimpleNamespace(
        stream=io.BytesIO(bytes(36) + bytes.fromhex("8b 47 04 c3")),
        stream_len=40,
        loads=[seg],
        header=SimpleNamespace(e_type="ET_DYN"),
    )
    elf.num_segments = lambda: len(elf.loads)
    elf.iter_segments = lambda **kw: iter(elf.loads)
    entry = SimpleNamespace(st_value=4100, st_shndx=1, st_size=4)
    table = SimpleNamespace(rows=[SimpleNamespace(name="probe", entry=entry)])
    table.iter_symbols = lambda: iter(table.rows)
    symbol = ElfSymbol("probe", size=4, version_binding=ElfVersionBinding.UNVERSIONED)
    meta = ElfMetadata(
        machine="EM_X86_64", ei_data="LSB", osabi="ELFOSABI_SYSV", symbols=[symbol]
    )
    return elf, table, meta


def test_nonidentity_mapping_and_exact_end_of_segment() -> None:
    assert read_rdi_load32_offsets(*_image()) == {"probe": 4}


@pytest.mark.parametrize(
    ("target", "key", "value"),
    [
        ("meta", "machine", "EM_AARCH64"),
        ("meta", "ei_data", "MSB"),
        ("meta", "elf_class", 32),
        ("meta", "osabi", "ELFOSABI_FREEBSD"),
        ("meta", "has_textrel", True),
        ("meta", "is_pie", True),
        ("header", "e_type", "ET_REL"),
        ("export", "binding", SymbolBinding.WEAK),
        ("export", "sym_type", SymbolType.IFUNC),
        ("export", "version_binding", ElfVersionBinding.UNKNOWN),
        ("export", "version_binding", ElfVersionBinding.BASE),
        ("export", "version", "V1"),
        ("entry", "st_shndx", "SHN_UNDEF"),
        ("entry", "st_shndx", 0xFF00),
        ("entry", "st_size", 1 << 63),
        ("load", "p_flags", 4),
        ("load", "p_flags", 7),
        ("load", "p_filesz", 7),  # ends in zero-fill
        ("load", "p_memsz", 7),
        ("load", "p_filesz", 9),  # runs past EOF
    ],
)
def test_uncertain_input_has_no_witness(target: str, key: str, value: object) -> None:
    elf, table, meta = _image()
    fields = {
        "meta": vars(meta),
        "header": vars(elf.header),
        "export": vars(meta.symbols[0]),
        "entry": vars(table.rows[0].entry),
        "load": elf.loads[0],
    }
    fields[target][key] = value
    assert read_rdi_load32_offsets(elf, table, meta) is None


@pytest.mark.parametrize("case", ["load", "symbol", "truncated", "unreadable"])
def test_ambiguous_or_incomplete_evidence(case: str) -> None:
    elf, table, meta = _image()
    if case == "load":
        elf.loads.append(elf.loads[0])
    elif case == "symbol":
        table.rows.append(table.rows[0])
    elif case == "truncated":
        elf.stream.truncate(39)
    else:
        elf.stream.close()
    assert read_rdi_load32_offsets(elf, table, meta) is None


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "x86_64",
    reason="Linux x86-64 instruction profile",
)
@pytest.mark.parametrize("compiler", ["gcc", "clang"])
@pytest.mark.parametrize(("pack", "offset"), [(1, 1), (2, 2), (4, 4), (None, 4)])
def test_stripped_public_getters(
    tmp_path: Path, compiler: str, pack: int | None, offset: int
) -> None:
    if not shutil.which(compiler):
        pytest.skip(f"{compiler} unavailable")
    source = tmp_path / "api.c"
    source.write_text(
        "struct A { char tag; unsigned number; };\n"
        "struct B { char pad[256]; unsigned id; };\n"
        "unsigned read_a(const struct A *p) { return p->number; }\n"
        "unsigned read_b(const struct B *p) { return p->id; }\n"
        "unsigned second(int n, const struct A *p) { return p->number; }\n"
        "__attribute__((weak)) unsigned fallback(const struct A *p) { return p->number; }\n",
        encoding="utf-8",
    )
    out = tmp_path / "libtest.so"
    args = [
        compiler,
        "-O2",
        "-fPIC",
        "-shared",
        "-g0",
        "-s",
        str(source),
        "-o",
        str(out),
    ]
    if pack:
        args.append(f"-fpack-struct={pack}")
    subprocess.run(args, check=True, timeout=30)
    expected = {"read_a": offset, "read_b": 256}
    assert parse_elf_metadata(out).rdi_load32_offsets == expected
    # Discard all section headers. The PT_DYNAMIC view has the same exports.
    binary = bytearray(out.read_bytes())
    binary[40:48] = bytes(8)
    binary[58:64] = bytes(6)
    out.write_bytes(binary)
    assert parse_elf_metadata(out).rdi_load32_offsets == expected
    version = tmp_path / "map"
    version.write_text("V1 { global: read_a; read_b; local: *; };\n", encoding="utf-8")
    subprocess.run([*args, f"-Wl,--version-script={version}"], check=True, timeout=30)
    assert parse_elf_metadata(out).rdi_load32_offsets is None
