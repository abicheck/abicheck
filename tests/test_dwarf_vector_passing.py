# SPDX-License-Identifier: Apache-2.0
"""Where a rebuilt unit takes its wide vectors, against the compilers' own code.

The oracle is each compiler: its predefined macros say which registers a switch
enables, and the code of a caller says where the vector goes.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from abicheck.dwarf_unified import parse_dwarf
from abicheck.extract.dwarf_reduced_units import omits_declarations
from abicheck.extract.dwarf_value_abi_trait import comparable_traits
from abicheck.extract.dwarf_vector_passing import _ARCH_BYTES, register_bytes

COMPILERS = [
    cc
    for cc in ("gcc", "gcc-9", "gcc-13", "gcc-14", "clang-14", "clang-18", "clang-20")
    if shutil.which(cc)
]
SWITCHES = (
    "-msse4.2 -mavx -mavx2 -mfma -mf16c -mfma4 -mxop -mvaes -mavxvnni -mavx512f "
    "-mavx512vl -mavx512vbmi -mbmi2 -maes -mno-avx -mno-sse3"
).split()

GCC = "GNU C17 13.3.0 -mtune=generic -march=x86-64"
CLANG = "clang version 18.1.3 /usr/bin/clang"


@pytest.mark.parametrize(
    ("producer", "held"),
    [
        (None, None),
        ("GNU C17 13.3.0", None),
        (CLANG, None),
        (GCC, (16, 16)),
        (f"{GCC} -mavx", (32, 32)),
        (f"{GCC} -mavx2 -mno-avx", (16, 16)),
        (f"{GCC} -mavx512vl -mno-avx512f", (32, 32)),
        (f"{GCC} -mavx512f -mno-sse4.2", (16, 16)),
        (f"{GCC} -mavx512f -mno-evex512", (32, 64)),
        (f"{GCC} -mavx10.1-256", (32, 64)),
        (f"{GCC} -mprefer-vector-width=512", (16, 16)),
        ("GNU C17 14 -march=a-later-cpu", None),
        ("GNU C17 14 -march=a-later-cpu -mavx", (32, 64)),
        ("GNU C17 14 -march=a-later-cpu -mavx512f", (64, 64)),
        ("GNU C17 13 -mlittle-endian -mabi=lp64", None),
        (f"{CLANG} -g -grecord-command-line", (16, 16)),
        (f"{CLANG} -mavx -grecord-command-line", (32, 32)),
    ],
)
def test_the_recorded_switches_bound_the_registers(producer, held) -> None:
    assert register_bytes(producer) == held


def _macros(cc: str, *flags: str) -> str | None:
    run = subprocess.run(
        [cc, *flags, "-dM", "-E", "-x", "c", "/dev/null"],
        capture_output=True,
        text=True,
    )
    return None if run.returncode else run.stdout


def _enabled(macros: str) -> int:
    if "__AVX512F__ " in macros:
        return 64
    return 32 if "__AVX__ " in macros else 16


@pytest.fixture(params=COMPILERS)
def cc(request: pytest.FixtureRequest) -> str:
    if "__x86_64__" not in (_macros(request.param) or ""):
        pytest.skip("not an x86-64 compiler")
    return str(request.param)


@pytest.mark.integration
def test_every_known_cpu_enables_what_the_compiler_says(cc: str) -> None:
    wrong = {}
    for name, held in _ARCH_BYTES.items():
        macros = _macros(cc, f"-march={name}") or _macros(cc, "-m32", f"-march={name}")
        if macros is not None and _enabled(macros) != held:
            wrong[name] = _enabled(macros)
    assert not wrong


@pytest.mark.integration
def test_pairs_of_switches_enable_what_the_compiler_says(cc: str) -> None:
    wrong = {}
    for first in SWITCHES:
        for second in SWITCHES:
            macros = _macros(cc, "-march=x86-64", first, second)
            held = register_bytes(f"GNU C17 -march=x86-64 {first} {second}")
            if macros is None or held is None:
                continue
            open_ended = "-mvaes" in (first, second)
            if not held[0] <= _enabled(macros) <= held[1] or (
                held[0] != held[1] and not open_ended
            ):
                wrong[first, second] = held, _enabled(macros)
    assert not wrong


SOURCE = """
typedef float v32 __attribute__((vector_size(32)));
typedef double v64 __attribute__((vector_size(64)));
struct one { v32 v; };
struct deep { struct one w; };
struct mixed { v32 v; int i; };
union both { v32 v; float f[8]; };
struct wide { v64 v; };
#ifdef CALLER
#define F(name, type) type use_##name(type x); extern type *at_##name; void call_##name(void) { use_##name(*at_##name); }
#else
#define F(name, type) type use_##name(type x) { return x; }
#endif
F(v32, v32) F(v64, v64) F(one, struct one) F(deep, struct deep)
F(mixed, struct mixed) F(both, union both) F(wide, struct wide)
"""
NAMES = ("v32", "v64", "one", "deep", "mixed", "both", "wide")


def _passed(cc: str, flags: list[str], work: Path) -> dict[str, str]:
    """Where a caller puts each value, read from the compiler's own code."""
    text = subprocess.run(
        [cc, "-w", "-O1", "-DCALLER", *flags] + ["-S", "-fPIC", "-o", "-", "lib.c"],
        cwd=work,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    places = {}
    for name in NAMES:
        body = re.search(rf"^call_{name}:(.*?)\n\t(?:ret|jmp)", text, re.M | re.S)
        assert body is not None, name
        loaded = re.search(r"\), %[yz]mm0\b", body[1])
        stored = re.search(r"%\w+, \d*\(%rsp\)|pushq?\t\d*\(|rep", body[1])
        places[name] = "register" if loaded and not stored else "memory"
    return places


@pytest.mark.integration
@pytest.mark.parametrize("switch", ["-mno-avx", "-mavx", "-mavx512f", "-mfma"])
def test_a_stated_place_is_where_a_caller_puts_the_vector(
    cc: str, switch: str, tmp_path: Path
) -> None:
    (tmp_path / "lib.c").write_text(SOURCE, encoding="utf-8")
    flags = [switch, "-grecord-gcc-switches", "-g"]
    library = tmp_path / "lib.so"
    subprocess.run(
        [cc, "-w", *flags, "-shared", "-fPIC", "-o", library, "lib.c"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    traits = parse_dwarf(library)[1].value_abi_traits
    places = _passed(cc, flags, tmp_path)
    for name in NAMES:
        parts = traits[f"use_{name}"].split("|")
        stated = {p.split(":")[1] for p in parts if "@vector" in p}
        # A union and a structure of more than the vector are left out.
        assert stated == (set() if name in ("mixed", "both") else {places[name]}), name


def test_a_place_only_one_side_states_is_not_compared() -> None:
    before, after = "ret:trivial|ret@vector:memory", "ret:trivial"
    assert comparable_traits(before, after) == (after, after)
    known, unknown = "p0@vector:memory", "p0@vector:unknown"
    assert comparable_traits(known, unknown) == ("", "")
    moved = "ret:trivial|ret@vector:register"
    assert comparable_traits(before, moved) == (before, moved)


@pytest.mark.parametrize(
    ("attribute", "switches", "omitted"),
    [
        ("DW_AT_producer", "-gdwarf-5 -gline-tables-only -grecord-command-line", True),
        ("DW_AT_APPLE_flags", "-gdwarf-4 -gmlt", True),
        ("DW_AT_producer", "-gline-tables-only -gdwarf-5", False),
        ("DW_AT_APPLE_flags", "-g1 -g", False),
    ],
)
def test_the_last_recorded_debug_level_decides(attribute, switches, omitted) -> None:
    attributes = {
        "DW_AT_producer": SimpleNamespace(value=b"clang version 18"),
        "DW_AT_high_pc": SimpleNamespace(value=16),
    }
    attributes[attribute] = SimpleNamespace(value=f"clang {switches}".encode())
    top = SimpleNamespace(attributes=attributes, iter_children=lambda: iter(()))
    assert omits_declarations(top) is omitted


@pytest.mark.integration
@pytest.mark.parametrize("strict", [False, True])
def test_a_recorded_unit_states_that_it_omits_no_alignment(
    cc: str, strict: bool, tmp_path: Path
) -> None:
    """Clang before 18 writes the same DWARF 4 language code in both modes."""
    from elftools.elf.elffile import ELFFile

    from abicheck.extract.dwarf_variable_alignment import _extends_alignment

    (tmp_path / "a.c").write_text("_Alignas(64) int v = 3;\n", encoding="utf-8")
    mode = ["-gstrict-dwarf"] if strict else []
    subprocess.run(
        [cc, "-gdwarf-4", *mode, "-grecord-gcc-switches", "-c", "a.c"],
        cwd=tmp_path,
        check=True,
    )
    with (tmp_path / "a.o").open("rb") as stream:
        (unit,) = ELFFile(stream).get_dwarf_info().iter_CUs()
        written = any("DW_AT_alignment" in d.attributes for d in unit.iter_DIEs())
        assert _extends_alignment(unit) is written is not strict
