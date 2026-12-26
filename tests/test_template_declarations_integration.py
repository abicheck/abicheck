# SPDX-License-Identifier: Apache-2.0
"""What the headers say about their templates, judged against the compiler.

Each case holds two headers and a client expression. The compiler is the
oracle: the client is rejected by the new header, computes another value with
it, or neither. The checker reads the stripped library plus the headers, with
both header backends, and has to report the case's kind; a control, which the
client cannot tell apart, has none of the kinds.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from tests.test_source_names_integration import (
    build,
    compare,
    pytestmark as _TOOLS,
    report,
)

pytestmark = [pytest.mark.integration, *_TOOLS]

REJECTS, DIFFERS, SAME = "rejects", "differs", "same"


class Case(NamedTuple):
    old: str
    new: str
    #: an ``int`` expression over the header
    client: str
    outcome: str
    #: the kind that must be reported; ``None`` for a control
    kind: str | None
    std: str = "c++17"


KINDS = {
    "class_template_specialization_changed",
    "template_parameter_list_changed",
    "mandatory_template_param_added",
    "template_body_changed",
    "header_only_function_params_changed",
    "overload_added",
    "type_field_type_changed",
    "concept_tightened",
    "concept_constraint_changed",
}

_BOX = "template <class T> struct Box { T v; int get() const { return %s; } };"
_PAIR = "namespace n { template <%s> struct Pair { int id; }; }"
_TRAIT = "template <class T, int N> struct Trait { enum { k = 0 }; };\n"
_GET = "namespace n { template <class T> int get(T a, int b) { return %s; } }"

CASES = {
    # -- bodies
    "body_of_a_member": Case(
        _BOX % "(int)v", _BOX % "(int)v + 1", "Box<int>{4}.get()", DIFFERS,
        "template_body_changed",
    ),
    "body_of_a_constructor": Case(
        "template <class T> struct C { int a; C(T t) : a((int)t) {} };",
        "template <class T> struct C { int a; C(T t) : a((int)t * 2) {} };",
        "C<int>(4).a", DIFFERS, "template_body_changed",
    ),
    "body_reads_another_parameter": Case(
        "template <int A, int B> int pick() { return A; }",
        "template <int A, int B> int pick() { return B; }",
        "pick<1, 2>()", DIFFERS, "template_body_changed",
    ),
    "body_reads_another_type": Case(
        "template <class A, class B> int size() { return (int)sizeof(A); }",
        "template <class A, class B> int size() { return (int)sizeof(B); }",
        "size<char, long>()", DIFFERS, "template_body_changed",
    ),
    "body_of_one_overload": Case(
        "template <class T> int f(T) { return 1; } "
        "template <class T> int f(T *) { return 2; }",
        "template <class T> int f(T) { return 1; } "
        "template <class T> int f(T *) { return 3; }",
        "f((int *)nullptr)", DIFFERS, "template_body_changed",
    ),
    "body_renames_only": Case(
        "template <class T, int N> int f(T a) { int b = N; return (int)a + b; }",
        "\n\n// moved\ntemplate <class U, int M> int f(U x) "
        "{ int y = M; return (int)x + y; }",
        "f<int, 3>(4)", SAME, None,
    ),
    "body_counts_a_renamed_pack": Case(
        "template <class... T> int f(T... a) { return (int)sizeof...(T); }",
        "template <class... U> int f(U... b) { return (int)sizeof...(U); }",
        "f(1, 2)", SAME, None,
    ),
    # -- parameter lists
    "class_parameter_removed": Case(
        _PAIR % "class A, class B", _PAIR % "class A", "n::Pair<int, int>{4}.id",
        REJECTS, "template_parameter_list_changed",
    ),
    "alias_parameter_removed": Case(
        "template <class A, class B> using P = A *;",
        "template <class A> using P = A *;",
        "(int)sizeof(P<int, int>)", REJECTS, "template_parameter_list_changed",
    ),
    "type_became_template": Case(
        _PAIR % "class A", _PAIR % "template <class> class A", "n::Pair<int>{4}.id",
        REJECTS, "template_parameter_list_changed",
    ),
    "pack_became_one": Case(
        _PAIR % "class... A", _PAIR % "class A", "n::Pair<int, int>{4}.id",
        REJECTS, "template_parameter_list_changed",
    ),
    "constant_narrowed": Case(
        _PAIR % "int A", _PAIR % "unsigned char A", "n::Pair<300>{4}.id",
        REJECTS, "template_parameter_list_changed",
    ),
    "alias_mandatory_parameter": Case(
        "template <class A> using P = A *;",
        "template <class A, class B> using P = A *;",
        "(int)sizeof(P<int>)", REJECTS, "mandatory_template_param_added",
    ),
    "one_became_pack": Case(
        _PAIR % "class A", _PAIR % "class... A", "n::Pair<int>{4}.id", SAME, None
    ),
    "class_pack_appended": Case(
        _PAIR % "class A", _PAIR % "class A, class... B", "n::Pair<int>{4}.id",
        SAME, None,
    ),
    "class_default_added": Case(
        _PAIR % "class A", _PAIR % "class A, int B = 3", "n::Pair<int>{4}.id",
        SAME, None,
    ),
    "class_parameter_renamed": Case(
        _PAIR % "class A, int B", _PAIR % "class C, int D", "n::Pair<int, 1>{4}.id",
        SAME, None,
    ),
    # -- specializations
    "partial_on_a_constant": Case(
        _TRAIT, _TRAIT + "template <class T> struct Trait<T, 3> { enum { k = 1 }; };",
        "Trait<int, 3>::k", DIFFERS, "class_template_specialization_changed",
    ),
    "explicit_of_two": Case(
        _TRAIT, _TRAIT + "template <> struct Trait<char, 3> { enum { k = 1 }; };",
        "Trait<char, 3>::k", DIFFERS, "class_template_specialization_changed",
    ),
    "partial_value": Case(
        _TRAIT + "template <int N> struct Trait<int, N> { static const int k = 1; };",
        _TRAIT + "template <int N> struct Trait<int, N> { static const int k = 2; };",
        "Trait<int, 5>::k", DIFFERS, "class_template_specialization_changed",
    ),
    "partial_body": Case(
        _TRAIT
        + "template <int N> struct Trait<int, N> { int g() { return N; } };",
        _TRAIT
        + "template <int N> struct Trait<int, N> { int g() { return -N; } };",
        "Trait<int, 5>().g()", DIFFERS, "class_template_specialization_changed",
    ),
    "only_specialization_removed": Case(
        "template <class T> struct S;\ntemplate <class T> struct S<T *> { int a; };",
        "template <class T> struct S;",
        "S<int *>{4}.a", REJECTS, "type_removed",
    ),
    "partial_without_a_member": Case(
        _TRAIT, _TRAIT + "template <class T> struct Trait<T, 3> { int other; };",
        "Trait<int, 3>::k", REJECTS, "class_template_specialization_changed",
    ),
    "removed_partial_had_a_type": Case(
        _TRAIT + "template <int N> struct Trait<int, N> { typedef int type; };",
        _TRAIT, "sizeof(Trait<int, 5>::type)", REJECTS,
        "class_template_specialization_changed",
    ),
    "partial_lost_a_function": Case(
        _TRAIT + "template <int N> struct Trait<int, N> { int g() { return N; } };",
        _TRAIT + "template <int N> struct Trait<int, N> { int h() { return N; } };",
        "Trait<int, 5>().g()", REJECTS, "class_template_specialization_changed",
    ),
    "removed_partial_values_only": Case(
        _TRAIT + "template <int N> struct Trait<int, N> { enum { k = 1 }; };",
        _TRAIT, "Trait<int, 5>::k", DIFFERS, "class_template_specialization_changed",
    ),
    "specialization_of_a_new_type": Case(
        _TRAIT,
        "struct Tag {};\n" + _TRAIT
        + "template <> struct Trait<Tag, 1> { enum { j = 1 }; };",
        "Trait<int, 5>::k", SAME, None,
    ),
    "partial_parameters_renamed": Case(
        _TRAIT + "template <class T, int N> struct Trait<T *, N> { enum { k = N }; };",
        _TRAIT + "template <class U, int M> struct Trait<U *, M> { enum { k = M }; };",
        "Trait<int *, 5>::k", SAME, None,
    ),
    # -- overloads and packs of function templates
    "more_specialized_member": Case(
        "struct S { template <class T> int f(T) { return 1; } };",
        "struct S { template <class T> int f(T) { return 1; } "
        "template <class T> int f(const T *) { return 2; } };",
        "S().f((const int *)nullptr)", DIFFERS, "overload_added",
    ),
    # This client is safe; one that tests whether f(1, 2, 3) compiles is not.
    "function_became_pack": Case(
        "template <class T> int f(int a, T b) { return a; }",
        "template <class... T> int f(int a, T... b) { return a; }",
        "f(4, 'c')", SAME, "header_only_function_params_changed",
    ),
    "pack_of_pointers": Case(
        "template <class T> int f(T a) { return 1; }",
        "template <class... T> int f(T *... a) { return 1; }",
        "f(4)", REJECTS, "header_only_function_params_changed",
    ),
    # -- constant bounds
    "bound_mirrored": Case(
        "template <class T> requires (8 >= sizeof(T)) int f(T) { return 1; }",
        "template <class T> requires (4 >= sizeof(T)) int f(T) { return 1; }",
        "f(4LL)", REJECTS, "concept_tightened", "c++20",
    ),
    "bound_became_strict": Case(
        "template <class T> concept Big = sizeof(T) >= 4; "
        "template <Big T> int f(T) { return 1; }",
        "template <class T> concept Big = sizeof(T) > 4; "
        "template <Big T> int f(T) { return 1; }",
        "f(4)", REJECTS, "concept_tightened", "c++20",
    ),
}  # fmt: skip

ADDITIONS = {
    "function": ("template <class T> int g(T) { return 1; }", "func_added", "n::g"),
    "alias": ("template <class T> using G = T *;", "typedef_added", "n::G"),
    "member": (
        "struct S { template <class T> int g(T) { return 1; } };",
        "type_added",
        "n::S",
    ),
}


def _value(directory: Path, header: str, case: Case) -> int | None:
    """What the client computes with *header*, or ``None`` when rejected."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "api.h").write_text(f"#pragma once\n{header}\nint anchor();\n")
    (directory / "client.cpp").write_text(
        f'#include "api.h"\nint main() {{ return (int)({case.client}) & 127; }}\n'
    )
    program = directory / "client"
    built = subprocess.run(
        ["g++", f"-std={case.std}", str(directory / "client.cpp")]
        + ["-o", str(program)],
        capture_output=True,
        check=False,
    )
    if built.returncode:
        return None
    return subprocess.run([str(program)], check=False).returncode


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", sorted(CASES))
def test_a_template_edit_is_what_its_client_sees(
    tmp_path: Path, name: str, frontend: str
) -> None:
    case = CASES[name]
    before = _value(tmp_path / "old", case.old, case)
    after = _value(tmp_path / "new", case.new, case)
    assert before is not None
    measured = REJECTS if after is None else SAME if after == before else DIFFERS
    assert measured == case.outcome
    for side in ("old", "new"):
        build(tmp_path / side, "int anchor() { return 1; }", f"-std={case.std}")

    result = report(tmp_path, frontend=frontend, std=case.std)

    found = {change["kind"] for change in result["changes"]}
    if case.kind is None:
        assert not KINDS & found, found
    else:
        assert case.kind in found
    if case.outcome == REJECTS:
        assert result["verdict"] in {"API_BREAK", "BREAKING"}
    if case.outcome == SAME:
        # A reported edit is one another client can tell; none has to rebuild.
        allowed = "COMPATIBLE_WITH_RISK" if case.kind else "COMPATIBLE"
        assert result["verdict"] in {"NO_CHANGE", allowed}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", sorted(ADDITIONS))
def test_an_added_template_is_reported_once(
    tmp_path: Path, name: str, frontend: str
) -> None:
    text, kind, symbol = ADDITIONS[name]
    kept = "namespace n { template <class T> struct K { T v; }; %s }"
    for side, header in (("old", kept % ""), ("new", kept % text)):
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text(f"#pragma once\n{header}\nint a();\n")
        build(tmp_path / side, "int a() { return 1; }")

    found = compare(tmp_path, frontend=frontend)

    # A record finding names the entity without its namespace.
    leaves = [(k, s.rpartition("::")[2]) for k in found for s in found[k]]
    added = [entry for entry in leaves if entry[0].endswith("_added")]
    assert added.count((kind, symbol.rpartition("::")[2])) == 1, found
    assert len(added) == len(set(added)), found


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("exported", [True, False])
def test_an_extern_template_declaration_adds_no_name(
    tmp_path: Path, frontend: str, exported: bool
) -> None:
    """Without it a client instantiates the template; an old client still
    imports the member, so only the lost export breaks one."""
    template = (
        "namespace n { template <class T> struct Q { T v; int g(T a) "
        "{ return (int)a; } }; }\n"
    )
    declared = template + "extern template struct n::Q<int>;"
    definition = "template struct n::Q<int>;"
    for side, header, body in (
        ("old", declared, definition),
        ("new", template, definition if exported else ""),
    ):
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text(f"#pragma once\n{header}\nint a();\n")
        build(tmp_path / side, f"int a() {{ return 1; }}\n{body}")

    found = compare(tmp_path, frontend=frontend)

    lost = {"func_removed", "func_visibility_changed"} & found.keys()
    assert bool(lost) is not exported, found
    assert "type_removed" not in found
    if exported:
        assert "exported_not_public" not in found
