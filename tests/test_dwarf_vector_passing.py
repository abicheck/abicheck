# SPDX-License-Identifier: Apache-2.0
"""Where a rebuilt unit takes its wide vectors, against the compilers' own code.

The oracle is each compiler: its predefined macros say which registers a switch
enables, and the code of a caller says where the vector goes.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest

from abicheck.dwarf_unified import parse_dwarf
from abicheck.extract.dwarf_reduced_units import omits_declarations
from abicheck.extract.dwarf_value_abi_trait import comparable_traits, stated_traits
from abicheck.extract.dwarf_vector_passing import _ARCH_BYTES, register_bytes
from tests._abicheck_subprocess import abicheck_command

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


@pytest.mark.integration
def test_a_reversed_switch_leaves_no_trace(cc: str) -> None:
    """Three in a row: the middle one undoes, the last may undo that."""
    wrong = {}
    names = ("avx", "avx2", "avx512f", "avx512bw", "fma", "f16c", "sse4.2")
    for arch in ("x86-64", "haswell", "skylake-avx512"):
        for first, undone, last in product(names, repeat=3):
            flags = f"-march={arch} -m{first} -mno-{undone} -m{last}"
            macros = _macros(cc, *flags.split())
            vendor = "clang version 18" if cc.startswith("clang") else "GNU C17"
            held = register_bytes(f"{vendor} {flags}")
            if macros is not None and held != (_enabled(macros),) * 2:
                wrong[flags] = held, _enabled(macros)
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
    traits = stated_traits(parse_dwarf(library)[1])
    places = _passed(cc, flags, tmp_path)
    for name in NAMES:
        parts = traits[f"use_{name}"].split("|")
        stated = {p.split(":")[1] for p in parts if "@vector" in p}
        # A union and a structure of more than the vector are left out.
        assert stated == (set() if name in ("mixed", "both") else {places[name]}), name


CROWDED = """
typedef float V __attribute__((vector_size(32)));
typedef struct { double a, b; } D;
typedef struct { double a, b, c; } B;
extern V v; extern D d; extern B b;
extern long double l; extern _Complex float c; extern double x;
"""
FULL = {
    "d,d,d,d": "D,D,D,D",
    "1,1,1,1,1,1,1,1": "int,int,int,int,int,int,int,int",
    "x,x,x,x,x,x,x": "double,double,double,double,double,double,double",
    "x,x,x,x,x,x,x,x": "double,double,double,double,double,double,double,double",
    "l,l,l,l,l,l,l,l": ",".join(["long double"] * 8),
    "b,b,b": "B,B,B",
    "c,c,c,c,c,c,c,c": ",".join(["_Complex float"] * 8),
    "v,v,v,v,v,v,v": "V,V,V,V,V,V,V",
    "v,v,v,v,v,v,v,v": "V,V,V,V,V,V,V,V",
}


@pytest.mark.integration
def test_a_vector_after_others_is_where_the_function_reads_it(
    cc: str, tmp_path: Path
) -> None:
    """The callee's own code: the last value comes from ``ymm`` or the stack."""
    bodies = []
    for number, types in enumerate(FULL.values()):
        names = ", ".join(f"{t} a{i}" for i, t in enumerate(types.split(",")))
        bodies.append(f"V f{number}({names}, V last) {{ return last; }}")
    (tmp_path / "lib.c").write_text(CROWDED + "\n".join(bodies), encoding="utf-8")
    flags = ["-w", "-O1", "-mavx", "-g", "-grecord-gcc-switches", "-fPIC", "lib.c"]
    library = tmp_path / "lib.so"
    subprocess.run([cc, *flags, "-shared", "-o", library], cwd=tmp_path, check=True)
    text = subprocess.run(
        [cc, *flags, "-S", "-o", "-"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    traits = stated_traits(parse_dwarf(library)[1])
    decided = 0
    for number, types in enumerate(FULL.values()):
        body = re.search(rf"^f{number}:(.*?)\n\tret", text, re.M | re.S)
        assert body is not None
        read = "memory" if re.search(r"\(%r[sb]p\)", body[1]) else "register"
        slots = dict(p.split(":") for p in traits[f"f{number}"].split("|"))
        stated = slots[f"p{types.count(',') + 1}@vector"]
        assert stated in (read, "unknown"), types
        decided += stated == read
    assert decided >= len(FULL) - 2


@pytest.mark.integration
def test_a_callers_switches_do_not_move_a_function(cc: str, tmp_path: Path) -> None:
    """Neither a plain function nor a member its class declares in both units."""
    cxx = cc.replace("gcc", "g++").replace("clang", "clang++")
    if shutil.which(cxx) is None:
        pytest.skip(f"{cxx} is not installed")
    header = (
        "typedef float V __attribute__((vector_size(32)));\n"
        'struct K { V go(V); static V st(V); };\nextern "C" float fun(V);\n'
    )
    (tmp_path / "def.cpp").write_text(
        header + "V K::go(V v) { return v; }\nV K::st(V v) { return v; }\n"
        'extern "C" float fun(V v) { return v[0]; }\n'
    )
    (tmp_path / "use.cpp").write_text(
        header + 'extern "C" void *get() { return (void *)fun; }\n'
        "void *use(K *k, V *v) { *v = k->go(K::st(*v)); return (void *)fun; }\n"
    )
    record = ["-w", "-g", "-fPIC", "-grecord-gcc-switches"]
    for name, switch in (("def", "-mavx"), ("use", "-mno-avx")):
        subprocess.run(
            [cxx, *record, switch, "-c", f"{name}.cpp"], cwd=tmp_path, check=True
        )
    for order in (["def.o", "use.o"], ["use.o", "def.o"]):
        library = tmp_path / "lib.so"
        subprocess.run(
            [cxx, "-shared", *order, "-o", library], cwd=tmp_path, check=True
        )
        traits = stated_traits(parse_dwarf(library)[1])
        for name in ("fun", "_ZN1K2goEDv8_f", "_ZN1K2stEDv8_f"):
            stated = {
                p.split(":")[1] for p in traits[name].split("|") if "@vector" in p
            }
            assert stated == {"register"}, (order, name, traits[name])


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


def _compare(cc: str, work: Path, old: list[str], new: list[str]) -> tuple[int, str]:
    (work / "lib.c").write_text(SOURCE, encoding="utf-8")
    for side, flags in (("old", old), ("new", new)):
        (work / side).mkdir()
        subprocess.run(
            [cc, "-w", "-shared", "-fPIC", *flags, "-o", f"{side}/lib.so", "lib.c"],
            cwd=work,
            check=True,
            capture_output=True,
        )
    done = subprocess.run(
        abicheck_command(
            "compare", "old/lib.so", "new/lib.so", "-o", "json=report.json"
        ),
        cwd=work,
        capture_output=True,
        text=True,
    )
    return done.returncode, (work / "report.json").read_text(encoding="utf-8")


@pytest.mark.integration
@pytest.mark.parametrize(
    ("old", "new", "moved"),
    [
        ("-mno-avx", "-mavx", {"v32", "one", "deep"}),
        ("-mavx2", "-mavx512f", {"v64", "wide"}),
        ("-mavx", "-mavx2", set()),
    ],
)
def test_compare_reports_the_functions_whose_vector_moved(
    cc: str, old: str, new: str, moved: set[str], tmp_path: Path
) -> None:
    switches = ["-g", "-grecord-gcc-switches"]
    code, report = _compare(cc, tmp_path, [*switches, old], [*switches, new])
    found = {
        change["symbol"].removeprefix("use_")
        for change in json.loads(report)["changes"]
        if change["kind"] == "value_abi_trait_changed"
    }
    assert found == moved
    assert code == (4 if moved else 0)


@pytest.mark.integration
def test_compare_says_that_recorded_line_tables_hold_no_types(
    cc: str, tmp_path: Path
) -> None:
    reduced = ["-gdwarf-5", "-g1", "-grecord-gcc-switches"]
    _, report = _compare(cc, tmp_path, reduced, reduced)
    assert "reduced debug info" in report
