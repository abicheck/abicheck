# SPDX-License-Identifier: Apache-2.0
"""A typedef of an atomic type, read without the word ``_Atomic``."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.atomic_typedefs import AtomicTypedefs
from abicheck.dumper import dump
from abicheck.model import AbiSnapshot
from abicheck.model.atomic_spelling import with_typedefs_expanded
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.debug_vocabulary import ATOMIC, vocabulary_gaps

_SOURCE = """
typedef {t} Base; typedef _Atomic Base A; typedef const A CA; typedef A AA;
typedef _Atomic({t} *) P;
struct S {{ A a; P p; }};
A var;
int f(A *a, P *p) {{ return 0; }}
int g(CA *a, AA b) {{ return 0; }}
void h(struct S *s) {{}}
"""


def _snap(**typedefs: str) -> AbiSnapshot:
    return AbiSnapshot(library="l", version="1", typedefs=typedefs)


@pytest.mark.parametrize(
    ("typedefs", "spelling", "plain"),
    [
        ({"A": "_Atomic int"}, "A *", "int *"),
        ({"A": "_Atomic(int *)"}, "const A *", "int * const *"),
        ({"A": "const B", "B": "_Atomic(int *)"}, "A *", "int * const *"),
        ({"A": "_Atomic(int *)"}, "const volatile A", "int * const volatile"),
        ({"A": "const B", "B": "_Atomic C", "C": "short"}, "A", "const short"),
        ({"A": "const B", "B": "_Atomic int"}, "const A *", "const int *"),
        ({"A": "_Atomic int"}, "ns::A *", "ns::A *"),
        ({"A": "_Atomic int"}, "AB *", "AB *"),
        ({"A": "_Atomic int *"}, "A", "A"),  # a pointer to an atomic
        ({"A": "B", "B": "int"}, "A", "A"),
        ({"A": "A"}, "A", "A"),
    ],
)
def test_a_spelling_without_atomics(
    typedefs: dict[str, str], spelling: str, plain: str
) -> None:
    (atomics,) = AtomicTypedefs.of(_snap(**typedefs))
    assert atomics.respell(spelling) == plain


def test_each_side_says_what_its_own_typedef_is() -> None:
    old, new = AtomicTypedefs.of(_snap(A="int"), _snap(A="_Atomic unsigned"))
    assert (old.respell("A"), new.respell("A")) == ("int", "unsigned")
    old, new = AtomicTypedefs.of(_snap(), _snap(A="_Atomic unsigned"))
    assert old.respell("A") == "unsigned"


def _dump(home: Path, compiler: str, version: int, spelled: str) -> AbiSnapshot:
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} is not installed")
    source, library = home / "a.c", home / f"lib{version}{spelled[0]}.so"
    source.write_text(_SOURCE.format(t=spelled))
    from tests._elf_capability import freestanding_dso_driver

    driver = (
        freestanding_dso_driver(compiler)
        if compiler == "clang" or sys.platform == "darwin"
        else [compiler]
    )
    command = [*driver, f"-gdwarf-{version}", "-shared", "-fPIC", source]
    subprocess.run([*command, "-o", library], check=True)
    return dump(library, [], [], "1", "c")


@pytest.mark.parametrize("words", [("const ",), ("const ", "volatile ")])
def test_a_long_run_of_qualifiers_is_read_once(words: tuple[str, ...]) -> None:
    """Quadratic work would take minutes here."""
    text = "".join(words) * 50_000 + "int"
    assert with_typedefs_expanded(text, {"A": "int"}).endswith("int")


@pytest.mark.parametrize(
    ("before", "after"),
    [("int", "_Atomic long"), ("_Atomic(int *)", "long *"), ("int", "_Atomic(int *)")],
)
@pytest.mark.parametrize("swapped", [False, True])
def test_a_typedef_both_sides_have_keeps_its_own_change(
    before: str, after: str, swapped: bool
) -> None:
    sides = []
    for target in (before, after):
        snap = _snap(A=target)
        if "_Atomic" not in target:
            snap.dump_provenance = {"debug_vocabulary_gaps": [ATOMIC]}
        sides.append(snap)
    old, new = reversed(sides) if swapped else sides
    assert vocabulary_gaps(old) != vocabulary_gaps(new)
    kinds = [c.kind for c in compare(old, new).changes]
    assert kinds == [ChangeKind.TYPEDEF_BASE_CHANGED]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["gcc", "clang"])
@pytest.mark.parametrize("versions", [(4, 5), (5, 4), (3, 5)])
def test_a_dwarf_version_is_not_an_edit_of_an_atomic_typedef(
    tmp_path: Path, compiler: str, versions: tuple[int, int]
) -> None:
    old, new = (_dump(tmp_path, compiler, v, "int") for v in versions)
    assert compare(old, new).changes == []
    edited = _dump(tmp_path, compiler, versions[1], "unsigned")
    assert {c.symbol for c in compare(old, edited).changes} >= {"f", "S"}


def _with_gap(snap: AbiSnapshot) -> AbiSnapshot:
    snap.dump_provenance = {"debug_vocabulary_gaps": ["atomic-typedefs"]}
    return snap


@pytest.mark.parametrize("lost", [("A",), ("A", "B"), ("C", "A", "B")])
def test_a_typedef_the_debug_info_lost_is_not_removed(lost: tuple[str, ...]) -> None:
    full = {"C": "B", "B": "_Atomic A", "A": "short", "other": "int"}
    old, new = _snap(**full), _snap(**{k: v for k, v in full.items() if k not in lost})
    assert compare(old, new).changes
    assert not compare(old, _with_gap(new)).changes
    # The gap covers typedefs of atomic types, and only a missing one.
    other = _with_gap(_snap(**{k: v for k, v in full.items() if k != "other"}))
    assert [c.symbol for c in compare(old, other).changes] == ["other"]


@pytest.mark.integration
def test_type_units_do_not_edit_an_atomic_typedef(tmp_path: Path) -> None:
    if shutil.which("gcc") is None:
        pytest.skip("gcc is not installed")
    source = tmp_path / "a.c"
    snaps = {}
    for name, spelled, switch in (
        ("plain", "int", "-g"),
        ("units", "int", "-fdebug-types-section"),
        ("edited", "unsigned", "-fdebug-types-section"),
    ):
        library = tmp_path / f"lib{name}.so"
        code = _SOURCE.format(t=spelled)
        driver = ["gcc"]
        if sys.platform == "darwin":
            # Apple gcc is Clang. Its C frontend accepts the switch but does
            # not emit type units. Keep the same C linkage and atomic fields.
            from tests._elf_capability import freestanding_dso_driver

            driver = [
                *freestanding_dso_driver(),
                "-x",
                "c++",
                "-fstandalone-debug",
                "-fno-eliminate-unused-debug-types",
            ]
            code = 'extern "C" {\n' + code + "}\n"
        source.write_text(code)
        command = [*driver, "-gdwarf-5", switch, "-shared", "-fPIC", source]
        subprocess.run([*command, "-o", library], check=True)
        if sys.platform == "darwin":
            from elftools.elf.elffile import ELFFile

            with library.open("rb") as stream:
                units = ELFFile(stream).get_dwarf_info().iter_CUs()
                assert any(u["unit_type"] == "DW_UT_type" for u in units) == (
                    name != "plain"
                )
        snaps[name] = dump(library, [], [], "1", "c")
    assert compare(snaps["plain"], snaps["units"]).changes == []
    assert compare(snaps["units"], snaps["plain"]).changes == []
    assert compare(snaps["plain"], snaps["edited"]).changes
