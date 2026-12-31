# SPDX-License-Identifier: Apache-2.0
"""An ``asm("...")`` label decides which symbol a C declaration calls.

Oracle for the integration cases: a client built against the old header and
library, run with each library. It either prints the same, prints another
function's answer, or no longer binds. The compared answer must agree in every
evidence lane.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from abicheck.compare.linkage_names import diff_linkage_names
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import AbiSnapshot, Fact, Function, Param
from tests import _lane_compare as lanes

CLIENT = '#include "lib.h"\n#include <stdio.h>\nint main(void){printf("%d\\n",f(3));}'


def _linker_labels(header: str) -> str:
    # asm names are literal. The implementation defines ordinary C names,
    # which Darwin decorates with one underscore.
    return (
        header.replace('__asm__("', '__asm__("_')
        if sys.platform == "darwin"
        else header
    )


#: name: (old header, new header, old source, new source, client agrees, verdict)
CALLS = {
    "same_label": (
        'int f(int) __asm__("f_impl");',
        'int f(int) __asm__("f_impl");',
        "int f_impl(int a){return a;}",
        "int f_impl(int a){return a;}",
        "same",
        {"NO_CHANGE"},
    ),
    "label_equals_name": (
        "int f(int);",
        'int f(int) __asm__("f");',
        "int f(int a){return a;}",
        "int f(int a){return a;}",
        "same",
        {"NO_CHANGE"},
    ),
    "redirected_old_symbol_kept": (
        "int f(int);",
        'int f(int) __asm__("f_v2");',
        "int f(int a){return a;}",
        "int f(int a){return a;} int f_v2(int a){return a+1;}",
        "same",
        {"COMPATIBLE"},
    ),
    "redirected_old_symbol_gone": (
        "int f(int);",
        'int f(int) __asm__("f_v2");',
        "int f(int a){return a;}",
        "int f_v2(int a){return a;}",
        "unresolved",
        {"BREAKING"},
    ),
    "label_removed_symbol_gone": (
        'int f(int) __asm__("f_v1");',
        "int f(int);",
        "int f_v1(int a){return a;}",
        "int f(int a){return a;}",
        "unresolved",
        {"BREAKING"},
    ),
    "labels_swapped": (
        'int f(int) __asm__("sa"); int g(int) __asm__("sb");',
        'int f(int) __asm__("sb"); int g(int) __asm__("sa");',
        "int sa(int a){return 1;} int sb(int a){return 2;}",
        "int sb(int a){return 1;} int sa(int a){return 2;}",
        "other",
        {"BREAKING"},
    ),
}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Path, Path]]:
    root = tmp_path_factory.mktemp("asm")
    sides = {}
    for name, (old_h, new_h, old_c, new_c, _agrees, _verdict) in CALLS.items():
        # The unit does not see the header: a label would rename its definition.
        # DWARF then names the symbol; the header lanes read the label.
        sides[name] = (
            lanes.build_side(root / name / "old", _linker_labels(old_h), old_c),
            lanes.build_side(root / name / "new", _linker_labels(new_h), new_c),
        )
    return sides


@pytest.mark.parametrize("name", CALLS)
@pytest.mark.integration
def test_client_oracle(built, name: str, tmp_path: Path) -> None:
    before, after = lanes.client_output(built[name], CLIENT, tmp_path)
    expected = {"same": before, "unresolved": "unresolved"}.get(CALLS[name][4])
    if expected is None:
        assert after not in {before, "unresolved"}
    else:
        assert after == expected


@pytest.mark.parametrize("lane", lanes.HEADER_LANES)
@pytest.mark.parametrize("name", CALLS)
@pytest.mark.integration
def test_verdict_follows_the_client(built, name: str, lane: str) -> None:
    result = lanes.compare_sides(*built[name], lane)
    assert result.verdict in CALLS[name][5], result
    assert "func_language_linkage_changed" not in result.kinds
    assert ("symbol_rebound" in result.kinds) == (name == "labels_swapped")
    if name == "labels_swapped":
        assert {s for k, s, _v in result.changes if k == "symbol_rebound"} == {
            "sa",
            "sb",
        }


#: Edits where the definition is written under the label, so DWARF has it too.
#: name: (old header, new header, definition, cxx, verdict, kind)
LABELLED = {
    "signature_behind_a_label": (
        'int f(int) __asm__("f_impl");',
        'int f(long long) __asm__("f_impl");',
        ("int f(int a){return a;}", "int f(long long a){return a;}"),
        "BREAKING",
        "func_params_changed",
    ),
    "return_behind_a_label": (
        'int f(int) __asm__("f_impl");',
        'long long f(int) __asm__("f_impl");',
        ("int f(int a){return a;}", "long long f(int a){return a;}"),
        "BREAKING",
        "func_return_changed",
    ),
    "symbol_gone": (
        "int f(int);",
        'int f(int) __asm__("f64");',
        ("int f(int a){return a;}", "int f(int a){return a;}"),
        "BREAKING",
        "func_removed",
    ),
    "labels_swapped": (
        'int f(int) __asm__("sa"); int g(int) __asm__("sb");',
        'int f(int) __asm__("sb"); int g(int) __asm__("sa");',
        ("int f(int a){return 1;} int g(int a){return 2;}",) * 2,
        "BREAKING",
        "symbol_rebound",
    ),
    "variable_symbol_gone": (
        "extern int v;",
        'extern int v __asm__("v2");',
        ("int v = 3;", "int v = 3;"),
        "BREAKING",
        "var_removed",
    ),
}


@pytest.mark.parametrize("lane", lanes.LANES)
@pytest.mark.parametrize("cxx", [False, True], ids=["c", "extern_c"])
@pytest.mark.parametrize("name", LABELLED)
@pytest.mark.integration
def test_labelled_definition_in_every_lane(
    name: str, cxx: bool, lane: str, tmp_path: Path
) -> None:
    old_h, new_h, bodies, verdict, kind = LABELLED[name]
    sides = []
    for side, header, body in zip(("old", "new"), (old_h, new_h), bodies, strict=True):
        header = _linker_labels(header)
        if cxx:
            header = f'extern "C" {{ {header} }}'
        source = f'#include "lib.h"\n{body}'
        sides.append(lanes.build_side(tmp_path / side, header, source, cxx=cxx))
    result = lanes.compare_sides(*sides, lane, cxx=cxx)
    assert result.verdict == verdict, result
    assert kind in result.kinds, result


@pytest.mark.parametrize("lane", lanes.HEADER_LANES)
@pytest.mark.integration
def test_c_name_removed_from_a_kept_symbol_is_a_source_break(
    lane: str, tmp_path: Path
) -> None:
    body = "int impl1(int a){return a;}"
    old = lanes.build_side(
        tmp_path / "o", _linker_labels('int get(int) __asm__("impl1");'), body
    )
    new = lanes.build_side(
        tmp_path / "n", _linker_labels('int fetch(int) __asm__("impl1");'), body
    )
    result = lanes.compare_sides(old, new, lane)
    assert result.verdict == "API_BREAK", result
    assert ("func_removed", "impl1", "api_break") in result.changes


# --- the detector alone -------------------------------------------------------


def _side(
    bindings: dict[str, str], exports: set[str] | None = None, *, extern_c: bool = True
) -> AbiSnapshot:
    names = set(bindings.values()) if exports is None else exports
    return AbiSnapshot(
        library="l.so",
        version="1",
        functions=[
            Function(
                name=name,
                mangled=symbol,
                return_type="int",
                params=[Param(name="x", type="int")],
                is_extern_c=extern_c,
                source_header="lib.h",
                in_public_contract_fact=Fact.present(True),
                declared_in_headers_fact=Fact.present(True),
                binary_exported_fact=Fact.present(symbol in names),
            )
            for name, symbol in bindings.items()
        ],
        elf=ElfMetadata(symbols=[ElfSymbol(name=n) for n in sorted(names)]),
    )


def _found(old: AbiSnapshot, new: AbiSnapshot) -> set[tuple[str, str]]:
    return {(c.kind.value, c.symbol) for c in diff_linkage_names(old, new)}


@pytest.mark.parametrize(
    ("old", "new", "new_exports", "expected"),
    [
        ({"f": "f"}, {"f": "f"}, None, set()),
        ({"f": "f"}, {"f": "g"}, None, {("func_removed", "f"), ("func_added", "g")}),
        ({"f": "f"}, {"f": "g"}, {"f", "g"}, {("func_added", "g")}),
        # A rotation of three: every retained symbol has another owner.
        (
            {"a": "x", "b": "y", "c": "z"},
            {"a": "y", "b": "z", "c": "x"},
            None,
            {("symbol_rebound", s) for s in "xyz"},
        ),
        # The new owner had a symbol of its own before.
        (
            {"a": "x", "b": "y"},
            {"b": "x", "a": "w"},
            None,
            {("symbol_rebound", "x")},  # the function differ adds "w",
        ),
        # A second name for the symbol takes nothing from the first.
        ({"a": "x"}, {"a": "x"}, {"x", "y"}, set()),
        ({"a": "x"}, {"b": "x"}, None, {("func_removed", "x")}),
    ],
)
def test_which_symbols_changed_hands(old, new, new_exports, expected) -> None:
    assert _found(_side(old), _side(new, new_exports)) == expected


def test_an_unread_export_table_proves_nothing() -> None:
    old, new = _side({"f": "f"}), _side({"f": "g"})
    new.elf = None
    assert _found(old, new) == set()


def test_cxx_symbols_are_left_to_the_function_differ() -> None:
    old = _side({"f": "_Z1fi"}, extern_c=False)
    new = _side({"f": "_Z1fl"}, extern_c=False)
    assert _found(old, new) == set()
