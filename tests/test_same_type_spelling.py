"""One type under two spellings is no change; two types under one spelling are.

Every row is a pair of spellings for one declaration slot. ``std::is_same`` in a
compiled translation unit, not abicheck, says whether the pair is one type. Each
row is then put into a result, a parameter, a field and a variable of a real
library, and compared in every evidence lane: headers through CastXML, headers
through Clang, and DWARF alone.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.model.resolved_type import parameter_slot, slot_key
from abicheck.serialization import load_snapshot
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="builds ELF shared objects"
    ),
]

_PRELUDE = """
#pragma once
#include <stddef.h>
#include <stdint.h>
struct G { int a; };
typedef G GA;
typedef struct GT { int a; } GT;
struct A { typedef int T; typedef G R; };
struct B { typedef double T; };
struct Derived : A {};
template <class X> struct Tr { typedef X type; };
template <class X, int N = 3> struct Box { X v[N]; };
template <class X> using Box4 = Box<X, 4>;
namespace n {
struct L { int x; };
using LA = L;
using LB = LA;
enum E { E0 };
namespace in { struct D { int d; }; }
using in::D;
}
namespace m { struct L { double y; }; typedef float H; }
namespace k { typedef int H; }
namespace short_ns = n::in;
typedef G Aligned __attribute__((aligned(64)));
"""

#: (id, old spelling, new spelling); written inside ``namespace n``.
_PAIRS = [
    ("stdint", "unsigned char *", "uint8_t *"),
    ("stdint_reverse", "const uint32_t *", "unsigned const *"),
    ("size", "size_t *", "unsigned long *"),
    ("qualify", "L *", "n::L *"),
    ("rooted", "const L *", "::n::L const *"),
    ("qualify_enum", "E *", "n::E *"),
    ("class_alias", "L *", "LA *"),
    ("alias_chain", "LA **", "LB **"),
    ("c_style_tag", "GT *", "struct ::GT *"),
    ("member_alias", "G *", "A::R *"),
    ("inherited_alias", "int *", "Derived::T *"),
    ("using_declaration", "in::D *", "D *"),
    ("namespace_alias", "in::D *", "short_ns::D *"),
    ("alias_template", "Box<L, 4> *", "Box4<n::L> *"),
    ("default_argument", "Box<LA> *", "Box<L, 3> *"),
    ("nested_argument", "Box<Box<L>> *", "Box<Box<LA, 3>, 3> *"),
    ("dependent_member", "int *", "Tr<int>::type *"),
    ("callback", "int (*)(L *, uint8_t)", "Tr<int>::type (*)(LA *, unsigned char)"),
    ("member_pointer", "int L::*", "int LA::*"),
    ("array_pointer", "uint8_t (*)[4]", "unsigned char (*)[4]"),
    ("differ_member_alias", "A::T *", "B::T *"),
    ("differ_namespace_alias", "k::H *", "m::H *"),
    ("differ_same_leaf_class", "L *", "m::L *"),
    ("differ_trait", "Tr<int>::type *", "Tr<float>::type *"),
    ("differ_argument", "Box<L> *", "Box<L, 4> *"),
    ("differ_callback", "A::T (*)(int)", "B::T (*)(int)"),
    ("differ_sign", "uint8_t *", "int8_t *"),
    ("differ_pointee_const", "LA *", "const L *"),
    ("differ_depth", "LA *", "L **"),
]
_STD = {"c": "c11", "c++": "c++17"}
_LANES = ("castxml", "clang", "dwarf")
_BREAKING = {"func_return_changed", "type_field_type_changed", "var_type_changed"}


def _run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=600)


def _alias(name: str, spelling: str) -> str:
    return f"using {name} = {spelling};"


def _declare(name: str, spelling: str) -> str:
    """*name* declared with *spelling*, whose declarator may enclose it."""
    for mark in ("(*)", "::*"):
        head, found, tail = spelling.partition(mark)
        if found:
            return f"{head}{mark.replace('*)', '*' + name + ')') if ')' in mark else mark + name}{tail}"
    return f"{spelling} {name}"


def _header(side: int, rows: list[tuple[str, str, str]], tail: str = "") -> str:
    lines = [_PRELUDE, "namespace n {"]
    for row in rows:
        name, spelling = row[0], row[1 + side]
        lines += [
            _declare(f"r_q_{name}_q()", spelling) + ";",
            f"struct S_q_{name}_q {{ {_declare('member', spelling)}; int after; }};",
            f"int use_q_{name}_q(S_q_{name}_q *);",
            f"extern {_declare(f'v_q_{name}_q', spelling)};",
        ]
        if not name.startswith("differ"):
            lines.append(f"int p_q_{name}_q({_declare('arg', spelling)});")
    return "\n".join([*lines, "}", tail])


def _source(rows: list[tuple[str, str, str]], side: int) -> str:
    lines = ['#include "lib.h"', "namespace n {"]
    for row in rows:
        name, spelling = row[0], row[1 + side]
        lines += [
            _declare(f"r_q_{name}_q()", spelling) + " { return 0; }",
            f"int use_q_{name}_q(S_q_{name}_q *s) {{ return s->after; }}",
            f"{_declare(f'v_q_{name}_q', spelling)} = 0;",
        ]
        if not name.startswith("differ"):
            lines.append(
                f"int p_q_{name}_q({_declare('arg', spelling)}) {{ return 0; }}"
            )
    return "\n".join([*lines, "}"])


def _compare(tmp: Path, lane: str, language: str = "c++") -> list[dict[str, object]]:
    if lane == "castxml" and shutil.which("castxml") is None:
        pytest.skip("castxml not available")
    if lane == "clang" and shutil.which("clang++") is None:
        pytest.skip("clang not available")
    command = [*abicheck_command(), "compare", "old/lib.so", "new/lib.so"]
    command += ["-o", "json=out.json"]
    if lane != "dwarf":
        for side in ("old", "new"):
            _run(["strip", "-g", f"{side}/lib.so"], tmp)
            command += ["--header", f"{side}={side}/lib.h"]
        command += [
            "--set",
            f"compile.frontend={lane}",
            "--set",
            f"compile.std={_STD[language]}",
        ]
        command += ["--set", f"compile.lang={language}"]
        if (
            lane == "clang"
            and language == "c"
            and (tmp / "old/lib.so").read_bytes()[:2] == b"MZ"
        ):
            # C exports have no C++ mangling to distinguish the MinGW
            # enum representation from Clang's MSVC default.
            triple = subprocess.check_output(["gcc", "-dumpmachine"], text=True).strip()
            command += ["--set", f"compile.options=[--target={triple}]"]
    result = _run(command, tmp)
    assert (tmp / "out.json").exists(), result.stderr
    found = json.loads((tmp / "out.json").read_text())["changes"]
    assert isinstance(found, list)
    return found


def _build(
    tmp: Path,
    headers: tuple[str, str],
    sources: tuple[str, str],
    language: str = "c++",
    *,
    debug: bool = True,
) -> None:
    if shutil.which("g++") is None:
        pytest.skip("g++ not available")
    for side, header, source in zip(("old", "new"), headers, sources, strict=True):
        folder = tmp / side
        folder.mkdir()
        (folder / "lib.h").write_text(header)
        name = "lib.c" if language == "c" else "lib.cpp"
        (folder / name).write_text(source)
        command = ["gcc" if language == "c" else "g++", f"-std={_STD[language]}"]
        # A Darwin link with -g produces a separate .dSYM that strip -g leaves
        # available to the checker. Header-only comparisons must omit it.
        command.append("-g" if debug else "-g0")
        built = _run([*command, "-shared", "-fPIC", "-o", "lib.so", name], folder)
        assert built.returncode == 0, built.stderr


def test_the_compiler_agrees_which_rows_are_one_type(tmp_path: Path) -> None:
    """The table's own oracle: ``differ_`` names exactly the unequal pairs."""
    if shutil.which("g++") is None:
        pytest.skip("g++ not available")
    lines = [_PRELUDE, "#include <type_traits>", "namespace n {"]
    for name, old, new in _PAIRS:
        same = str(not name.startswith("differ")).lower()
        lines += [_alias(f"o_{name}", old), _alias(f"n_{name}", new)]
        lines.append(
            f'static_assert(std::is_same<o_{name}, n_{name}>::value == {same}, "{name}");'
        )
    (tmp_path / "check.cpp").write_text("\n".join([*lines, "}"]))
    result = _run(["g++", "-std=c++17", "-fsyntax-only", "check.cpp"], tmp_path)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("lane", _LANES)
def test_spelling_decides_nothing(tmp_path: Path, lane: str) -> None:
    headers = (_header(0, _PAIRS), _header(1, _PAIRS))
    _build(tmp_path, headers, (_source(_PAIRS, 0), _source(_PAIRS, 1)))
    found = _compare(tmp_path, lane)
    told = {
        (str(change["kind"]), row[1])
        for change in found
        if (row := re.search(r"_q_(\w+?)_q", str(change["symbol"])))
    }
    same = {(kind, name) for kind, name in told if not name.startswith("differ")}
    assert same == set()
    expected = {
        (kind, name)
        for name, _, _ in _PAIRS
        if name.startswith("differ")
        for kind in _BREAKING
    }
    assert {(kind, name) for kind, name in told if kind in _BREAKING} == expected


@pytest.mark.parametrize("lane", _LANES)
def test_a_c_symbol_does_not_state_its_parameters(tmp_path: Path, lane: str) -> None:
    """Without mangling only the slot tells ``A::T *`` from ``B::T *``; one
    respelled neighbour must not hide it."""
    spelled = (("unsigned char", "A::T"), ("uint8_t", "B::T"))
    headers = [
        f'{_PRELUDE}extern "C" int use({same} *a, {other} *b);\n'
        f'extern "C" int ok({same} *a);\n'
        for same, other in spelled
    ]
    sources = [
        f'#include "lib.h"\nint use({same} *a, {other} *b) {{ return a && b; }}\n'
        f"int ok({same} *a) {{ return !a; }}\n"
        for same, other in spelled
    ]
    _build(tmp_path, (headers[0], headers[1]), (sources[0], sources[1]))
    found = {(str(c["kind"]), str(c["symbol"])) for c in _compare(tmp_path, lane)}
    assert ("func_params_changed", "use") in found
    assert not any(symbol == "ok" for _, symbol in found)


@pytest.mark.parametrize("lane", _LANES)
def test_an_attributed_alias_is_more_than_a_name(tmp_path: Path, lane: str) -> None:
    """``Aligned *`` promises an alignment ``G *`` does not: no producer may
    call the two one type, although ``std::is_same`` ignores the attribute."""
    rows = [("aligned", "Aligned *", "G *")]
    headers = (_header(0, rows), _header(1, rows))
    _build(tmp_path, headers, (_source(rows, 0), _source(rows, 1)))
    kinds = {str(c["kind"]) for c in _compare(tmp_path, lane)}
    assert "func_return_changed" in kinds


@pytest.mark.parametrize("lane", _LANES)
def test_a_retargeted_alias_is_told_once(tmp_path: Path, lane: str) -> None:
    """The alias is the subject of its own change, not each slot that spells it."""
    rows = [("held", "Kept *", "Kept *")]
    headers = tuple(
        _header(side, rows).replace(
            "namespace n {", f"typedef {base} Kept;\nnamespace n {{", 1
        )
        for side, base in enumerate(("int", "double"))
    )
    _build(tmp_path, (headers[0], headers[1]), (_source(rows, 0), _source(rows, 1)))
    kinds = [str(c["kind"]) for c in _compare(tmp_path, lane)]
    assert "typedef_base_changed" in kinds
    assert "func_return_changed" not in kinds


_UNNAMED = 'typedef struct {{ {members} }} {declarator};\nextern "C" int use(H h);\n'


@pytest.mark.parametrize("declarator", ["*H", "H[2]"])
@pytest.mark.parametrize(
    ("before", "after", "changed"),
    [
        ("int a; float b;", "int a; float b;", False),
        ("int a; float b;", "float b; int a;", True),
        ("struct { int z; } w; int a;", "struct { long z; } w; int a;", True),
        ("enum { X } k; struct tag *n;", "enum { X } k; struct tag *n;", False),
        ("enum { X } k; struct tag *n;", "enum { X } k; struct gat *n;", True),
    ],
    ids=["same", "swapped", "nested", "same_tags", "other_tag"],
)
@pytest.mark.parametrize("lane", _LANES)
def test_an_unnamed_record_is_its_members(
    tmp_path: Path, lane: str, before: str, after: str, changed: bool, declarator: str
) -> None:
    """Neither the directory nor the line of the header is part of the type."""
    headers = (
        _UNNAMED.format(members=before, declarator=declarator),
        "// moved\n" + _UNNAMED.format(members=after, declarator=declarator),
    )
    source = '#include "lib.h"\nint use(H h) { return h != 0; }\n'
    _build(tmp_path, headers, (source, source))
    kinds = {str(c["kind"]) for c in _compare(tmp_path, lane)}
    # DWARF drops an alias whose only use decayed; the slot then tells.
    # Where the members are recorded, the one that changed is named.
    told = kinds & {
        "typedef_base_changed",
        "func_params_changed",
        "type_field_type_changed",
    }
    assert bool(told) is changed
    assert changed or kinds <= {"declaration_coordinates_shifted"}


_MACROS = """
#define CB __attribute__((ms_abi))
#define CB2 __attribute__((ms_abi))
"""


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    "spelling",
    ["CB int (*h)({})", "CB int (*h[2])({})", "CB int (**h)({})", "int (CB *h)({})"],
)
def test_a_convention_macro_hides_no_parameter(
    tmp_path: Path, lane: str, spelling: str
) -> None:
    """CastXML drops a function type whose attribute came from a macro."""
    template = (
        _MACROS + "struct S {{ {}; int after; }};\nint use(S *);\nint kept(S *);\n"
    )
    source = '#include "lib.h"\nint use(S *s) { return s->after; }\n'
    source += "int kept(S *s) { return !s->after; }\n"
    headers = [template.format(spelling.format(arg)) for arg in ("int", "double")]
    _build(tmp_path, (headers[0], headers[1]), (source, source))
    kinds = {str(c["kind"]) for c in _compare(tmp_path, lane)}
    assert "type_field_type_changed" in kinds


@pytest.mark.parametrize("lane", _LANES)
def test_a_renamed_convention_macro_changes_nothing(tmp_path: Path, lane: str) -> None:
    header = _MACROS + "struct S {{ {} int (*h)(int); }};\nint use(S *);\n"
    source = '#include "lib.h"\nint use(S *s) { return !s->h; }\n'
    headers = (header.format("CB"), header.format("CB2"))
    _build(tmp_path, headers, (source, source))
    assert _compare(tmp_path, lane) == []


@pytest.mark.parametrize("lane", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("old", "new", "changed"),
    [
        ("#define CB __attribute__((ms_abi))", None, False),
        ("#define X __attribute__((__ms_abi__))\n#define CB X", None, False),
        ("#define CB __attribute__((sysv_abi))", "#define CB", False),
        ("#define CB __attribute__((ms_abi))", "#define CB", True),
        (
            "#define CB __attribute__((ms_abi))",
            "#define CB __attribute__((sysv_abi))",
            True,
        ),
    ],
)
def test_a_c_convention_macro_reads_as_its_attribute(
    tmp_path: Path, lane: str, old: str, new: str | None, changed: bool
) -> None:
    """A C field names only the macro; its definition tells the convention.
    ``None`` spells the attribute out. GCC writes no convention into DWARF."""
    body = "struct S { int (%s *h)(int); };\nint use(struct S *s, int (%s *p)(int));\n"
    attribute = "CB" if new is not None else "__attribute__((ms_abi))"
    headers = (
        f"{old}\n{body % ('CB', 'CB')}",
        f"{new or ''}\n{body % (attribute, attribute)}",
    )
    # The definition repeats each side's own parameter type.
    sources = tuple(
        f'#include "lib.h"\nint use(struct S *s, int ({spelling} *p)(int))\n'
        "{ return s->h(1) + p(2); }\n"
        for spelling in ("CB", attribute)
    )
    _build(tmp_path, headers, (sources[0], sources[1]), language="c")
    kinds = {str(c["kind"]) for c in _compare(tmp_path, lane, language="c")}
    told = kinds & {"type_field_type_changed", "func_params_changed"}
    assert told == (
        {"type_field_type_changed", "func_params_changed"} if changed else set()
    )


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    ("spelling", "changed"),
    [
        ("rec_t *", False),
        ("struct rec const *", True),
        ("aligned_t *", True),
        ("struct other *", True),
        ("struct rec **", True),
    ],
)
def test_a_c_parameter_respelled_through_an_alias(
    tmp_path: Path, lane: str, spelling: str, changed: bool
) -> None:
    """C symbols carry no types, so the slot alone tells."""
    header = (
        "struct rec {{ int a; }}; struct other {{ long b; }};\n"
        "typedef struct rec rec_t;\n"
        "typedef struct rec aligned_t __attribute__((aligned(64)));\n"
        "int use({} p);\n"
    )
    spellings = ("struct rec *", spelling)
    _build(
        tmp_path,
        (header.format(spellings[0]), header.format(spellings[1])),
        (
            f'#include "lib.h"\nint use({spellings[0]} p) {{ return p != 0; }}\n',
            f'#include "lib.h"\nint use({spellings[1]} p) {{ return p != 0; }}\n',
        ),
        language="c",
    )
    found = _compare(tmp_path, lane, language="c")
    assert ("use" in {str(c["symbol"]) for c in found}) is changed


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    ("before", "after", "changed"),
    [
        ("T f(); typedef double T; T g();", "typedef double T; T f(); T g();", True),
        ("T f(); typedef double T; T g();", "int f(); typedef double T; T g();", False),
        ("T f(); typedef double T; T g();", "typedef double T; T g(); T f();", True),
        (
            "T f(); typedef double T; T g();",
            "typedef double T; T g(); int f();",
            False,
        ),
        (
            "struct U; U *f(); struct U { int a; }; T g();",
            "struct U { int a; }; T g(); n::U *f();",
            False,
        ),
    ],
)
def test_a_name_means_what_was_declared_before_it(
    tmp_path: Path, lane: str, before: str, after: str, changed: bool
) -> None:
    """[basic.scope]: a later declaration does not take an earlier use over."""
    header = "typedef int T;\nnamespace n {{ {} }}\n"
    source = '#include "lib.h"\nnamespace n {{ {} f() {{ return 0; }} {} g() {{ return 0; }} }}\n'
    result = "U *" if "U" in before else "::T"
    _build(
        tmp_path,
        (header.format(before), header.format(after)),
        (
            source.format(result, "T"),
            source.format("T" if changed else result, "T"),
        ),
    )
    kinds = {
        str(c["kind"]) for c in _compare(tmp_path, lane) if "1f" in str(c["symbol"])
    }
    assert ("func_return_changed" in kinds) is changed


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(("base", "changed"), [("T", False), ("O", True)])
def test_a_c_structure_is_no_scope(
    tmp_path: Path, lane: str, base: str, changed: bool
) -> None:
    """C17 6.2.1: the tag of a nested definition has file scope."""
    header = (
        "struct S {{ struct T {{ int a; }} t; struct O {{ long b; }} o; }};\n"
        "typedef struct {} alias;\n{} *f(struct S *s);\n"
    )
    headers = (header.format(base, "struct T"), header.format(base, "alias"))
    source = '#include "lib.h"\n{} *f(struct S *s) {{ return (void *)s; }}\n'
    sources = (source.format("struct T"), source.format("alias"))
    _build(tmp_path, headers, sources, language="c")
    found = _compare(tmp_path, lane, language="c")
    assert ("f" in {str(c["symbol"]) for c in found}) is changed


@pytest.mark.parametrize("lane", ["castxml", "clang"])
def test_a_c_tag_and_an_alias_of_its_name_are_two_types(
    tmp_path: Path, lane: str
) -> None:
    """C17 6.2.3: ``struct X`` and ``X`` live in two name spaces."""
    header = (
        "struct X { int a; }; typedef struct { float a; } X;\n"
        "typedef struct Y { int b; } Y;\n"
        "void f(struct X *p); void g(X *p); void h(struct Y *p); void k(Y *p);\n"
    )
    source = '#include "lib.h"\nvoid f(struct X *p) {} void g(X *p) {}\n'
    source += "void h(struct Y *p) {} void k(Y *p) {}\n"
    _build(tmp_path, (header, header), (source, source), language="c")
    command = [*abicheck_command(), "dump", "new/lib.so", "--header", "new/lib.h"]
    command += ["--set", f"compile.frontend={lane}", "--set", "compile.lang=c"]
    result = _run([*command, "-o", "out.json"], tmp_path)
    assert result.returncode == 0, result.stderr
    slots = load_snapshot(tmp_path / "out.json").resolved_slot_types or {}
    first = {name: slots.get(slot_key(parameter_slot(0), name)) for name in "fghk"}
    assert first["f"] == "X*"
    assert first["g"] != first["f"]
    assert first["h"] == first["k"] == "Y*"


@pytest.mark.parametrize("lane", _LANES)
def test_an_array_of_an_alias_template_follows_its_target(
    tmp_path: Path, lane: str
) -> None:
    """``ptr<L> m[2]`` keeps its spelling when ``ptr`` names another template.
    GCC writes the alias into DWARF, where the change is told on the alias."""
    header = (
        "namespace m {{ struct L; template <class T> struct One {{ T *p; }};\n"
        "template <class T> struct Two {{ T *p; void *q; }};\n"
        "template <class T> using ptr = {}<T>;\n"
        "struct W {{ ptr<L> m[2]; }}; int f(W *w); }}\n"
    )
    source = '#include "lib.h"\nnamespace m { int f(W *w) { return w != 0; } }\n'
    _build(tmp_path, (header.format("One"), header.format("Two")), (source, source))
    kinds = {str(c["kind"]) for c in _compare(tmp_path, lane)}
    told = "typedef_base_changed" if lane == "dwarf" else "type_field_type_changed"
    assert told in kinds
