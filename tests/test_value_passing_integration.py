"""A by-value aggregate that changes register file without changing size.

Oracle: the instruction the compiler emits to read the argument. The library
function returns one ``int``-sized piece of its argument; when the two versions
read it from different register files, a caller of the old one breaks.
"""

from __future__ import annotations

import itertools
import json
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.compare.value_passing import _as_argument, passing_side
from abicheck.dwarf_unified import parse_dwarf
from abicheck.elf_metadata import parse_elf_metadata
from abicheck.model import AbiSnapshot
from abicheck.model.abi_fundamental import FundamentalEncoding
from abicheck.model.lp64_scalars import lp64_scalar
from abicheck.workflows.dwarf_snapshot_assembly import build_snapshot_from_dwarf
from tests._abicheck_subprocess import abicheck_command

pytestmark = pytest.mark.integration

COMPILERS = {
    "gcc": ["gcc"],
    "clang": ["clang", "-fuse-ld=lld"],
    "gcc-aarch64": ["aarch64-linux-gnu-gcc"],
}

#: Pairs of one size, and whether the value moves on (x86-64, AArch64).
PAIRS = {
    "union gains an int": (
        "union R { float f; };",
        "union R { float f; int i; };",
        (True, True),
    ),
    "union gains a float": (
        "union R { float f; };",
        "union R { float f; float g; };",
        (False, False),
    ),
    "array beside an int": (
        "union R { float f[2]; };",
        "union R { float f[2]; int i; };",
        (True, True),
    ),
    "tail padding filled": (
        "struct R { double d; float f; };",
        "struct R { double d; float f; int i; };",
        (True, False),
    ),
    "nested union gains an int": (
        "union U { float f; }; struct R { union U u; };",
        "union U { float f; int i; }; struct R { union U u; };",
        (True, True),
    ),
    "unnamed union gains an int": (
        "struct R { union { float f; } u; };",
        "struct R { union { float f; int i; } u; };",
        (True, True),
    ),
    "int union gains a float": (
        "union R { int i; };",
        "union R { int i; float f; };",
        (False, False),
    ),
}


#: Which of a pair's two answers the host compilers have: System V x86-64's or
#: AArch64's. Win64 has neither. It passes an aggregate of 1, 2, 4 or 8 bytes in
#: a general register and any other by address, whatever the members are.
WIN64 = sys.platform == "win32"
HOST_IS_AARCH64 = platform.machine().lower() in ("arm64", "aarch64")
#: A dylib must link libSystem.
FREESTANDING = [] if sys.platform == "darwin" else ["-nostdlib"]


def _moves(compiler: str, on_x86_64: bool, on_aarch64: bool) -> bool:
    if "aarch64" in compiler or HOST_IS_AARCH64:
        return on_aarch64
    return on_x86_64 and not WIN64


def _build(home: Path, compiler: str, record: str, body: str) -> tuple[Path, str]:
    command = COMPILERS[compiler]
    if WIN64 and compiler == "clang":
        pytest.skip("this clang targets MSVC, whose DLL exports nothing unasked")
    if shutil.which(command[0]) is None:
        pytest.skip(f"{command[0]} is not installed")
    home.mkdir()
    (home / "rec.c").write_text(f"{record}\n{body}\n")
    for extra in (["-shared", "-g", "-o", "librec.so"], ["-S", "-o", "rec.s"]):
        done = subprocess.run(
            [*command, "-O1", "-fPIC", *FREESTANDING, "rec.c", *extra],
            cwd=home,
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode and "lld" in done.stderr:
            pytest.skip("lld is not installed")
        assert done.returncode == 0, done.stderr
    return home / "librec.so", (home / "rec.s").read_text()


def _compare(old: Path, new: Path) -> tuple[int, set[str]]:
    report = new.parent / "report.json"
    done = subprocess.run(
        abicheck_command("compare", old, new, "-o", f"json={report}"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert report.exists(), done.stderr
    found = json.loads(report.read_text())
    return done.returncode, {c["kind"] for c in found["changes"]}


def _snapshot(library: Path) -> AbiSnapshot:
    elf = parse_elf_metadata(library)
    metadata, advanced = parse_dwarf(library)
    return build_snapshot_from_dwarf(library, elf, metadata, advanced)


def _reads_vector(assembly: str) -> bool:
    """Whether the function touches the first vector argument register."""
    return re.search(r"%xmm0\b|\b[sdqv]0\b", assembly) is not None


@pytest.mark.parametrize("pair", PAIRS)
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_moved_aggregate_is_breaking(
    tmp_path: Path, compiler: str, pair: str
) -> None:
    old_record, new_record, moves = PAIRS[pair]
    tag = "union" if "union R" in old_record else "struct"
    body = f"{tag} R sink;\nvoid take({tag} R r) {{ sink = r; }}"
    old, old_code = _build(tmp_path / "old", compiler, old_record, body)
    new, new_code = _build(tmp_path / "new", compiler, new_record, body)
    expected = _moves(compiler, *moves)
    if "tail padding" not in pair:
        assert (_reads_vector(old_code) != _reads_vector(new_code)) == expected
    code, kinds = _compare(old, new)
    assert ("value_abi_trait_changed" in kinds) == expected
    assert (code == 4) == expected


@pytest.mark.parametrize("compiler", ["gcc", "gcc-aarch64"])
@pytest.mark.parametrize("use", ["void take(union R *r) {}", "union R take(void) {}"])
def test_only_a_value_moves(tmp_path: Path, compiler: str, use: str) -> None:
    """A pointer to the union stays where it was; a returned one does not."""
    old_record, new_record, _ = PAIRS["union gains an int"]
    use = use.replace("(void) {}", "(void) { union R r = {0}; return r; }")
    old, _ = _build(tmp_path / "old", compiler, old_record, use)
    new, _ = _build(tmp_path / "new", compiler, new_record, use)
    _, kinds = _compare(old, new)
    moves = "*" not in use and _moves(compiler, True, True)
    assert ("value_abi_trait_changed" in kinds) == moves


def test_a_class_passed_by_reference_does_not_move(tmp_path: Path) -> None:
    """A non-trivial class travels as an address whatever its members are."""
    if shutil.which("g++") is None:
        pytest.skip("g++ is not installed")
    libs = []
    for name, extra in (("old", ""), ("new", " int i;")):
        source = tmp_path / f"{name}.cpp"
        source.write_text(
            "union U { float f;" + extra + " };\n"
            "struct R { U u; R(const R &); ~R(); };\n"
            "R::R(const R &) {} R::~R() {}\nvoid take(R) {}\n"
        )
        libs.append(tmp_path / name / "librec.so")
        libs[-1].parent.mkdir()
        subprocess.run(
            ["g++", "-g", "-shared", "-fPIC", source, "-o", libs[-1]], check=True
        )
    _, kinds = _compare(*libs)
    assert "value_abi_trait_changed" not in kinds


@pytest.mark.parametrize("compiler", ["gcc", "gcc-aarch64"])
@pytest.mark.parametrize("language", ["c", "c++"])
def test_a_header_shows_the_move_without_debug_info(
    tmp_path: Path, compiler: str, language: str
) -> None:
    """A stripped library and its header decide it too, in both languages."""
    command = [*COMPILERS[compiler], "-x", language, "-shared", "-fPIC"]
    command += FREESTANDING
    if shutil.which(command[0]) is None:
        pytest.skip(f"{command[0]} is not installed")
    if language == "c++" and shutil.which(command[0].replace("gcc", "g++")) is None:
        pytest.skip("the C++ compiler is not installed")
    snapshots = []
    old_record, new_record, _ = PAIRS["union gains an int"]
    for name, record in (("old", old_record), ("new", new_record)):
        home = tmp_path / name
        home.mkdir()
        tail = "" if language == "c" else "namespace n { class K; }\n"
        (home / "rec.h").write_text(f"{record}\nvoid take(union R r);\n{tail}")
        (home / "rec.c").write_text('#include "rec.h"\nvoid take(union R r) {}\n')
        subprocess.run([*command, "rec.c", "-o", "librec.so"], cwd=home, check=True)
        snapshots.append(home / "rec.json")
        dump = abicheck_command(
            "dump", home / "librec.so", "-H", home / "rec.h", "-o", snapshots[-1]
        )
        subprocess.run(dump, check=True, capture_output=True)
    code, kinds = _compare(*snapshots)
    moves = _moves(compiler, True, True)
    assert (code, "value_abi_trait_changed" in kinds) == (4 if moves else 0, moves)


TYPES = """
typedef float V4 __attribute__((vector_size(16)));
typedef int I4 __attribute__((vector_size(16)));
typedef float V2 __attribute__((vector_size(8)));
enum E { A };
"""
SHAPES = """
union R{V4 v;} | union R{V4 v;int i;} | union R{V4 v;float f;} | union R{V4 v;float f[4];}
union R{V4 v;I4 i;} | union R{V4 v;double d[2];} | struct R{V2 a;V2 b;} | struct R{V2 a;double b;}
struct R{V2 a;} | union R{V2 a;int i;} | struct R{V4 a;V4 b;} | struct R{V4 a;float f;}
struct R{_Complex float c;} | struct R{_Complex double c;} | union R{_Complex float c;int i;}
struct R{long double l;} | union R{long double l;int i;} | union R{long double l;double d;}
union R{double d;int *p;} | union R{double d;int (*p)(int);} | union R{double d;enum E e;}
union R{float f;unsigned b:3;} | struct R{float f;unsigned b:3;}
struct R{double d;unsigned b:3;float g;} | struct R{unsigned a:20;unsigned b:20;float f;}
struct R{float a,b;} | struct R{float a,b,c;} | struct R{double a,b,c;} | struct R{float a;short b;}
struct R{__int128 i;} | union R{__int128 i;double d;}
"""


@pytest.mark.parametrize("target", ["x86_64-linux-gnu", "aarch64-linux-gnu"])
def test_each_shape_is_where_the_compiler_reads_it(tmp_path: Path, target: str) -> None:
    """The registers unoptimized Clang spills are the ones the model names."""
    if shutil.which("clang") is None or shutil.which("ld.lld") is None:
        pytest.skip("clang or lld is not installed")
    shapes = [s.strip() for line in SHAPES.splitlines() for s in line.split("|")]
    for number, shape in enumerate(filter(None, shapes)):
        source = tmp_path / f"r{number}.c"
        tag = shape.split()[0]
        source.write_text(f"{TYPES}{shape};\nvoid take({tag} R r) {{ (void)r; }}\n")
        library = source.with_suffix(".so")
        clang = ["clang", f"--target={target}", "-O0", "-g", source]
        link = ["-fPIC", "-shared", "-nostdlib", "-fuse-ld=lld", "-o", library]
        subprocess.run([*clang, *link], check=True)
        done = subprocess.run(
            [*clang, "-S", "-o", "-"], check=True, capture_output=True, text=True
        )
        assembly = done.stdout.partition("take:")[2]
        side = passing_side(_snapshot(library))
        assert side is not None
        found = side.convention(side.records_by_name["R"])
        assert found is not None, shape
        if target.startswith("x86"):
            general = set(re.findall(r"%[re](?:di|si)\b", assembly))
            vector = set(re.findall(r"%xmm\d", assembly))
            counts = (found.count("INTEGER"), found.count("SSE"))
            assert (len(general), len(vector)) == counts, (shape, found)
            continue
        general = set(re.findall(r"\b[xw][0-7]\b", assembly))
        vector = set(re.findall(r"\b[sdq][0-7]\b", assembly))
        if found[0] == "vector":
            assert not general, (shape, found)
            letter = {"32": "s", "64": "d", "28": "q"}[found[1][-6:-4]]
            expected = {f"{letter}{n}" for n in range(int(found[1][0]))}
            assert vector == expected, (shape, found)
        else:
            assert "x0" in general or "w0" in general, (shape, found)


MORE_SHAPES = """
struct R{float f;} | struct R{double d;} | struct R{double d;int i;} | struct R{int i;float f;}
struct R{double d;float f;} | struct R{double d;float f;int i;} | struct R{float f[2];}
struct R{float f[4];} | struct R{float f[8];} | struct R{short s;double d;} | struct R{int i;}
struct R{double d;short s;short t;} | struct R{double d;int *p;} | struct R{int i; int j;}
struct R{struct {float a;} s;} | struct R{struct {float a;} s; int i;}
struct R{union {float a;} u;} | struct R{union {float a; int i;} u;}
struct R{float f;long i[1];} | struct R{long i[2];} | struct R{double d;unsigned long i[1];}
struct R{float f;union {long i;} u;} | struct R{float f[1];long long i[1];}
"""
TARGETS = {
    "armv7-linux-gnueabihf": [],
    "powerpc64le-linux-gnu": [],
    "riscv64-linux-gnu": ["-march=rv64gc", "-mabi=lp64d"],
    "riscv64-unknown-linux-gnu": ["-march=rv64gc", "-mabi=lp64f"],
    "loongarch64-linux-gnu": [],
    "riscv32-linux-gnu": ["-march=rv32gc", "-mabi=ilp32d"],
    "riscv32-unknown-linux-gnu": ["-march=rv32gc", "-mabi=ilp32f"],
    "x86_64-linux-gnux32": [],
    "s390x-linux-gnu": [],
}
_IN_VECTOR = re.compile(r"float|double|fp128|<\d|%(?:struct|union)\.")


@pytest.mark.parametrize("target", TARGETS)
def test_each_target_rule_is_the_compilers(tmp_path: Path, target: str) -> None:
    """Clang lowers the argument to floating, vector, integer or pointer types."""
    if shutil.which("clang") is None or shutil.which("ld.lld") is None:
        pytest.skip("clang or lld is not installed")
    shapes = [s.strip() for s in re.split(r"[|\n]", SHAPES + MORE_SHAPES) if s.strip()]
    judged = 0
    for number, shape in enumerate(shapes):
        source = tmp_path / f"r{number}.c"
        tag = shape.split()[0]
        source.write_text(f"{TYPES}{shape};\nvoid take({tag} R r) {{ (void)r; }}\n")
        library = source.with_suffix(".so")
        clang = ["clang", f"--target={target}", *TARGETS[target], "-O0", "-g", source]
        link = ["-fPIC", "-shared", "-nostdlib", "-fuse-ld=lld", "-o", library]
        done = subprocess.run([*clang, *link], capture_output=True, text=True)
        if done.returncode:
            if "is not supported on this target" in done.stderr:
                continue  # no __int128
            if "No available targets" in done.stderr or "unknown target" in done.stderr:
                pytest.skip(f"this clang has no {target} backend")
            raise AssertionError(done.stderr)
        lowered = subprocess.run(
            [*clang, "-S", "-emit-llvm", "-o", "-"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        signature = re.search(r"define[^\n]*@take\((.*)\)[^)\n]*\{", lowered)
        assert signature is not None
        side = passing_side(_snapshot(library))
        assert side is not None
        found = side.convention(side.records_by_name["R"])
        if found is None:
            assert "s390x" in target and re.search(r"\bV[24]\b", shape), shape
            continue
        found = _as_argument(found)
        judged += 1
        # The type named inside byval() is in memory, not in a register.
        given = re.sub(r"byval\([^)]*\)", "", signature[1])
        in_vector = found[0] == "vector" or not {"FLOAT", "SSE"}.isdisjoint(found)
        assert in_vector == bool(_IN_VECTOR.search(given)), (shape, found, given)
        assert (found == ("memory",)) == given.startswith("ptr"), (shape, found, given)
    assert judged > 25


HELD_SHAPES = """
struct I{double d;}; struct R{struct I i;} | struct I{double d;}; struct R{struct I i; int j;}
struct R{int a,b;double d;} | struct R{double d[2];} | struct R{long a,b,c;} | union R{double d;}
struct R{float a;double b;} | struct R{float a;int b;double c;} | struct R{double a;float b,c;}
struct R{double a,b,c,d;} | struct R{long a,b,c;double d;} | struct R{float f;} | union R{float f;}
"""
#: Clang's target and the linker for it, LLD where it has one.
PLACING = {
    "mips64el-linux-gnuabi64": ["-fuse-ld=lld"],
    "mips64el-linux-gnuabin32": ["-fuse-ld=lld"],
    "s390x-linux-gnu": ["-fuse-ld=lld"],
    "sparc64-linux-gnu": ["-fuse-ld=lld"],
    "powerpc64-linux-gnu": ["--ld-path=powerpc64-linux-gnu-ld"],
}
_LOWERED = {"double": 64, "float": 32, "fp128": 128, "ppc_fp128": 128, "ptr": 64}


def _lowered_places(types: str) -> dict[int, str]:
    """``{bit offset: register file}`` of the scalars Clang lowered a value to."""
    places, at = {}, 0
    for one in re.findall(r"\b(double|float|fp128|ppc_fp128|ptr|i\d+)\b", types):
        bits = _LOWERED.get(one) or int(one[1:])
        at = (at + min(bits, 64) - 1) // min(bits, 64) * min(bits, 64)
        places[at] = "vector" if "double" in one or "f" in one else "general"
        at += bits
    return places


@pytest.mark.parametrize("target", PLACING)
def test_each_scalar_is_placed_where_the_compiler_puts_it(
    tmp_path: Path, target: str
) -> None:
    """Targets whose argument and result rules differ, one scalar at a time."""
    linker = PLACING[target]
    if not all(map(shutil.which, ("clang", linker[0].partition("=")[2]))) and (
        shutil.which("clang") is None or shutil.which("ld.lld") is None
    ):
        pytest.skip("clang or a linker for the target is not installed")
    if "ld-path" in linker[0] and shutil.which(linker[0].partition("=")[2]) is None:
        pytest.skip("no linker for the target")
    text = SHAPES + MORE_SHAPES + HELD_SHAPES
    judged = 0
    for number, shape in enumerate(s for s in re.split(r"[|\n]", text) if s.strip()):
        source = tmp_path / f"r{number}.c"
        found_tag = re.search(r"(struct|union) R", shape)
        assert found_tag is not None
        tag = found_tag[1]
        source.write_text(
            f"{TYPES}{shape};\nvoid take({tag} R r) {{ (void)r; }}\n"
            f"{tag} R source; {tag} R give(void) {{ return source; }}\n"
        )
        library = source.with_suffix(".so")
        clang = ["clang", f"--target={target}", "-O0", "-g", source]
        link = ["-fPIC", "-shared", "-nostdlib", *linker, "-o", library]
        done = subprocess.run([*clang, *link], capture_output=True, text=True)
        if "No available targets" in done.stderr or "unknown target" in done.stderr:
            pytest.skip(f"this clang has no {target} backend")
        assert done.returncode == 0, done.stderr
        lowered = subprocess.run(
            [*clang, "-S", "-emit-llvm", "-o", "-"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        taken = re.search(r"define[^\n]*@take\((.*)\)[^)\n]*\{", lowered)
        given = re.search(r"define (.*)@give\((.*)\)[^)\n]*\{", lowered)
        assert taken is not None and given is not None
        structs = dict(re.findall(r"(%\S+) = type (.*)", lowered))
        side = passing_side(_snapshot(library))
        assert side is not None
        record = side.records_by_name["R"]
        for returned, types in ((False, taken[1]), (True, given[1])):
            found = side.convention(record, returned)
            if found is None:
                assert "union" in shape or re.search(r"\bV[24]\b", shape), shape
                continue
            judged += 1
            for name, body in structs.items():
                types = types.replace(name, body)
            in_memory = "sret" in given[2] if returned else "ptr noundef" in types
            assert (found == ("memory",)) == in_memory, (shape, returned, types)
            if in_memory:
                continue
            places = _lowered_places(types)
            if found[0] != "at":
                assert (found[0] == "vector") == ("vector" in places.values()), shape
                continue
            for place in found[1:]:
                at, where = place.split(":")
                word = max(p for p in places if p <= int(at))
                assert places[word] == where, (shape, returned, found, types)
    assert judged > 50


@pytest.mark.parametrize("arch", ["arm64", "x86_64"])
def test_a_union_moves_in_a_dylib(tmp_path: Path, arch: str) -> None:
    """Apple's targets follow the same two conventions."""
    linker = next(filter(None, map(shutil.which, ("ld64.lld", "ld64.lld-18"))), "")
    if not (linker and shutil.which("clang") and shutil.which("dsymutil")):
        pytest.skip("clang, ld64.lld or dsymutil is not installed")
    libs = []
    for name, record in (("old", PAIRS["union gains an int"][0]), ("new", "")):
        home = tmp_path / name
        home.mkdir()
        record = record or PAIRS["union gains an int"][1]
        (home / "r.c").write_text(f"{record}\nvoid take(union R r) {{ (void)r; }}\n")
        for command in (
            ["clang", f"--target={arch}-apple-macos13", "-g", "-c", "r.c"],
            [linker, "-arch", arch, "-platform_version", "macos", "13", "13"]
            + ["-dylib", "r.o", "-o", "librec.dylib"],
            ["dsymutil", "librec.dylib"],
        ):
            subprocess.run(command, cwd=home, check=True)
        libs.append(home / "librec.dylib")
    code, kinds = _compare(*libs)
    assert (code, "value_abi_trait_changed" in kinds) == (4, True)


def test_scalar_sizes_are_the_compilers() -> None:
    """Every order of every specifier list, against the C compiler's sizeof."""
    if WIN64:
        pytest.skip("the model is LP64, and this host's long has 4 bytes")
    if shutil.which("gcc") is None:
        pytest.skip("gcc is not installed")
    lists = ["float", "double", "char", "signed char", "unsigned", "signed", "int"]
    lists += ["short", "unsigned short int", "long", "long unsigned int", "_Bool"]
    lists += ["long long", "unsigned long long int", "const volatile long"]
    spellings = sorted(
        {" ".join(p) for one in lists for p in itertools.permutations(one.split())}
    )
    checks = []
    for spelling in spellings:
        abi = lp64_scalar(spelling)
        assert abi is not None, spelling
        checks.append(f'_Static_assert(sizeof({spelling}) == {abi.size}, "size");')
        floating = abi.encoding is FundamentalEncoding.FLOAT
        checks.append(
            f'_Static_assert((({spelling})1 / 2 != 0) == {int(floating)}, "class");'
        )
    subprocess.run(
        ["gcc", "-xc", "-fsyntax-only", "-"],
        input="\n".join(checks),
        text=True,
        check=True,
    )
    for other in (
        "long double",
        "struct S",
        "int *",
        "signed unsigned",
        "",
        "bool int",
    ):
        assert lp64_scalar(other) is None, other


WIDE = "typedef float V8 __attribute__((vector_size(32)));\n"


@pytest.mark.parametrize(
    ("old_record", "new_record", "declined"),
    [
        ("union R { V8 v; };", "union R { V8 v; int i; };", True),
        ("union R { V8 v; };", "union R { V8 v; };", False),
        ("union R { long l[4]; };", "union R { long l[4]; double d[4]; };", False),
    ],
)
def test_an_undecided_move_is_stated(
    tmp_path: Path, old_record: str, new_record: str, declined: bool
) -> None:
    """A 32-byte vector's place depends on the caller's CPU flags on x86-64.
    The AArch64 model reads no vector that wide either; Win64 has no model."""
    body = "void take(union R r) { (void)r; }"
    old, _ = _build(tmp_path / "old", "gcc", WIDE + old_record, body)
    new, _ = _build(tmp_path / "new", "gcc", WIDE + new_record, body)
    _, kinds = _compare(old, new)
    report = (new.parent / "report.json").read_text()
    assert "value_abi_trait_changed" not in kinds
    assert ("not decided on this target" in report) == (declined and not WIN64)
