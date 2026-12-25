# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""C++20 concepts and requires-clauses at the header (L2) level, clang backend.

Invariant: two versions of a public header compare, through the clang
backend's concept table and the ``concept_constraints`` detector, exactly as
a C++ reader judges the constraint edit -- a requirement only added is a
tightening (``concept_tightened``), a requirement only removed or a rewrite
is ``concept_constraint_changed``, and losing a public concept name is
``concept_removed``. Changing a template parameter's spelling is no finding. The oracle is the
hand-written ``_CASES`` table, not the implementation's atom helpers.
A side that did not model constraints (castxml) yields no finding and keeps
the coverage gap named.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.compare.concept_constraints import diff_concept_constraint_tables
from abicheck.extract.declaration_provenance import build_public_set
from abicheck.extract.headers.clang.concept_constraints import (
    collect_cxx_concept_constraints,
)
from abicheck.model import AbiSnapshot
from abicheck.model.concept_constraint import (
    ASSERTION_DEPENDENT_REFS,
    ASSERTION_INVENTORY,
    ASSERTION_KEY_PREFIX,
    OVERLOAD_KEY_PREFIX,
    encode_conjunctive,
    encode_dependent_atom,
    encode_parameter_atom,
)
from abicheck.serialization import save_snapshot
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command
from tests._assurance_gap_views import concept_constraint_gap

_ADDABLE = "template <class T> concept Addable = requires(T a, T b) { a + b; };\n"
_ADDABLE_DC = (
    "template <class T> concept Addable = requires(T a, T b) { a + b; T(); };\n"
)
_SMALL = "template <class T> concept Small = sizeof(T) <= 8;\n"

# (id, v1 body, v2 body, expected {(kind, subject)})
_CASES = [
    (
        "concept_body_tightened",
        _ADDABLE + "template <Addable T> T sum(T, T);\n",
        _ADDABLE_DC + "template <Addable T> T sum(T, T);\n",
        {("concept_tightened", "lib::Addable")},
    ),
    (
        "concept_body_loosened",
        _ADDABLE_DC + "template <Addable T> T sum(T, T);\n",
        _ADDABLE + "template <Addable T> T sum(T, T);\n",
        {("concept_constraint_changed", "lib::Addable")},
    ),
    (
        "concept_body_rewritten",
        _ADDABLE + "template <Addable T> T sum(T, T);\n",
        "template <class T> concept Addable = requires(T a, T b) { a - b; };\n"
        "template <Addable T> T sum(T, T);\n",
        {("concept_constraint_changed", "lib::Addable")},
    ),
    (
        "requires_clause_added_to_function_template",
        _SMALL + "template <class T> void put(T);\n",
        _SMALL + "template <class T> requires Small<T> void put(T);\n",
        {("concept_tightened", "lib::put(void (type-param-0))")},
    ),
    (
        "trailing_requires_clause_added",
        _SMALL + "template <class T> void put(T);\n",
        _SMALL + "template <class T> void put(T) requires Small<T>;\n",
        {("concept_tightened", "lib::put(void (type-param-0))")},
    ),
    (
        "requires_clause_removed",
        _SMALL + "template <class T> requires Small<T> void put(T);\n",
        _SMALL + "template <class T> void put(T);\n",
        {("concept_constraint_changed", "lib::put(void (type-param-0))")},
    ),
    (
        "requires_clause_added_to_class_template",
        _SMALL + "template <class T> struct Box { T v; };\n",
        _SMALL + "template <class T> requires Small<T> struct Box { T v; };\n",
        {("concept_tightened", "lib::Box")},
    ),
    (
        "requires_clause_added_to_alias_template",
        _SMALL + "template <class T> using Alias = T*;\n",
        _SMALL + "template <class T> requires Small<T> using Alias = T*;\n",
        {("concept_tightened", "lib::Alias")},
    ),
    (
        "type_constraint_removed_from_variable_template",
        _SMALL + "template <Small T> constexpr int count = sizeof(T);\n",
        _SMALL + "template <class T> constexpr int count = sizeof(T);\n",
        {("concept_constraint_changed", "lib::count")},
    ),
    (
        "variable_template_initializer_is_outside_constraints",
        _SMALL + "template <Small T> constexpr int count = 1;\n",
        _SMALL + "template <Small T> constexpr int count = 2;\n",
        set(),
    ),
    (
        "concept_renamed_same_constraint",
        _ADDABLE + "template <Addable T> T sum(T, T);\n",
        "template <class T> concept Summable = requires(T a, T b) { a + b; };\n"
        "template <Summable T> T sum(T, T);\n",
        {("concept_removed", "lib::Addable"), ("concept_added", "lib::Summable")},
    ),
    (
        "concept_deleted_without_a_replacement",
        _ADDABLE,
        "",
        {("concept_removed", "lib::Addable")},
    ),
    (
        "concept_kept_under_both_names",
        _ADDABLE,
        _ADDABLE + "template <class T> concept Summable = Addable<T>;\n",
        {("concept_added", "lib::Summable")},
    ),
    (
        "template_parameter_renamed",
        _SMALL + "template <class T> requires Small<T> void put(T);\n",
        _SMALL + "template <class U> requires Small<U> void put(U);\n",
        set(),
    ),
    (
        "unchanged",
        _ADDABLE + _SMALL + "template <Addable T> requires Small<T> T sum(T, T);\n",
        _ADDABLE + _SMALL + "template <Addable T> requires Small<T> T sum(T, T);\n",
        set(),
    ),
]


def _table(tmp_path: Path, tag: str, body: str) -> dict[str, str] | None:
    header = tmp_path / f"{tag}.h"
    header.write_text(f"#pragma once\nnamespace lib {{\n{body}}}\n")
    proc = subprocess.run(
        [
            "clang++",
            "-x",
            "c++-header",
            "-std=c++20",
            "-fsyntax-only",
            "-Xclang",
            "-ast-dump=json",
            str(header),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    segs, dirs, have = build_public_set([str(header)], None)
    return collect_cxx_concept_constraints(json.loads(proc.stdout), segs, dirs, have)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("v1", "v2", "expected"),
    [(a, b, e) for _, a, b, e in _CASES],
    ids=[i for i, *_ in _CASES],
)
def test_constraint_edit_reads_as_a_cxx_reader_judges_it(
    tmp_path: Path, v1: str, v2: str, expected: set[tuple[str, str]]
) -> None:
    if shutil.which("clang++") is None:
        pytest.skip("clang++ not installed")
    old, new = _table(tmp_path, "v1", v1), _table(tmp_path, "v2", v2)
    got = {(c.kind.value, c.symbol) for c in diff_concept_constraint_tables(old, new)}
    assert got == expected


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_saved_public_concept_removal_gates_compare(tmp_path: Path, backend: str):
    if any(shutil.which(tool) is None for tool in ("g++", "clang++", backend)):
        pytest.skip(f"requires GCC, Clang and the {backend} backend")
    files = []
    macho = sys.platform == "darwin"
    for side, declaration in (("old", _ADDABLE), ("new", "")):
        root = tmp_path / side
        root.mkdir()
        api = root / "api.hpp"
        lib = root / ("libprobe.dylib" if macho else "libprobe.so")
        api.write_text(declaration + 'extern "C" int anchor();\n')
        run(
            [
                "g++",
                "-std=c++20",
                "-shared",
                *([f"-Wl,-install_name,@rpath/{lib.name}"] if macho else []),
                "-fPIC",
                "-s",
                "-x",
                "c++",
                "-",
                "-o",
                lib,
            ],
            root,
            '#include "api.hpp"\nint anchor() { return 0; }\n',
        )
        snapshot = inspect(lib, api, backend, ["-std=c++20"])
        path = root / "snapshot.json"
        save_snapshot(snapshot, path)
        files.append(path)
    report = tmp_path / "changes.json"
    compared = subprocess.run(
        abicheck_command("compare", *files, "-o", f"json={report}"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert compared.returncode == 2, compared.stderr
    data = json.loads(report.read_text())
    assert data["verdict"] == "API_BREAK"
    assert [(change["kind"], change["symbol"]) for change in data["changes"]] == [
        ("concept_removed", "Addable")
    ]


def test_alias_and_variable_templates_are_retained_in_concept_table(tmp_path: Path):
    header = tmp_path / "api.hpp"
    header.touch()
    root = {
        "kind": "TranslationUnitDecl",
        "inner": [
            {
                "kind": outer,
                "name": name,
                "loc": {"file": str(header)},
                "inner": [{"kind": inner, "name": name}],
            }
            for outer, inner, name in (
                ("TypeAliasTemplateDecl", "TypeAliasDecl", "Alias"),
                ("VarTemplateDecl", "VarDecl", "value"),
            )
        ],
    }
    segs, dirs, have = build_public_set([str(header)], None)
    assert collect_cxx_concept_constraints(root, segs, dirs, have) == {
        "static_assert:observed": "1",
        "template Alias": "conj:",
        "template value": "conj:",
    }


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (None, {"concept lib::C": "conj:a"}),
        ({"concept lib::C": "conj:a"}, None),
        (None, None),
    ],
)
def test_an_unmodelled_side_yields_no_finding(
    old: dict[str, str] | None, new: dict[str, str] | None
) -> None:
    assert diff_concept_constraint_tables(old, new) == []


def test_only_a_concept_is_added_or_removed_by_its_constraint_row() -> None:
    old = {"template lib::A": "conj:x"}
    new = {"template lib::B": "conj:x,y", "concept lib::C": "conj:z"}
    changes = diff_concept_constraint_tables(old, new)
    assert [(c.kind.value, c.symbol) for c in changes] == [("concept_added", "lib::C")]


@pytest.mark.parametrize(
    ("table", "named"),
    [(None, True), ({}, False), ({"concept lib::C": "conj:a"}, False)],
)
def test_gap_is_named_only_for_an_unmodelled_side(
    table: dict[str, str] | None, named: bool
) -> None:
    snap = AbiSnapshot(library="l", version="1")
    snap.cxx_concept_header_scan = True
    snap.cxx_concept_constraints = table
    gap, notes = concept_constraint_gap(None, snap)
    assert (gap, len(notes)) == (named, int(named))


def test_no_public_set_is_not_modelled() -> None:
    assert (
        collect_cxx_concept_constraints({"kind": "TranslationUnitDecl"}, [], [], False)
        is None
    )


@pytest.mark.parametrize("value", [None, {}, {"concept lib::C": "conj:a,b"}])
def test_table_round_trips_through_a_saved_snapshot(
    tmp_path: Path, value: dict[str, str] | None
) -> None:
    from abicheck.serialization import load_snapshot
    from abicheck.storage.snapshot_codec import save_snapshot

    snap = AbiSnapshot(library="l", version="1")
    snap.cxx_concept_constraints = value
    path = tmp_path / "snap.json"
    save_snapshot(snap, path)
    assert load_snapshot(path).cxx_concept_constraints == value


@pytest.mark.parametrize("table", [None, {}, {"concept:Small": "C:sizeof(T) <= 4"}])
def test_hybrid_merge_keeps_the_clang_concept_table(
    table: dict[str, str] | None,
) -> None:
    """Only clang models concepts: a hybrid castxml+clang merge must carry
    clang's table verbatim (``None`` when clang did not model it), never the
    castxml side's absent one -- or a hybrid compare misses concept_tightened."""
    from abicheck.workflows.dump.hybrid_merge import merge_snapshots
    from tests.test_dumper_hybrid import _snap

    castxml = _snap(ast_producer="castxml")
    clang = _snap(ast_producer="clang")
    clang.cxx_concept_constraints = table
    merged = merge_snapshots(castxml, clang)
    assert merged.ast_producer == "hybrid"
    assert merged.cxx_concept_constraints == table


@pytest.mark.integration
@pytest.mark.parametrize("wrap", ["{}", "!({})"])
def test_static_assert_retains_distinct_dependent_trait_references(
    tmp_path: Path, wrap: str
) -> None:
    if shutil.which("clang++") is None:
        pytest.skip("clang++ not installed")
    traits = """
    template<class T> struct integral { static constexpr bool value = true; };
    template<class T> struct signed_type { static constexpr bool value = true; };
    """
    integral = "integral<T>::value"
    signed = "signed_type<T>::value"

    def api(*conditions: str) -> str:
        assertions = "".join(
            f"static_assert({wrap.format(expr)});" for expr in conditions
        )
        return traits + f"template<class T> struct Indexer {{ {assertions} }};"

    old = _table(tmp_path, "before", api(integral))
    new = _table(tmp_path, "after", api(integral, signed))
    assert old is not None and new is not None
    predicates = json.loads(new["static_assert lib::Indexer"])
    assert set(predicates.values()) == {wrap.format(integral), wrap.format(signed)}
    (change,) = diff_concept_constraint_tables(old, new)
    assert change.old_value is None
    assert change.new_value == wrap.format(signed)
    (removed,) = diff_concept_constraint_tables(new, old)
    assert removed.old_value == wrap.format(signed)
    assert removed.new_value is None

    reformatted = (
        api(integral, signed)
        .replace("signed_type<T>::value", "signed_type < /* type */ U > :: value")
        .replace("integral<T>", "integral<U>")
    )
    reformatted = reformatted.replace(
        "template<class T> struct Indexer", "template<class U> struct Indexer"
    )
    assert not diff_concept_constraint_tables(
        new, _table(tmp_path, "renamed", reformatted)
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "declaration",
    [
        "template<class {param}> requires {expr} void value({param});",
        "template<class {param}> void value({param}) requires {expr};",
        "template<class {param}> concept value = {expr};",
        "template<class {param}> concept value = requires {{ requires {expr}; }};",
        "template<class {param}> concept value = requires ({param} {local}) {{ requires {expr}; }};",
    ],
)
def test_requires_retains_dependent_trait_identity(
    tmp_path: Path, declaration: str
) -> None:
    if shutil.which("clang++") is None:
        pytest.skip("clang++ not installed")
    traits = """
    template<class T> struct integral { static constexpr bool value = true; };
    template<class T> struct signed_type { static constexpr bool value = true; };
    """

    def capture(tag: str, trait: str, param: str, local: str) -> dict[str, str] | None:
        arg = f"decltype({local})" if "{local}" in declaration else param
        expr = (
            f"{trait} < /* trait */ {arg} > :: value"
            if tag == "control"
            else f"{trait}<{arg}>::value"
        )
        return _table(
            tmp_path,
            tag,
            traits + declaration.format(param=param, local=local, expr=expr),
        )

    old = capture("old", "integral", "T", "item")
    new = capture("new", "signed_type", "T", "item")
    control = capture("control", "signed_type", "U", "value")
    (change,) = diff_concept_constraint_tables(old, new)
    assert change.kind.value == "concept_constraint_changed"
    assert diff_concept_constraint_tables(new, control) == []


def test_dependent_requires_atom_preserves_legacy_positions() -> None:
    subject = "concept lib::readable"
    coarse = "coarse"
    positioned = encode_parameter_atom(coarse, "first-parameter")
    refined = encode_dependent_atom(positioned, "Integral")
    unrelated = encode_parameter_atom(coarse, "second-parameter")
    new = {subject: encode_conjunctive([refined])}
    for atom in (coarse, positioned):
        old = {subject: encode_conjunctive([atom])}
        assert diff_concept_constraint_tables(old, new) == []
        assert diff_concept_constraint_tables(new, old) == []
    old = {subject: encode_conjunctive([unrelated])}
    (change,) = diff_concept_constraint_tables(old, new)
    assert change.kind.value == "concept_constraint_changed"


@pytest.mark.integration
def test_dependent_trait_object_macro_expansion(tmp_path: Path) -> None:
    if shutil.which("clang++") is None:
        pytest.skip("clang++ not installed")
    api = """
    template<class T> struct Narrow { static constexpr bool value = sizeof(T) == 4; };
    template<class T> struct Wide { static constexpr bool value = sizeof(T) >= 4; };
    #define LIMIT TRAIT_NAME
    template<class T> concept Accepted = LIMIT<T>::value;
    template<class T> struct Box { static_assert(LIMIT<T>::value); };
    """
    old = _table(tmp_path, "old", api.replace("TRAIT_NAME", "Narrow"))
    new_api = api.replace("TRAIT_NAME", "Wide")
    new = _table(tmp_path, "new", new_api)
    control = _table(tmp_path, "control", new_api.replace("LIMIT", "CHECK_LIMIT"))
    changes = {
        change.kind.value: change for change in diff_concept_constraint_tables(old, new)
    }
    assert set(changes) == {"concept_constraint_changed", "static_assert_changed"}
    assert changes["static_assert_changed"].old_value == "Narrow<T>::value"
    assert changes["static_assert_changed"].new_value == "Wide<T>::value"
    assert not diff_concept_constraint_tables(new, control)
    direct = _table(tmp_path, "direct", new_api.replace("LIMIT<T>", "Wide<T>"))
    assert not diff_concept_constraint_tables(new, direct)


def test_dependent_requires_overloads_match_legacy_variants() -> None:
    subject = OVERLOAD_KEY_PREFIX + "template lib::readable()"
    old_trait = encode_conjunctive(["trait"])
    new_trait = encode_conjunctive([encode_dependent_atom("trait", "Integral")])
    fixed = encode_conjunctive(["fixed"])
    old = {subject: json.dumps([old_trait, fixed])}
    new = {subject: json.dumps([new_trait, fixed])}
    assert diff_concept_constraint_tables(old, new) == []
    assert diff_concept_constraint_tables(new, old) == []

    added = encode_conjunctive(["added"])
    new[subject] = json.dumps([new_trait, fixed, added])
    (change,) = diff_concept_constraint_tables(old, new)
    assert change.kind.value == "concept_constraint_changed"
    assert change.old_value is None
    assert change.new_value == added


def test_legacy_static_assert_fingerprint_matches_only_its_opaque_base() -> None:
    base = "DependentScopeDeclRefExpr type=<dependent type>"
    refined = ASSERTION_DEPENDENT_REFS + json.dumps(
        (base, [["integral", "<", "type-param-0", ">", "::", "value"]])
    )
    subject = ASSERTION_KEY_PREFIX + "lib::Indexer"
    old = {ASSERTION_INVENTORY: "1", subject: json.dumps({base: "integral<T>::value"})}
    new = {
        ASSERTION_INVENTORY: "1",
        subject: json.dumps({refined: "integral<T>::value"}),
    }
    assert not diff_concept_constraint_tables(old, new)
    assert not diff_concept_constraint_tables(new, old)

    new[subject] = json.dumps({refined: "integral<T>::value", "literal": "false"})
    (independent_change,) = diff_concept_constraint_tables(old, new)
    assert independent_change.old_value is None
    assert independent_change.new_value == "false"


@pytest.mark.integration
def test_static_assert_inline_lambda_ignores_file_and_line_moves(
    tmp_path: Path,
) -> None:
    if shutil.which("clang++") is None:
        pytest.skip("clang++ not installed")
    predicate = """template<class T> struct Box {
        static_assert([] { return sizeof(T) > 0; }());
    };"""
    old = _table(tmp_path, "old", predicate)
    unchanged = _table(tmp_path, "new", "\n\n" + predicate)
    assert not diff_concept_constraint_tables(old, unchanged)
    widened = _table(tmp_path, "changed", predicate.replace("> 0", ">= 0"))
    (change,) = diff_concept_constraint_tables(old, widened)
    assert change.kind.value == "static_assert_changed"
    assert change.symbol == "lib::Box"
    assert "sizeof(T) >= 0" in (change.new_value or "")


@pytest.mark.integration
def test_static_assert_instantiated_with_lambdas_survives_checkout_move(
    tmp_path: Path,
) -> None:
    if shutil.which("clang++") is None:
        pytest.skip("clang++ not installed")
    body = """template<class T> constexpr void check(T) {
        static_assert(sizeof(T) > 0);
    }
    inline void use() {
        check([] {});
        check([] {});
    }"""
    old_dir, new_dir, edited_dir = (
        tmp_path / side for side in ("old", "new", "edited")
    )
    for directory in (old_dir, new_dir, edited_dir):
        directory.mkdir()
    old = _table(old_dir, "api", body)
    moved = _table(new_dir, "api", body)
    assert not diff_concept_constraint_tables(old, moved)

    edited = _table(edited_dir, "api", body.replace("> 0", ">= 0"))
    changes = diff_concept_constraint_tables(old, edited)
    assert len(changes) == 3
    assert len({change.symbol for change in changes}) == 3
    assert all(change.kind.value == "static_assert_changed" for change in changes)
    assert all(change.old_value == "sizeof(T) > 0" for change in changes)
    assert all(change.new_value == "sizeof(T) >= 0" for change in changes)


@pytest.mark.integration
def test_variable_partial_initializer_is_not_a_requires_clause(tmp_path: Path) -> None:
    if shutil.which("clang++") is None:
        pytest.skip("clang++ not installed")
    body = """template<class T> inline int size = 0;
      template<class T> requires (sizeof(T) > 1) inline int size<T*> = 1 + 2;"""
    old = _table(tmp_path, "old", body)
    new = _table(tmp_path, "new", body.replace("1 + 2", "2 + 2"))
    assert not diff_concept_constraint_tables(old, new)
    narrowed = _table(
        tmp_path,
        "narrowed",
        body.replace("sizeof(T) > 1", "sizeof(T) > 1 && sizeof(T) < 8"),
    )
    (change,) = diff_concept_constraint_tables(old, narrowed)
    assert (change.kind.value, change.symbol) == (
        "concept_tightened",
        "lib::size<type-param-0 *>",
    )


@pytest.mark.integration
def test_requires_parameter_rename_and_reordering_are_distinguished(
    tmp_path: Path,
) -> None:
    if not shutil.which("clang++"):
        pytest.skip("clang++ not installed")
    old = _table(
        tmp_path, "old", "template<class T> concept C = requires(T a, T b) { a.f(b); };"
    )
    renamed = _table(
        tmp_path,
        "renamed",
        "template<class U> concept C = requires(U u, U v) { u.f(v); };",
    )
    reordered = _table(
        tmp_path,
        "reordered",
        "template<class U> concept C = requires(U u, U v) { v.f(u); };",
    )
    assert not diff_concept_constraint_tables(old, renamed)
    (change,) = diff_concept_constraint_tables(old, reordered)
    assert (change.kind.value, change.symbol) == (
        "concept_constraint_changed",
        "lib::C",
    )
