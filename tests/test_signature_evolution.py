# SPDX-License-Identifier: Apache-2.0
"""Signature edits that were reported wrong, each over its whole class.

* An added overload whose defaults make a plain call ambiguous is an API break.
* Two parameters of one type that trade places are not a rename.
* A versioned namespace that stays beside the new one moves nothing.
* A function that was never exported keeps its name through a namespace alias,
  and has no symbol that a moved namespace renames.
* A function with C linkage that changes its namespace breaks only the source.
* A copy constructor's parameter is its own class, whatever namespace it is in.
* Arguments that keep their registers keep every built caller.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, compare
from abicheck.checker_policy import Verdict
from abicheck.compare.call_interface import (
    AxisStatus,
    assess_call_interface,
    call_signature_of,
)
from abicheck.compare.injected_class_parameter import names_own_class
from abicheck.compare.namespace_alias_reach import (
    moved_c_functions,
    reached_through_alias,
)
from abicheck.compare.namespace_move import (
    emit_namespace_move_batches,
    find_namespace_move_groups,
)
from abicheck.compare.namespace_shape_detectors import (
    detect_inline_namespace_version_bump,
)
from abicheck.compare.template_overloads import template_overload_changes
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    Visibility,
    source_name_table as keys,
)
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.call_interface import SYSV_AMD64
from abicheck.model.fact import Fact

_AMBIGUOUS = ChangeKind.OVERLOAD_AMBIGUITY_INTRODUCED

#: ``(parameter types, how many of the last ones have a default)``.
Shape = tuple[tuple[str, ...], int]
_SHAPES: list[Shape] = [
    (types, defaults)
    for count in range(4)
    for types in itertools.product(("int", "double"), repeat=count)
    for defaults in range(count + 1)
    if count < 3 or defaults
]
_PAIRS = [(a, b) for a, b in itertools.permutations(_SHAPES, 2) if a[0] != b[0]]


def _parameters(shape: Shape) -> list[Param]:
    types, defaults = shape
    first = len(types) - defaults
    return [
        Param(name=f"p{i}", type=t, default="0" if i >= first else None)
        for i, t in enumerate(types)
    ]


def _overload(shape: Shape) -> Function:
    letters = "".join({"int": "i", "double": "d"}[t] for t in shape[0]) or "v"
    return Function(
        name="lib::f",
        mangled=f"_ZN3lib1fE{letters}",
        return_type="void",
        params=_parameters(shape),
        visibility=Visibility.PUBLIC,
    )


def _snap(functions: list[Function], **fields: object) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so",
        version="1",
        from_headers=True,
        functions=functions,
        **fields,  # type: ignore[arg-type]
    )


def _breaks_a_plain_call(old: Shape, added: Shape) -> bool:
    before = [_overload(old)]
    result = compare(_snap(before), _snap([*before, _overload(added)]))
    return any(
        c.kind is _AMBIGUOUS and c.effective_verdict is Verdict.API_BREAK
        for c in result.changes
    )


def _calls(shape: Shape) -> list[str]:
    types, defaults = shape
    return [
        ", ".join(f"{t}()" for t in types[:count])
        for count in range(len(types) - defaults, len(types) + 1)
    ]


@pytest.mark.integration
def test_a_default_collision_is_what_the_compiler_rejects(tmp_path: Path) -> None:
    if shutil.which("g++") is None:
        pytest.skip("g++ not available")
    lines, owners = [], []
    for index, (old, added) in enumerate(_PAIRS):
        declared = " ".join(
            "void f("
            + ", ".join(p.type + (" = 0" if p.default else "") for p in _parameters(s))
            + ");"
            for s in (old, added)
        )
        for call in _calls(old):
            name = f"n{index}_{len(lines)}"
            lines.append(
                f"namespace {name} {{ {declared} void use() {{ f({call}); }} }}"
            )
            owners.append(index)
    text = tmp_path / "calls.cpp"
    text.write_text("\n".join(lines) + "\n")
    done = subprocess.run(
        ["g++", "-std=c++17", "-fsyntax-only", "-fmax-errors=0", str(text)],
        capture_output=True,
        text=True,
        check=False,
    )
    rejected = {
        owners[int(line) - 1]
        for line in re.findall(r"calls\.cpp:(\d+):\d+: error", done.stderr)
    }
    assert 0 < len(rejected) < len(_PAIRS)
    wrong = [
        pair
        for index, pair in enumerate(_PAIRS)
        if _breaks_a_plain_call(*pair) != (index in rejected)
    ]
    assert not wrong


def test_a_call_that_was_ambiguous_before_is_not_reported() -> None:
    before = [_overload((("int",), 0)), _overload((("int", "int"), 1))]
    after = [*before, _overload((("int", "double"), 1))]
    broken = [
        c
        for c in compare(_snap(before), _snap(after)).changes
        if c.kind is _AMBIGUOUS and c.effective_verdict is Verdict.API_BREAK
    ]
    assert not broken


@pytest.mark.parametrize("order", list(itertools.permutations("abc"))[1:])
def test_parameters_of_one_type_that_trade_places_break(order: tuple[str, ...]) -> None:
    def function(names: tuple[str, ...], exported: bool) -> Function:
        return Function(
            name="axpy",
            mangled="_Z4axpyfff",
            return_type="void",
            params=[Param(name=n, type="float") for n in names],
            visibility=Visibility.PUBLIC,
            binary_exported_fact=Fact.present(exported),
        )

    for exported, verdict in ((True, Verdict.BREAKING), (False, Verdict.API_BREAK)):
        result = compare(
            _snap([function(("a", "b", "c"), exported)]),
            _snap([function(order, exported)]),
        )
        assert result.verdict is verdict
        assert ChangeKind.PARAM_RENAMED not in {c.kind for c in result.changes}


def _versioned(
    version: str, exported: bool | None = None, result: str = "int"
) -> Function:
    fact = Fact.not_collected() if exported is None else Fact.present(exported)
    return Function(
        name="axpy",
        mangled=f"_ZN3lib{len(version)}{version}4axpyEi",
        return_type=result,
        params=[Param(name="n", type="int")],
        visibility=Visibility.PUBLIC,
        binary_exported_fact=fact,
    )


@pytest.mark.parametrize("old", ["v1", "_V1"])
@pytest.mark.parametrize("new", ["v2", "_V2"])
@pytest.mark.parametrize("kept", [False, True])
@pytest.mark.parametrize("exported", [None, False, True])
def test_a_version_bump_is_a_lost_name(
    old: str, new: str, kept: bool, exported: bool | None
) -> None:
    before = [_versioned(old, exported)]
    after = [_versioned(new, exported), *(before if kept else [])]
    found = detect_inline_namespace_version_bump(_snap(before), _snap(after))
    assert bool(found) is (not kept and exported is not False)


@pytest.mark.parametrize("exported", [None, False, True])
@pytest.mark.parametrize("inline", [False, True])
@pytest.mark.parametrize("alias", [None, "lib::v2", "lib::v3", "other::v2"])
@pytest.mark.parametrize("result", ["int", "long"])
def test_an_alias_keeps_only_an_unexported_function(
    exported: bool | None, inline: bool, alias: str | None, result: str
) -> None:
    rows = {keys.NAMESPACE_ALIAS + "lib::v1": alias} if alias else {}
    if alias and inline:
        rows[keys.INLINE_NAMESPACE + alias] = ""
    new = _snap([_versioned("v2", exported, result)], cxx_source_names=rows)
    old = _versioned("v1", exported)
    kept = (exported, inline, alias, result) == (False, True, "lib::v2", "int")
    assert reached_through_alias(old.mangled, old, new) is kept


def _template_table(*rows: tuple[str, list[str], str, str, bool]) -> dict[str, str]:
    """``(return type, parameters, attribute, qualifiers, constrained)`` each."""
    table = {
        keys.TEMPLATE_FUNCTION + "f": json.dumps([[r, p, q] for r, p, _, q, _ in rows])
    }
    heads = {}
    for _, parameters, attribute, qualifiers, constrained in rows:
        written = ", ".join(p.removesuffix("=") for p in parameters)
        head = f"({written})" + (f" {qualifiers}" if qualifiers else "")
        table[f"{keys.TEMPLATE_ATTRIBUTES}f{head}"] = attribute
        heads[head] = [[["type"], ["constrained"] if constrained else []]]
    table[keys.TEMPLATE_HEAD + "f"] = json.dumps(heads)
    return table


_BASE = ("void", ["type-param-0 *"], "", "", False)


@pytest.mark.parametrize(
    ("added", "ambiguous"),
    [
        (("void", ["type-param-0 *", "int="], "", "", False), True),
        (("void", ["type-param-0 *", "int"], "", "", False), False),
        (("void", ["type-param-0", "int="], "", "", False), False),
        (("void", ["type-param-0 *", "int="], "", "", True), False),
        (("void", ["type-param-0 *", "int="], "", "const", False), False),
        (("on<type-param-0>", ["type-param-0 *", "int="], "", "", False), False),
        (("void", ["type-param-0 *", "on<type-param-0>="], "", "", False), False),
    ],
)
def test_a_template_overload_that_nothing_else_rules_out(
    added: tuple[str, list[str], str, str, bool], ambiguous: bool
) -> None:
    old, new = _template_table(_BASE), _template_table(_BASE, added)
    found = [c.kind for c in template_overload_changes(old, new)]
    assert found == ([_AMBIGUOUS] if ambiguous else [])
    assert not list(template_overload_changes(new, old))


def test_a_template_attribute_needs_both_sides() -> None:
    plain = _template_table(_BASE)
    marked = _template_table((*_BASE[:2], "warn_unused_result", *_BASE[3:]))
    assert [c.kind for c in template_overload_changes(plain, marked)] == [
        ChangeKind.FUNC_CONTRACT_ATTRIBUTE_ADDED
    ]
    assert [c.kind for c in template_overload_changes(marked, plain)] == [
        ChangeKind.FUNC_CONTRACT_ATTRIBUTE_REMOVED
    ]
    # A snapshot of an earlier producer has no such row.
    bare = {
        k: v for k, v in plain.items() if not k.startswith(keys.TEMPLATE_ATTRIBUTES)
    }
    assert not list(template_overload_changes(bare, marked))


#: ``(declaration, the overload a new version adds, whether a call breaks)``.
_TEMPLATES = [
    ("template <class T> void f(T *);", "template <class T> void f(T *, int = 0);"),
    (
        "template <class T, int N> void f(T (&)[N]);",
        "template <class T, int N> void f(T (&)[N], long = 0);",
    ),
    (
        "template <class T, class = on<sizeof(T) == 4>> void f(T *);",
        "template <class T, class = on<sizeof(T) != 4>> void f(T *, int = 0);",
    ),
    (
        "template <class T> void f(T *, on<sizeof(T) == 4> * = nullptr);",
        "template <class T> void f(T *, on<sizeof(T) != 4> * = nullptr);",
    ),
    (
        "template <class T> on<sizeof(T) == 4> f(T *);",
        "template <class T> on<sizeof(T) != 4> f(T *, int = 0);",
    ),
    ("template <class T> void f(T *);", "template <class T> void f(T *, int);"),
]


@pytest.mark.integration
@pytest.mark.parametrize(("old", "added"), _TEMPLATES)
def test_a_template_collision_against_the_compiler(
    old: str, added: str, tmp_path: Path
) -> None:
    from abicheck.extract.headers.clang.source_names import source_name_entries

    if shutil.which("clang++") is None:
        pytest.skip("clang++ not available")
    head = (
        "template <bool B, class T = int> struct en {};\n"
        "template <class T> struct en<true, T> { using type = T; };\n"
        "template <bool B> using on = typename en<B>::type;\n"
    )

    def clang(name: str, *lines: str, dump: bool) -> subprocess.CompletedProcess[str]:
        text = tmp_path / f"{name}.cpp"
        text.write_text(head + "\n".join(lines) + "\n")
        dumping = ("-Xclang", "-ast-dump=json") if dump else ()
        return subprocess.run(
            ["clang++", "-std=c++17", "-fsyntax-only", *dumping, str(text)],
            capture_output=True,
            text=True,
            check=False,
        )

    tables = [
        {k: v for k, v, _ in source_name_entries(json.loads(done.stdout))}
        for done in (clang("old", old, dump=True), clang("new", old, added, dump=True))
    ]
    call = "int a[2]; void use() { f(a); }"
    assert not clang("before", old, call, dump=False).returncode
    rejected = bool(clang("after", old, added, call, dump=False).returncode)
    found = _AMBIGUOUS in {c.kind for c in template_overload_changes(*tables)}
    assert found is rejected


@pytest.mark.parametrize("exported", [None, False, True])
def test_only_a_symbol_can_be_renamed_with_its_namespace(exported: bool | None) -> None:
    def functions(version: str) -> dict[str, Function]:
        made = {}
        for leaf in ("axpy", "gemm"):
            function = _versioned(version, exported)
            function.mangled = function.mangled.replace("axpy", leaf)
            made[function.mangled] = function
        return made

    old, new = functions("v1"), functions("v2")
    groups = find_namespace_move_groups(set(old), set(new))
    assert groups
    assert bool(emit_namespace_move_batches(groups, old)) is (exported is not False)


@pytest.mark.parametrize("new_name", ["lib::v1::f", "lib::v2::f", "other::f"])
@pytest.mark.parametrize("alias", [None, "lib::v2"])
@pytest.mark.parametrize("inline", [False, True])
def test_a_moved_c_function_breaks_only_the_source(
    new_name: str, alias: str | None, inline: bool
) -> None:
    function = Function(name="f", mangled="f", return_type="int", is_extern_c=True)
    rows = {keys.C_FUNCTION + new_name: ""}
    if alias:
        rows[keys.NAMESPACE_ALIAS + "lib::v1"] = alias
        if inline:
            rows[keys.INLINE_NAMESPACE + alias] = ""
    old = _snap([function], cxx_source_names={keys.C_FUNCTION + "lib::v1::f": ""})
    found = [
        c.effective_verdict
        for c in moved_c_functions(old, _snap([function], cxx_source_names=rows))
    ]
    if new_name == "lib::v1::f":
        assert not found
    elif new_name == "lib::v2::f" and alias and inline:
        assert found == [Verdict.COMPATIBLE]
    else:
        assert found == [Verdict.API_BREAK]
    # A side that does not say where its C functions are proves no move.
    assert not list(moved_c_functions(old, _snap([function], cxx_source_names={})))


@pytest.mark.parametrize(
    ("key", "old", "new", "own"),
    [
        ("n::C(const C&)", "const n::v1::C&", "const n::v2::C&", True),
        ("n::C(C&&)", "n::v1::C&&", "n::v2::C&&", True),
        ("n::C(const C&)", "const n::v1::C&", "const m::v2::C&", False),
        ("n::C(const D&)", "const n::v1::D&", "const n::v2::D&", False),
        ("n::C(int)", "int", "long", False),
    ],
)
def test_a_copy_constructor_names_its_own_class(
    key: str, old: str, new: str, own: bool
) -> None:
    assert names_own_class(f"__abicheck_ctor__{key}", (old,), (new,)) is own
    assert not names_own_class("_ZN1n1CC1ERKS0_", (old,), (new,))


_SCALARS = {
    "long": AbiFundamental(encoding=FundamentalEncoding.SIGNED, size=8, align=8),
    "float": AbiFundamental(encoding=FundamentalEncoding.FLOAT, size=4, align=4),
    "double": AbiFundamental(encoding=FundamentalEncoding.FLOAT, size=8, align=8),
}


@pytest.mark.integration
def test_a_reordering_keeps_a_built_call_that_keeps_its_registers(
    tmp_path: Path,
) -> None:
    """Every order of four arguments, called through the old order's type."""
    if shutil.which("g++") is None:
        pytest.skip("g++ not available")
    arguments = (("a", "long"), ("b", "float"), ("c", "long"), ("d", "double"))
    orders = list(itertools.permutations(arguments))
    lines = ["#include <cstdio>"]
    for index, order in enumerate(orders):
        parameters = ", ".join(f"{t} {n}" for n, t in order)
        lines.append(
            f'extern "C" __attribute__((noinline)) int f{index}({parameters}) '
            "{ return a == 1 && b == 2 && c == 3 && d == 4; }"
        )
    calls = " ".join(
        f'std::printf("%d", ((int (*)(long, float, long, double))(void *)f{i})'
        "(1, 2, 3, 4));"
        for i in range(len(orders))
    )
    text = tmp_path / "calls.cpp"
    text.write_text("\n".join([*lines, f"int main() {{ {calls} }}"]) + "\n")
    program = tmp_path / "calls"
    subprocess.run(["g++", "-w", "-O0", str(text), "-o", str(program)], check=True)
    ran = subprocess.run([str(program)], capture_output=True, text=True, check=True)

    def signature(order: tuple[tuple[str, str], ...]):  # type: ignore[no-untyped-def]
        function = Function(
            name="f",
            mangled="f",
            return_type="void",
            params=[
                Param(name=n, type=t, type_abi_fact=Fact.present(_SCALARS[t]))
                for n, t in order
            ],
            is_extern_c=True,
            is_variadic=False,
            contract_attributes=[],
        )
        return call_signature_of(function, linkage_reliable=True)

    old = signature(arguments)
    kept = "".join(
        str(
            int(
                assess_call_interface(old, signature(order), SYSV_AMD64).status
                is AxisStatus.PRESERVED
            )
        )
        for order in orders
    )
    assert kept == ran.stdout
    assert "0" in kept and kept.count("1") > 1
