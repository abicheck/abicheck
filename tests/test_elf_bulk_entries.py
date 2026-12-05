# SPDX-License-Identifier: Apache-2.0
"""The bulk symbol/relocation decoder yields exactly pyelftools' entries.

The oracle is pyelftools' own per-entry ``construct`` parse, read through a
separate ``ELFFile``. The integration cases link real shared objects for
every fixed layout the decoder accepts (ELF32/ELF64, little/big endian,
REL/RELA) and for the MIPS64 layout it must decline; the unit cases cover
the tables it must hand back to pyelftools unread.
"""

from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path

import pytest
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection

from abicheck.extract import elf_bulk_entries
from abicheck.extract.elf_bulk_entries import relocations_of, symbol_at, symbols_of

# Every binding, visibility and type pyelftools can name in a portable
# source, plus data relocations against defined and undefined symbols.
_SOURCE = r"""
extern int ext_var;
extern void ext_fn(void);
int g_var = 1;
const int g_const = 2;
__attribute__((weak)) int w_var = 3;
__attribute__((visibility("hidden"))) int h_var = 4;
__attribute__((visibility("protected"))) int p_var = 5;
__thread int tls_var;
static int s_var = 6;
int *ptrs[] = {&g_var, &ext_var, &w_var, &s_var};
void (*fptr)(void) = ext_fn;
void g_fn(void) { ext_fn(); }
__attribute__((weak)) void w_fn(void) {}
int common_like[16];
"""

# (clang target, expected class, little endian, expect bulk)
_TARGETS = [
    ("x86_64-linux-gnu", 64, True, True),
    ("i686-linux-gnu", 32, True, True),
    ("aarch64_be-linux-gnu", 64, False, True),
    ("armv7-linux-gnueabihf", 32, True, True),
    ("powerpc-linux-gnu", 32, False, True),
    ("mips64el-linux-gnuabi64", 64, True, False),
]


def _link(tmp_path: Path, target: str) -> Path:
    clang, lld = shutil.which("clang"), shutil.which("ld.lld")
    if clang is None or lld is None:
        pytest.skip("needs clang and ld.lld")
    src = tmp_path / "lib.c"
    src.write_text(_SOURCE)
    out = tmp_path / f"lib-{target}.so"
    cmd = [
        clang,
        f"--target={target}",
        "-shared",
        "-fPIC",
        "-nostdlib",
        "-fuse-ld=lld",
        "-Wl,-z,undefs",
        str(src),
        "-o",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if (
        proc.returncode
        and "No available targets are compatible with triple" in proc.stderr
    ):
        # This LLVM build has no backend for the target (Windows' LLVM ships x86/ARM only).
        pytest.skip(f"clang has no {target} backend")
    assert proc.returncode == 0, f"{cmd}\n{proc.stderr}"
    return out


def _assert_same_as_pyelftools(path: Path) -> tuple[int, int]:
    """Compare every symbol and relocation table; return how many of each
    table the bulk decoder actually served."""
    bulk_symbols = bulk_relocations = 0
    with open(path, "rb") as fa, open(path, "rb") as fb:
        oracle, subject = ELFFile(fa), ELFFile(fb)
        for want, got in zip(oracle.iter_sections(), subject.iter_sections()):
            if isinstance(want, SymbolTableSection):
                expected = list(want.iter_symbols())
                bulk_symbols += elf_bulk_entries._bulk_symbols(got) is not None
                actual = list(symbols_of(got))
                assert [(s.name, s.entry) for s in actual] == [
                    (s.name, s.entry) for s in expected
                ], want.name
                assert list(symbols_of(got)) == actual  # served from the cache
                for index, sym in enumerate(expected):
                    assert symbol_at(got, index).entry == sym.entry
            elif isinstance(want, RelocationSection):
                expected = list(want.iter_relocations())
                bulk_relocations += elf_bulk_entries._bulk_relocations(got) is not None
                assert [r.entry for r in relocations_of(got)] == [
                    r.entry for r in expected
                ], want.name
    return bulk_symbols, bulk_relocations


@pytest.mark.integration
@pytest.mark.parametrize(("target", "elfclass", "little", "bulk"), _TARGETS)
def test_bulk_entries_match_pyelftools_for_every_layout(
    tmp_path: Path, target: str, elfclass: int, little: bool, bulk: bool
) -> None:
    path = _link(tmp_path, target)
    with open(path, "rb") as fh:
        elf = ELFFile(fh)
        assert (elf.elfclass, elf.little_endian) == (elfclass, little)
    symbols, relocations = _assert_same_as_pyelftools(path)
    assert symbols >= 1  # .dynsym is always a fixed-layout table
    # MIPS64's split r_info must stay on pyelftools; the rest decode in bulk.
    assert (relocations >= 1) is bulk


class _Section(dict):
    """A symbol/relocation section header pyelftools would also refuse to
    stride: the decoder must hand it back, never mis-decode it."""

    def __init__(self, data: bytes, entsize: int, sh_type: str) -> None:
        super().__init__(
            sh_entsize=entsize, sh_offset=0, sh_size=len(data), sh_type=sh_type
        )
        self.stream = io.BytesIO(data)
        self.elffile = type("E", (), {"elfclass": 64, "little_endian": True})()
        self.stringtable = type("S", (), {"get_string": lambda self, n: ""})()


@pytest.mark.parametrize(
    ("data", "entsize"),
    [
        (b"\0" * 48, 16),  # entry size disagrees with the ELF64 record
        (b"\0" * 25, 24),  # a partial trailing record
    ],
    ids=["foreign-entsize", "partial-record"],
)
def test_unsupported_symbol_tables_are_not_decoded(data: bytes, entsize: int) -> None:
    assert elf_bulk_entries._bulk_symbols(_Section(data, entsize, "SHT_DYNSYM")) is None
    assert (
        elf_bulk_entries._bulk_relocations(_Section(data, entsize, "SHT_RELA")) is None
    )


def test_a_table_that_cannot_be_read_in_full_is_not_decoded() -> None:
    section = _Section(b"\0" * 24, 24, "SHT_DYNSYM")
    section["sh_size"] = 48  # the stream holds only one record
    assert elf_bulk_entries._bulk_symbols(section) is None


def test_relr_stays_on_pyelftools() -> None:
    assert (
        elf_bulk_entries._bulk_relocations(_Section(b"\0" * 16, 8, "SHT_RELR")) is None
    )


@pytest.mark.integration
@pytest.mark.parametrize("st_other", [4, 5, 6, 0x25])
def test_visibility_uses_all_three_bits(tmp_path: Path, st_other: int) -> None:
    """Compilers emit only visibilities 0-3, where a two-bit mask agrees with
    the real three-bit field; patch Solaris values (and a ``local`` bit) into
    a real ``.dynsym`` entry so a narrowed mask cannot pass."""
    path = _link(tmp_path, "x86_64-linux-gnu")
    data = bytearray(path.read_bytes())
    with open(path, "rb") as fh:
        dynsym = ELFFile(fh).get_section_by_name(".dynsym")
        offset, count = dynsym["sh_offset"], dynsym["sh_size"] // 24
    for index in range(1, count):  # entry 0 is the null symbol
        data[offset + index * 24 + 5] = st_other  # Elf64_Sym.st_other
    path.write_bytes(bytes(data))
    symbols, _ = _assert_same_as_pyelftools(path)
    assert symbols >= 1


# ── unit lane: random records against pyelftools' own struct parser ─────────


class _Strtab:
    def get_string(self, offset: int) -> str:
        return f"s{offset}"


class _Elf(dict):
    def __init__(self, elfclass: int, little: bool, machine: str) -> None:
        super().__init__(e_machine=machine)
        self.elfclass, self.little_endian = elfclass, little


class _RawSection(dict):
    """A section over *blob*, shaped like the pyelftools one the decoder reads."""

    def __init__(self, blob: bytes, entsize: int, sh_type: str, elf: _Elf) -> None:
        super().__init__(
            sh_entsize=entsize, sh_offset=0, sh_size=len(blob), sh_type=sh_type
        )
        self.stream, self.elffile, self.stringtable = io.BytesIO(blob), elf, _Strtab()

    def iter_symbols(self):  # only reached if the bulk path declined
        raise AssertionError("bulk decoding declined a supported table")


def _structs(elfclass: int, little: bool, machine: str):
    from elftools.elf.structs import ELFStructs

    structs = ELFStructs(little_endian=little, elfclass=elfclass)
    structs.create_basic_structs()
    structs.create_advanced_structs("ET_DYN", machine, "ELFOSABI_SYSV")
    return structs


_LAYOUTS = [(c, le) for c in (32, 64) for le in (True, False)]


@pytest.mark.parametrize(("elfclass", "little"), _LAYOUTS)
def test_random_symbol_records_decode_like_pyelftools(
    elfclass: int, little: bool
) -> None:
    import random

    rng = random.Random(elfclass * 2 + little)
    structs = _structs(elfclass, little, "EM_X86_64")
    size = structs.Elf_Sym.sizeof()
    # Every st_info/st_other byte and the reserved section indexes, plus
    # random names, values and sizes.
    blob = b"".join(
        bytes(rng.getrandbits(8) for _ in range(size)) for _ in range(512)
    ) + b"".join(
        _sym_record(elfclass, little, info=i, other=o, shndx=x)
        for i in range(256)
        for o, x in ((i, 0), (255 - i, 0xFFF1), (i ^ 0x55, 0xFFF2), (i, 0xFF00 + i))
    )
    got = elf_bulk_entries._bulk_symbols(
        _RawSection(blob, size, "SHT_DYNSYM", _Elf(elfclass, little, "EM_X86_64"))
    )
    assert got is not None
    want = [
        structs.Elf_Sym.parse(blob[i : i + size]) for i in range(0, len(blob), size)
    ]
    assert [s.entry for s in got] == want
    assert [s.name for s in got] == [f"s{w['st_name']}" for w in want]


def _sym_record(
    elfclass: int, little: bool, *, info: int, other: int, shndx: int
) -> bytes:
    import struct

    order = "<" if little else ">"
    if elfclass == 64:
        return struct.pack(order + "IBBHQQ", 7, info, other, shndx, 0x1000, 8)
    return struct.pack(order + "IIIBBH", 7, 0x1000, 8, info, other, shndx)


@pytest.mark.parametrize("rela", [True, False])
@pytest.mark.parametrize(("elfclass", "little"), _LAYOUTS)
def test_random_relocation_records_decode_like_pyelftools(
    elfclass: int, little: bool, rela: bool
) -> None:
    import random

    rng = random.Random(elfclass * 4 + little * 2 + rela)
    structs = _structs(elfclass, little, "EM_X86_64")
    record = structs.Elf_Rela if rela else structs.Elf_Rel
    size = record.sizeof()
    blob = b"".join(bytes(rng.getrandbits(8) for _ in range(size)) for _ in range(512))
    section = _RawSection(
        blob,
        size,
        "SHT_RELA" if rela else "SHT_REL",
        _Elf(elfclass, little, "EM_X86_64"),
    )
    got = elf_bulk_entries._bulk_relocations(section)
    assert got is not None
    want = [record.parse(blob[i : i + size]) for i in range(0, len(blob), size)]
    assert [r.entry for r in got] == want
    # Cached on the section: a second read decodes nothing again.
    assert relocations_of(section) is relocations_of(section)


def test_mips64_relocations_are_left_to_pyelftools() -> None:
    elf = _Elf(64, True, "EM_MIPS")
    assert (
        elf_bulk_entries._bulk_relocations(_RawSection(bytes(24), 24, "SHT_RELA", elf))
        is None
    )


def test_a_declined_relocation_table_stays_a_lazy_uncached_walk() -> None:
    section = _RawSection(bytes(24), 24, "SHT_RELA", _Elf(64, True, "EM_MIPS"))
    pulled: list[int] = []

    def walk():  # type: ignore[no-untyped-def]
        for i in range(10**6):
            pulled.append(i)
            yield i

    section.iter_relocations = walk
    assert next(iter(relocations_of(section))) == 0
    assert pulled == [0]  # a first match returns without decoding the rest
    assert list(relocations_of(section))[:2] == [0, 1]  # walked afresh


def test_symbol_at_serves_the_decoded_table_and_falls_back_past_its_end() -> None:
    blob = _sym_record(64, True, info=0x12, other=0, shndx=1) * 3
    section = _RawSection(blob, 24, "SHT_DYNSYM", _Elf(64, True, "EM_X86_64"))
    section.get_symbol = lambda index: ("pyelftools", index)
    assert symbol_at(section, 2).name == "s7"
    assert symbol_at(section, 3) == ("pyelftools", 3)
    assert [s.name for s in symbols_of(section)] == ["s7"] * 3
    fresh = _RawSection(blob, 24, "SHT_DYNSYM", _Elf(64, True, "EM_X86_64"))
    first = list(symbols_of(fresh))  # decoded in bulk by the walk itself
    assert [s.name for s in first] == ["s7"] * 3
    assert symbol_at(fresh, 1) is first[1]


def test_a_declined_table_is_walked_by_pyelftools_once_and_cached() -> None:
    elf = _Elf(64, True, "EM_X86_64")
    section = _RawSection(bytes(32), 16, "SHT_DYNSYM", elf)  # foreign entsize
    walks: list[int] = []

    def iter_symbols():
        walks.append(1)
        yield from ("a", "b")

    section.iter_symbols = iter_symbols
    assert list(symbols_of(section)) == ["a", "b"]
    assert list(symbols_of(section)) == ["a", "b"]
    assert walks == [1]


class _BrokenStream(io.BytesIO):
    def read(self, *_args):  # type: ignore[override]
        raise OSError("unreadable")


@pytest.mark.parametrize(
    "breakage", ["no-elffile", "no-header-field", "unreadable", "short", "oversized"]
)
def test_malformed_tables_are_left_to_pyelftools(breakage: str) -> None:
    elf = _Elf(64, True, "EM_X86_64")
    section = _RawSection(bytes(48), 24, "SHT_RELA", elf)
    if breakage == "no-elffile":
        del section.elffile
    elif breakage == "no-header-field":
        del section["sh_offset"]
    elif breakage == "unreadable":
        section.stream = _BrokenStream(bytes(48))
    elif breakage == "short":
        section.stream = io.BytesIO(bytes(24))
    else:
        section["sh_size"] = elf_bulk_entries.MAX_BULK_TABLE_BYTES + 24
    assert elf_bulk_entries._bulk_relocations(section) is None
    section["sh_type"] = "SHT_DYNSYM"
    assert elf_bulk_entries._bulk_symbols(section) is None
