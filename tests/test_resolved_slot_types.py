"""The pieces that decide whether a slot kept its type."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.compare.same_type_slots import ResolvedSlots, drop_same_type_respellings
from abicheck.extract.headers.castxml.macro_function_types import (
    function_under_declarator,
)
from abicheck.extract.headers.clang.type_text import split_return
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.resolved_type import (
    RETURN_SLOT,
    TYPEDEF_SLOT,
    arithmetic,
    array,
    function,
    leaf,
    parameter,
    parameter_slot,
    pointer,
    qualify,
    render,
    slot_key,
    spells_unnamed_record,
)
from abicheck.serialization import snapshot_from_dict, snapshot_to_json


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("unsigned long", "long unsigned int"),
        ("signed short", "short int"),
        ("_Bool", "bool"),
        ("long long", "signed long long int"),
    ],
)
def test_specifier_order_names_one_builtin(one: str, other: str) -> None:
    assert arithmetic(one) == arithmetic(other)


@pytest.mark.parametrize(
    ("one", "other"),
    [("char", "signed char"), ("long", "long long"), ("float", "double")],
)
def test_distinct_builtins_stay_distinct(one: str, other: str) -> None:
    assert arithmetic(one) != arithmetic(other)


def test_language_adjustments() -> None:
    """[dcl.fct]/5, [dcl.ref]/6 and [dcl.array]/1, written out by hand."""
    integer = arithmetic("int")
    assert integer is not None
    assert render(parameter(array(integer, "4"))) == "int*"
    assert render(parameter(qualify(integer, "const"))) == "int"
    assert render(parameter(function(integer, [], False))) == "{()->int}*"
    assert render(pointer(pointer(integer, "&&"), "&")) == "int&"
    assert render(pointer(pointer(integer, "&&"), "&&")) == "int&&"
    grid = array(array(integer, "3"), "2")
    assert render(grid) == "int[2][3]"
    assert render(qualify(grid, "const")) == "int const[2][3]"
    assert render(qualify(pointer(integer), "const")) == "int* const"


def test_only_an_unnamed_record_is_spelled_by_members() -> None:
    assert spells_unnamed_record("struct[8]{a::int;}*")
    assert spells_unnamed_record("{(union{a::int;}*)->int}*")
    assert not spells_unnamed_record("{(n::my_struct*)->int}*")


@pytest.mark.parametrize(
    ("declared", "result"),
    [
        ("int (int)", "int"),
        ("const L *(int, char) const", "const L *"),
        ("std::function<int (int)> (int) noexcept", "std::function<int (int)>"),
        ("auto () const -> decltype(h())", "decltype(h())"),
        ("uint8_t (*())[4]", "uint8_t (*)[4]"),
        ("A::T (*(int))(int) const", "A::T (*)(int) const"),
        ("int (C::*(int) const)(int) const", "int (C::*)(int) const"),
        ("int (*(*(int))(char))[3]", "int (*(*)(char))[3]"),
    ],
)
def test_the_result_of_a_function_type(declared: str, result: str) -> None:
    split = split_return({"qualType": declared})
    assert split is not None
    assert split["qualType"] == result


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ("CB int (*)(int)", "CB int (int)"),
        (
            "CB int ((*[2]))(int) __attribute__((ms_abi))",
            "int (int) __attribute__((ms_abi))",
        ),
        ("CB void (**)(void)", "CB void (void)"),
        ("CB L *(*)(char *)", "CB L * (char *)"),
        ("cb_t", None),
        ("CB int", None),
    ],
)
def test_the_function_under_a_macro_attribute(
    declared: str, expected: str | None
) -> None:
    assert function_under_declarator(declared) == expected


def _side(slots: dict[str, str] | None, *types: str) -> AbiSnapshot:
    function_ = Function(
        name="use",
        mangled="use",
        return_type=types[0],
        params=[Param(name=f"p{i}", type=t) for i, t in enumerate(types[1:])],
        is_extern_c=True,
    )
    return AbiSnapshot(
        library="lib",
        version="1",
        functions=[function_],
        from_headers=True,
        ast_producer="castxml",
        resolved_slot_types=slots,
    )


def _change(kind: ChangeKind, old: str, new: str) -> Change:
    return Change(kind=kind, symbol="use", description="", old_value=old, new_value=new)


_P0, _P1 = (slot_key(parameter_slot(i), "use") for i in range(2))


@pytest.mark.parametrize(
    ("old_slots", "new_slots", "dropped"),
    [
        ({_P0: "n::L*", _P1: "int"}, {_P0: "n::L*", _P1: "int"}, True),
        ({_P0: "n::L*", _P1: "int"}, {_P0: "m::L*", _P1: "int"}, False),
        # The neighbour kept its spelling and changed its type.
        ({_P0: "n::L*", _P1: "int"}, {_P0: "n::L*", _P1: "double"}, False),
        # One side resolved nothing: the written difference stands.
        ({_P0: "n::L*", _P1: "int"}, {_P1: "int"}, False),
        ({_P0: "n::L*", _P1: "int"}, None, False),
    ],
)
def test_a_parameter_finding_needs_both_sides_types(
    old_slots: dict[str, str], new_slots: dict[str, str] | None, dropped: bool
) -> None:
    old, new = (
        _side(old_slots, "int", "L *", "T"),
        _side(new_slots, "int", "n::L *", "T"),
    )
    change = _change(ChangeKind.FUNC_PARAMS_CHANGED, "L *, T", "n::L *, T")
    assert (drop_same_type_respellings([change], old, new) == []) is dropped


def test_a_word_the_resolved_text_omits_keeps_the_finding() -> None:
    key = slot_key(RETURN_SLOT, "use")
    old, new = _side({key: "int*"}, "int *"), _side({key: "int*"}, "_Atomic int *")
    change = _change(ChangeKind.FUNC_RETURN_CHANGED, "int *", "_Atomic int *")
    assert drop_same_type_respellings([change], old, new) == [change]


def test_two_producers_prove_equality_but_no_difference() -> None:
    key = slot_key(RETURN_SLOT, "use")
    old, new = _side({key: "int*"}, "T *"), _side({key: "double*"}, "T *")
    assert ResolvedSlots(old, new).resolved_change(
        (RETURN_SLOT, "use"), "T *", "T *"
    ) == (
        "int*",
        "double*",
    )
    new.ast_producer = "clang"
    assert (
        ResolvedSlots(old, new).resolved_change((RETURN_SLOT, "use"), "T *", "T *")
        is None
    )


def test_a_retargeted_alias_owns_its_change() -> None:
    key, alias = slot_key(RETURN_SLOT, "use"), slot_key(TYPEDEF_SLOT, "n::T")
    old = _side({key: "int*", alias: "int"}, "T *")
    new = _side({key: "long*", alias: "long"}, "T *")
    assert ResolvedSlots(old, new).resolved_change(key, "T *", "T *") is None


def test_the_table_survives_storage() -> None:
    table = {_P0: "n::L*", slot_key(TYPEDEF_SLOT, "n::T"): render(leaf("n::L"))}
    loaded = snapshot_from_dict(
        json.loads(snapshot_to_json(_side(table, "int", "L *")))
    )
    assert loaded.resolved_slot_types == table
    absent = snapshot_from_dict(json.loads(snapshot_to_json(_side(None, "int", "L *"))))
    assert not absent.resolved_slot_types


_WHOLE = """
typedef struct { int n; } named_t;
struct Whole {
  struct { char a; unsigned b : 3; unsigned c : 9; struct { long d; } e; } packed;
  union { int x; double y; } either;
  named_t named;
};
double _Complex wide;
float _Complex narrow;
int use(struct Whole *w, named_t *t) { return w->packed.a + t->n; }
"""


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF")
@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_every_form_of_one_debug_info_names_one_type(
    tmp_path: Path, compiler: str
) -> None:
    """DWARF versions write a member's place in four ways, and type units join
    equal records: the resolved type is that of the source in all of them.

    The expected texts are the x86-64 psABI layout of the source, by hand.
    """
    from abicheck.service import run_dump

    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} not installed")
    source = tmp_path / "a.c"
    source.write_text(_WHOLE)
    expected = {
        slot_key("field", "Whole", "packed"): (
            "struct[16]{a:0:char;b:8:3:unsigned int;c:11:9:unsigned int;"
            "e:64:struct[8]{d:0:long;};}"
        ),
        slot_key("field", "Whole", "either"): "union[8]{x:0:int;y:0:double;}",
        slot_key(TYPEDEF_SLOT, "named_t"): "struct[4]{n:0:int;}",
        slot_key("variable", "wide"): "complex double",
        slot_key("variable", "narrow"): "complex float",
    }
    for version in (2, 3, 4, 5):
        for units in ([], ["-fdebug-types-section"]):
            library = tmp_path / f"lib{version}{len(units)}.so"
            subprocess.run(
                [compiler, f"-gdwarf-{version}", *units, "-shared", "-fPIC"]
                + [str(source), "-o", str(library)],
                check=True,
            )
            slots = run_dump(library, "elf").resolved_slot_types or {}
            found = {key: slots.get(key) for key in expected}
            assert found == expected, (version, units)


_SPELLED = """
typedef unsigned int id_t_;
typedef struct { int n; } pair_t;
extern id_t_ counter;
id_t_ take(pair_t *p, const id_t_ *q, long r);
"""


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF")
def test_a_header_dump_keeps_what_its_debug_information_resolves(
    tmp_path: Path,
) -> None:
    """At binary depth a dump with headers answers for a slot like one without,
    read live or from storage."""
    from abicheck.policy.depth_projection import project_pair_to_depth
    from abicheck.service import run_dump

    if shutil.which("gcc") is None or shutil.which("castxml") is None:
        pytest.skip("gcc and castxml needed")
    (tmp_path / "a.h").write_text(_SPELLED)
    (tmp_path / "a.c").write_text(
        '#include "a.h"\nid_t_ counter;\n'
        "id_t_ take(pair_t *p, const id_t_ *q, long r) { return p->n + *q + r; }\n"
    )
    library = tmp_path / "liba.so"
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", str(tmp_path / "a.c"), "-o", str(library)],
        check=True,
    )
    bare = run_dump(library, "elf")
    rich = run_dump(library, "elf", headers=[tmp_path / "a.h"], lang="c")
    stored = snapshot_from_dict(json.loads(snapshot_to_json(rich)))
    expected = {
        slot_key("return", "take"): "unsigned int",
        slot_key("param0", "take"): "pair_t*",
        slot_key("param1", "take"): "unsigned int const*",
        slot_key("param2", "take"): "long",
        slot_key("variable", "counter"): "unsigned int",
    }
    for side in (rich, stored):
        projected, other = project_pair_to_depth(side, bare, "binary")
        assert projected.resolved_slot_types == expected
        slots = other.resolved_slot_types or {}
        assert {key: slots.get(key) for key in expected} == expected


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("name", ["bool", "wchar_t", "char8_t", "char16_t", "char32_t"])
def test_a_c_header_can_declare_a_cxx_keyword(
    tmp_path: Path, name: str, backend: str
) -> None:
    """``typedef int bool;`` is C; the compiler says which type each name is."""
    from abicheck.dumper import dump
    from tests._elf_capability import freestanding_dso_driver

    if not shutil.which("clang") or not shutil.which(backend):
        pytest.skip(f"requires clang and {backend}")
    for index, target in enumerate(("int", "unsigned short")):
        header = tmp_path / f"api{index}.h"
        header.write_text(f"typedef {target} {name};\nvoid f({name} *p);\n")
        source = tmp_path / f"api{index}.c"
        source.write_text(
            f'#include "{header.name}"\nvoid f({name} *p) {{ *p = 1; }}\n'
            f"_Static_assert(__builtin_types_compatible_p({name}, {target}), {json.dumps(name)});\n"
        )
        library = tmp_path / f"libapi{index}.so"
        # Keep the Mach-O lane: its decorated _f must join the plain C slot f.
        driver = (
            ["clang"] if sys.platform == "darwin" else freestanding_dso_driver("clang")
        )
        subprocess.run(
            [
                *driver,
                "-std=c17",
                "-shared",
                "-fPIC",
                "-o",
                library,
                source,
            ],
            check=True,
        )
        snap = dump(
            library,
            [header],
            compiler="cc",
            gcc_options="-std=c17",
            header_backend=backend,
            lang="c",
        )
        slots = snap.resolved_slot_types or {}
        canonical = render(pointer(arithmetic(target) or leaf(target)))
        assert slots[slot_key(parameter_slot(0), "f")] == canonical
