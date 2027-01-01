# SPDX-License-Identifier: Apache-2.0
"""A definition every consumer compiles for itself cannot break a built one.

Each header below holds many independent declarations, so one comparison checks
a whole class of edits. The expected answers follow from the language and the
symbol tables alone: a client built against the old header carries its own copy
of an unexported definition, so only a rebuild can notice an edit; an exported
definition of the same shape is a symbol the client binds to.
"""

from __future__ import annotations

import shutil
import sys

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import Verdict
from abicheck.model.change_catalog.assembled import REGISTRY
from abiforge.run.single_factors import inspect, run

pytestmark = pytest.mark.integration

BACKENDS = pytest.mark.parametrize("backend", ["clang", "castxml"])


def _build(tmp_path, backend, name, header, impl, *, std="c++17"):
    if not all(shutil.which(tool) for tool in ("clang++", "g++", backend)):
        pytest.skip("requires the selected C++ header toolchain")
    from tests._elf_capability import freestanding_dso_driver

    # The register and symbol oracles below use the Linux calling convention.
    # The template-default control needs the host standard library.
    driver = (
        ["g++"] if "#include <type_traits>" in header else freestanding_dso_driver()
    )
    if sys.platform == "darwin" and driver == ["g++"]:
        driver.append("-Wl,-install_name,@rpath/libprobe.so")
    path = tmp_path / name
    path.mkdir()
    (path / "api.hpp").write_text(f'extern "C" int anchor();\n{header}')
    library = path / "libprobe.so"
    source = f'#include "api.hpp"\n{impl}\nint anchor() {{ return 0; }}\n'
    run(
        [*driver, f"-std={std}", "-shared", "-fPIC", "-x", "c++", "-", "-o", library],
        path,
        source,
    )
    # Match the header data model and calling convention to the DSO. On
    # Windows the default drivers use LLP64 and Win64 even for an ELF input.
    target = [flag for flag in driver if flag.startswith("--target=")]
    return inspect(
        library,
        path / "api.hpp",
        backend,
        [f"-std={std}", *target],
        castxml_compiler=driver[0] if target else None,
    )


def _compare(tmp_path, backend, old, new, *, impl=("", ""), std="c++17"):
    sides = (
        _build(tmp_path, backend, side, header, code, std=std)
        for side, header, code in zip(("old", "new"), (old, new), impl, strict=True)
    )
    return compare(*sides)


def _verdict(change):
    return (
        change.effective_verdict or REGISTRY.entries[change.kind.value].default_verdict
    )


def _findings(result):
    """``(kind, symbol, verdict)`` of every finding that is not an addition."""
    return {
        (change.kind.value, change.symbol, _verdict(change))
        for change in result.changes
        if _verdict(change) is not Verdict.COMPATIBLE
    }


def _by_name(result, names):
    """The non-compatible kinds and the worst verdict of each entity in *names*."""
    order = [Verdict.COMPATIBLE_WITH_RISK, Verdict.API_BREAK, Verdict.BREAKING]
    answers = {}
    for kind, symbol, verdict in _findings(result):
        matched = [name for name in names if name in symbol]
        assert len(matched) <= 1, (symbol, matched)
        for name in matched:
            worst, kinds = answers.get(name, (verdict, set()))
            answers[name] = (max(worst, verdict, key=order.index), kinds | {kind})
    return answers


#: One value per name, spelled two ways. Oracle: ``static_assert`` below.
_VALUES = [
    ("int", "v_shift", "16", "1 << 4"),
    ("int", "v_paren", "(16)", "16"),
    ("long", "v_suffix", "1000000", "1000000LL"),
    ("unsigned", "v_mask", "240", "255u & ~15u"),
    ("unsigned long long", "v_max", "~0ull", "18446744073709551615ull"),
    ("long long", "v_negative", "-1", "0 - 1"),
    ("bool", "v_bool", "1", "true"),
    ("char", "v_char", "'A'", "char(65)"),
    ("Color", "v_enum", "Color::green", "static_cast<Color>(1)"),
    ("int", "v_call", "4", "twice(2)"),
    ("Alias", "v_alias", "8", "4 * 2"),
]
_PRELUDE = (
    "enum class Color { red, green }; using Alias = int;\n"
    "constexpr int twice(int x) { return x * 2; }\n"
)


@BACKENDS
def test_equal_values_are_silent_and_changed_values_are_not(tmp_path, backend):
    def header(column):
        return _PRELUDE + "".join(
            f"constexpr {type_} {name} = {spelled};\n"
            f"struct in_{name} {{ static constexpr {type_} m_{name} = {spelled}; }};\n"
            for type_, name, *values in _VALUES
            for spelled in (values[column],)
        )

    proof = "".join(
        f"static_assert({type_}({a}) == {type_}({b}));\n"
        for type_, _, a, b in _VALUES
        if " " not in type_
    )
    result = _compare(tmp_path, backend, header(0), header(1), impl=(proof, proof))
    assert _findings(result) == set()


@BACKENDS
def test_a_constant_that_names_a_changed_one_changes(tmp_path, backend):
    """The text of ``derived`` is equal on both sides; its value is not."""
    template = (
        "namespace detail {{ constexpr int step(int x) {{ return x + {0}; }}\n"
        "constexpr int seed = {0}; }}\n"
        "constexpr int by_call = detail::step(1);\n"
        "constexpr int by_name = detail::seed * 2;\n"
        "constexpr int same = detail::seed - detail::seed;\n"
        "int runtime(); const int unknown = runtime();\n"
        "class Hidden {{ static constexpr int secret = {0}; }};\n"
    )
    result = _compare(tmp_path, backend, template.format(1), template.format(3))
    names = {"by_call", "by_name", "same", "unknown", "secret"}
    assert _by_name(result, names) == {
        "by_call": (Verdict.API_BREAK, {"constant_changed"}),
        "by_name": (Verdict.API_BREAK, {"constant_changed"}),
    }


#: ``name -> (old, new)``: each definition is emitted in the client.
_HEADER_ONLY_EDITS = {
    "k_retyped": (
        "constexpr int k_retyped = 1;",
        "constexpr long k_retyped = 1;",
    ),
    "k_text": (
        'static const char k_text[] = "1.9";',
        'static const char k_text[] = "1.10";',
    ),
    "f_unconst": (
        "struct A { int f_unconst() const { return 1; } };",
        "struct A { int f_unconst() { return 1; } };",
    ),
    "f_unstatic": (
        "struct B { static int f_unstatic() { return 1; } };",
        "struct B { int f_unstatic() { return 1; } };",
    ),
    "f_reference": (
        "struct C { int f_reference() { return 1; } };",
        "struct C { int f_reference() && { return 1; } };",
    ),
    "f_returned": (
        "inline int f_returned(int x) { return x; }",
        "inline double f_returned(int x) { return x; }",
    ),
    "f_static_returned": (
        "namespace n { static inline int f_static_returned(int x) { return x; } }",
        "namespace n { inline long f_static_returned(int x) { return x; } }",
    ),
}


@BACKENDS
def test_an_edit_of_a_header_only_definition_breaks_a_rebuild_only(tmp_path, backend):
    old, new = (
        "\n".join(edit[side] for edit in _HEADER_ONLY_EDITS.values()) for side in (0, 1)
    )
    answers = _by_name(_compare(tmp_path, backend, old, new), _HEADER_ONLY_EDITS)
    assert {name: verdict for name, (verdict, _) in answers.items()} == dict.fromkeys(
        _HEADER_ONLY_EDITS, Verdict.API_BREAK
    )


@BACKENDS
def test_the_same_edits_of_exported_definitions_break_a_built_client(tmp_path, backend):
    old = """
    struct A { int f_unconst() const; static int f_unstatic(); };
    int f_returned(int);
    extern const int k_retyped;
    static inline int f_withdrawn(int x) { return x; }
    int f_became_static(int);
    """
    new = """
    struct A { int f_unconst(); int f_unstatic(); };
    double f_returned(int);
    extern const long k_retyped;
    int f_withdrawn(int);
    static inline int f_became_static(int x) { return x; }
    """
    impl = (
        "int A::f_unconst() const { return 1; } int A::f_unstatic() { return 1; }"
        "int f_returned(int) { return 1; } const int k_retyped = 1;"
        "int f_became_static(int x) { return x; }",
        "int A::f_unconst() { return 1; } int A::f_unstatic() { return 1; }"
        "double f_returned(int) { return 1; } const long k_retyped = 1;"
        "int f_withdrawn(int x) { return x; }",
    )
    names = {
        "f_unconst",
        "f_unstatic",
        "f_returned",
        "k_retyped",
        "f_became_static",
        "f_withdrawn",
    }
    answers = _by_name(_compare(tmp_path, backend, old, new, impl=impl), names)
    # A private copy that became an exported function takes nothing away.
    assert answers.pop("f_withdrawn", None) is None
    assert {name: verdict for name, (verdict, _) in answers.items()} == dict.fromkeys(
        names - {"f_withdrawn"}, Verdict.BREAKING
    )


@BACKENDS
def test_linkage_of_a_header_only_definition_is_not_an_edit(tmp_path, backend):
    declarations = [
        "{} int plain(int x) {{ return x; }}",
        "namespace a {{ {} int f(int x) {{ return x; }} }}",
        "namespace a {{ {} int f(double x) {{ return 1; }} }}",
        "namespace b {{ {} int f(int x) {{ return x; }} }}",
    ]
    for index, pair in enumerate(
        [
            ("static inline", "inline"),
            ("inline", "static inline"),
            ("static", "constexpr"),
        ]
    ):
        path = tmp_path / str(index)
        path.mkdir()
        old, new = ("\n".join(d.format(s) for d in declarations) for s in pair)
        assert _findings(_compare(path, backend, old, new)) == set(), pair


@BACKENDS
def test_same_named_statics_of_two_namespaces_stay_apart(tmp_path, backend):
    """Neither has a symbol in CastXML's output, so both used one key."""
    header = "namespace {} {{ static inline {} f(int x) {{ return x; }} }}\n"
    old = header.format("a", "int") + header.format("b", "int")
    new = header.format("a", "int") + header.format("b", "long")
    findings = _findings(_compare(tmp_path, backend, old, new))
    assert [(kind, verdict) for kind, _, verdict in findings] == [
        ("func_return_changed", Verdict.API_BREAK)
    ]


#: ``name -> (old specifier, new specifier, the only finding)``.
_SPECIFIERS = {
    "to_consteval": ("constexpr", "consteval", "func_became_consteval"),
    "inline_to_consteval": ("inline", "consteval", "func_became_consteval"),
    "to_plain": ("constexpr", "inline", "func_constexpr_removed"),
    "immediate_to_plain": ("consteval", "inline", "func_constexpr_removed"),
    "relaxed": ("consteval", "constexpr", None),
    "gained": ("inline", "constexpr", None),
    "kept": ("consteval", "consteval", None),
}
_SHAPES = {
    "free": "{spec} int {name}_free(int x) {{ return x; }}",
    "template": "template <class T> {spec} T {name}_template(T x) {{ return x; }}",
    "member": "struct S_{name} {{ {spec} int {name}_member(int x) const {{ return x; }} }};",
    "pattern": "template <class T> struct P_{name} {{ {spec} T {name}_pattern(T x) const"
    " {{ return x; }} }};",
}


@BACKENDS
@pytest.mark.parametrize("shape", _SHAPES)
def test_constant_evaluation_specifiers(tmp_path, backend, shape):
    def header(side):
        return "\n".join(
            _SHAPES[shape].format(spec=row[side], name=f"q{index}_{name}")
            for index, (name, row) in enumerate(_SPECIFIERS.items())
        )

    names = {
        f"q{index}_{name}": row[2]
        for index, (name, row) in enumerate(_SPECIFIERS.items())
    }
    result = _compare(tmp_path, backend, header(0), header(1), std="c++20")
    assert _by_name(result, names) == {
        name: (Verdict.API_BREAK, {kind}) for name, kind in names.items() if kind
    }
    assert {kind for kind, _, _ in _findings(result)} == {
        "func_became_consteval",
        "func_constexpr_removed",
    }


@BACKENDS
def test_a_template_default_is_its_value_not_its_spelling(tmp_path, backend):
    prelude = (
        "#include <type_traits>\nusing Alias = int; constexpr int eight = 8;\n"
        "constexpr int nine = 9;\n"
    )
    row = (
        "template <int N = {}> struct s_product {{}};\n"
        "template <int N = {}> int s_named() {{ return N; }}\n"
        "template <bool B = {}> struct s_bool {{}};\n"
        "template <class T = {}> struct s_alias {{}};\n"
        "template <class T, class = {}> T s_trait(T x) {{ return x; }}\n"
    )
    trait = "std::enable_if_t<std::is_integral_v<T>>"
    member = "typename std::enable_if<std::is_{}<T>::value>::type"
    old = prelude + row.format("8", "8", "true", "int", trait)
    same = prelude + row.format(
        "4 * 2", "eight", "1", "Alias", member.format("integral")
    )
    other = prelude + row.format("4 * 3", "nine", "0", "long", member.format("signed"))
    (tmp_path / "same").mkdir()
    (tmp_path / "other").mkdir()
    assert _findings(_compare(tmp_path / "same", backend, old, same)) == set()
    names = {"s_product", "s_named", "s_bool", "s_alias", "s_trait"}
    assert _by_name(_compare(tmp_path / "other", backend, old, other), names) == {
        name: (Verdict.API_BREAK, {"template_param_default_changed"}) for name in names
    }


_FORMS = {
    "macro": "#define {name} {value}\n",
    "enumerator": "enum {{ {name} = {value} }};\n",
    "constant": "constexpr int {name} = {value};\n",
}


@BACKENDS
def test_a_constant_that_changes_form_is_one_finding(tmp_path, backend):
    moves = [(a, b) for a in _FORMS for b in _FORMS if a != b]
    old = new = ""
    expected = {}
    for before, after in moves:
        for value, verdict in (
            (5, Verdict.COMPATIBLE_WITH_RISK),
            (6, Verdict.API_BREAK),
        ):
            name = f"{before.upper()}_TO_{after.upper()}_{value}_END"
            old += _FORMS[before].format(name=name, value=5)
            new += _FORMS[after].format(name=name, value=value)
            # A renumbered enumerator is a break, whatever declares it now.
            renumbered = before == "enumerator" and value != 5
            expected[name] = Verdict.BREAKING if renumbered else verdict
    old += "#define GONE_END 5\n"
    findings = _findings(_compare(tmp_path, backend, old, new))
    expected["GONE_END"] = Verdict.API_BREAK
    assert {symbol: verdict for _, symbol, verdict in findings} == expected
    assert len(findings) == len(expected)
    assert {kind for kind, symbol, _ in findings if symbol.endswith("_5_END")} == {
        "public_constant_form_changed"
    }


@BACKENDS
@pytest.mark.parametrize("names", [("", ""), ("", "n"), ("n", "")])
def test_a_result_a_void_caller_ignores_needs_no_parameter_names(
    tmp_path, backend, names
):
    header = "struct R;\n{} f(int {}, R *);\n"
    result = _compare(
        tmp_path,
        backend,
        header.format("void", names[0]),
        header.format("int", names[1]),
        impl=("void f(int, R *) {}", "int f(int, R *) { return 0; }"),
    )
    assert result.verdict is Verdict.API_BREAK


@BACKENDS
@pytest.mark.parametrize(
    "returned,verdict",
    [
        ("bool", Verdict.API_BREAK),
        ("unsigned char", Verdict.API_BREAK),
        ("float", Verdict.API_BREAK),
        # Popped from the x87 stack, or written through a hidden pointer.
        ("long double", Verdict.BREAKING),
        ("Big", Verdict.BREAKING),
    ],
)
def test_a_new_result_in_a_scalar_register_keeps_old_calls(
    tmp_path, backend, returned, verdict
):
    header = "struct Big {{ long v[3]; }};\n{} f(int);\n"
    result = _compare(
        tmp_path,
        backend,
        header.format("void"),
        header.format(returned),
        impl=("void f(int) {}", f"{returned} f(int) {{ return {{}}; }}"),
    )
    assert result.verdict is verdict


@BACKENDS
def test_unnamed_parameters_that_moved_registers_break_the_call(tmp_path, backend):
    """The same shape with the other edit: the arguments trade places."""
    result = _compare(
        tmp_path,
        backend,
        'extern "C" void f(int, double, long);',
        'extern "C" int f(long, double, int*);',
        impl=(
            "void f(int, double, long) {}",
            "int f(long, double, int*) { return 0; }",
        ),
    )
    assert result.verdict is Verdict.BREAKING


@BACKENDS
def test_an_instance_is_the_callers_own_copy_until_the_library_exports_it(
    tmp_path, backend
):
    """An instantiation is emitted by whoever uses it. With no export of it, an
    old program runs its own copy; ``nm`` says which instances are exported."""
    names = ["Own", "Lib"]
    old = """
template <class T> struct Own { static int cap() { return 1; } T v; };
template <class T> struct Lib { static int cap(); T v; };
template <class T> int Lib<T>::cap() { return 1; }
extern template struct Lib<int>;
inline int use(Own<int> *) { return Own<int>::cap(); }
"""
    new = old.replace("static int cap", "int cap").replace(
        "return Own<int>::cap()", "return 1"
    )
    result = _compare(
        tmp_path, backend, old, new, impl=("template struct Lib<int>;",) * 2
    )
    answers = _by_name(result, names)
    assert {name: answers[name][0] for name in names} == {
        "Own": Verdict.API_BREAK,
        "Lib": Verdict.BREAKING,
    }
