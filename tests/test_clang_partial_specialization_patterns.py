# SPDX-License-Identifier: Apache-2.0
"""Header comparison of dependent class-template specialization patterns."""

import json
import shutil
import subprocess
import sys

import pytest

from abicheck.extract.headers.clang.concrete_template_arguments import _text_arguments
from abiforge.model.partial_specializations import PATTERNS
from abiforge.model.single_factors import HEADERS
from abiforge.run.partial_specializations import (
    replay_anonymous_union_split,
    replay_dependent_layout_growth,
    replay_enable_if_bindings,
    replay_nested_anonymous_aggregate,
    replay_void_t_comparison,
    replay_void_t_predicate,
)
from tests._abicheck_subprocess import abicheck_command


def test_concrete_template_witness_preserves_windows_drive_letter():
    entries = _text_arguments(
        [
            "Dumping svs::Node:",
            "ClassTemplatePartialSpecializationDecl 0x1 "
            "<C:/work/api.hpp:12:1, line:14:1> line:13:8 struct Node definition",
            "|-TemplateArgument template 'svs::left::Box'",
        ]
    )
    (file, line, column, name), arguments = next(iter(entries))
    assert file.replace("\\", "/").casefold() == "c:/work/api.hpp"
    assert (line, column, name, arguments) == (13, 8, "Node", {0: "svs::left::Box"})


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
def test_anonymous_union_split_breaks_the_old_client(tmp_path):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    result = replay_anonymous_union_split(tmp_path, clang)
    assert result["matches"], result
    snapshots = []
    for side, members in (
        ("old", [("first", "second")]),
        ("new", [("first",), ("second",)]),
    ):
        directory = tmp_path / f"partial-anonymous-union-split-{side}"
        snapshot = directory / "snapshot.json"
        subprocess.run(
            abicheck_command(
                "dump",
                "--depth",
                "headers",
                "-H",
                str(directory / "api.hpp"),
                "--set",
                "compile.frontend=clang",
                "-o",
                str(snapshot),
            ),
            check=True,
        )
        groups = json.loads(snapshot.read_text())["sections"]["declarations"][
            "extensions"
        ]["abicheck.anonymous_aggregates"]["Storage<type-parameter-0-0, 0>"]
        assert {
            tuple(member[0] for member in group[1]) for group in groups.values()
        } == set(members)
        snapshots.append(snapshot)
    report = tmp_path / "stored.json"
    compared = subprocess.run(
        abicheck_command(
            "compare",
            *map(str, snapshots),
            "-o",
            f"json={report}",
        ),
        check=False,
    )
    assert compared.returncode == 4
    changes = json.loads(report.read_text())["changes"]
    assert [(c["kind"], c["symbol"], c["field_name"]) for c in changes] == [
        ("anon_field_changed", "Storage<type-parameter-0-0, 0>", "first"),
    ]


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
def test_dependent_layout_growth_breaks_the_old_client(tmp_path):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    result = replay_dependent_layout_growth(tmp_path, clang)
    assert result["matches"], result


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="replay builds ELF libraries")
def test_nested_anonymous_membership_survives_snapshot_round_trip(tmp_path):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    result = replay_nested_anonymous_aggregate(tmp_path, clang)
    assert result["matches"], result
    snapshots = {}
    flat_layouts = []
    for side, paths in (
        ("old", {"bytes": "union", "bytes/first": "struct"}),
        (
            "new",
            {
                "bytes": "union",
                "bytes/first": "struct",
                "bytes/first/first": "struct",
                "bytes/first/second": "struct",
            },
        ),
    ):
        header = tmp_path / f"nested-anonymous-aggregate-{side}" / "api.hpp"
        snapshot = tmp_path / f"{side}.json"
        subprocess.run(
            abicheck_command(
                "dump",
                "--depth",
                "headers",
                "-H",
                str(header),
                "--set",
                "compile.frontend=clang",
                "-o",
                str(snapshot),
            ),
            check=True,
        )
        snapshots[side] = snapshot
        payload = json.loads(snapshot.read_text())
        values = payload["sections"]["declarations"]["extensions"]
        groups = values["abicheck.anonymous_aggregates"]["Storage"]
        assert {path: group[0] for path, group in groups.items()} == paths
        (record,) = payload["sections"]["types"]["payload"]["types"]
        flat_layouts.append(
            [
                (item["name"], item["type"], item["offset_bits"])
                for item in record["fields"]
            ]
        )
    assert flat_layouts[0] == flat_layouts[1]
    report = tmp_path / "comparison.json"
    compared = subprocess.run(
        abicheck_command(
            "compare",
            *map(str, snapshots.values()),
            "-o",
            f"json={report}",
        ),
        check=False,
    )
    assert compared.returncode == 4
    changes = json.loads(report.read_text())["changes"]
    assert [(c["kind"], c["symbol"], c["field_name"]) for c in changes] == [
        ("anon_field_changed", "Storage", "first")
    ]
    legacy = json.loads(snapshots["old"].read_text())
    legacy["sections"]["declarations"]["extensions"].pop(
        "abicheck.anonymous_aggregates"
    )
    legacy_path = tmp_path / "legacy.json"
    legacy_path.write_text(json.dumps(legacy))
    baseline = tmp_path / "legacy-comparison.json"
    subprocess.run(
        abicheck_command(
            "compare",
            str(legacy_path),
            str(snapshots["new"]),
            "-o",
            f"json={baseline}",
        ),
        check=True,
    )
    assert json.loads(baseline.read_text())["changes"] == []


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
def test_changed_void_t_member_predicate_breaks_the_old_client(tmp_path):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    result = replay_void_t_predicate(tmp_path, clang)
    assert result["matches"], result


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
def test_enable_if_binder_rename_keeps_the_partial_specialization_identity(tmp_path):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    results = replay_enable_if_bindings(tmp_path, clang)
    assert all(result["matches"] for result in results), results


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
def test_changed_void_t_operator_breaks_the_old_client(tmp_path):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    result = replay_void_t_comparison(tmp_path, clang)
    assert result["matches"], result


@pytest.mark.integration
def test_unsigned_template_argument_is_not_stored_as_negative(tmp_path):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    header = tmp_path / "unsigned.hpp"
    header.write_text(
        "using Size = decltype(sizeof(0));\n"
        "template<class T, Size N> struct Node {};\n"
        "template<class T> struct Node<T, Size(-1)> { int field; };\n"
        "template<> struct Node<int, Size(-1)> { int field; };\n"
    )
    snapshot = tmp_path / "unsigned.json"
    subprocess.run(
        abicheck_command(
            "dump",
            "--depth",
            "headers",
            "-H",
            str(header),
            "--set",
            "compile.frontend=clang",
            "--set",
            "compile.lang=c++",
            "-o",
            str(snapshot),
        ),
        check=True,
    )
    records = json.loads(snapshot.read_text())["sections"]["types"]["payload"]["types"]
    assert any(record["name"] == "Node" for record in records)
    assert not any("-1>" in record["name"] for record in records)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("edit_name", "client_target", "stable_clients", "removed_owner", "owners"),
    [
        (
            "explicit-enum-argument",
            "::red",
            ("::blue",),
            "S<ns::Tag(0), static_cast<unsigned long>(-1)>",
            {
                "S<ns::Tag(0), static_cast<unsigned long>(-1)>",
                "S<ns::Tag(1), static_cast<unsigned long>(-1)>",
            },
        ),
        (
            "explicit-dependent-enum-value",
            "ns::Tag, ns::Tag::first",
            ("ns::Other, ns::Other::first",),
            "S<ns::Tag, ns::Tag(0)>",
            {"S<ns::Tag, ns::Tag(0)>", "S<ns::Other, ns::Other(0)>"},
        ),
        (
            "explicit-macro-inline-enum",
            "ns::Tag::first",
            ("ns::Tag::second",),
            "S<ns::v1::Tag(0)>",
            {"S<ns::v1::Tag(0)>", "S<ns::v1::Tag(1)>"},
        ),
        (
            "explicit-bool-argument",
            "S<true>",
            ("S<false>",),
            "S<true>",
            {"S<true>", "S<false>"},
        ),
        (
            "explicit-type-pack",
            "S<int, char>",
            ("S<>", "S<char, int>"),
            "S<int, char>",
            {"S<int, char>", "S<>", "S<char, int>"},
        ),
    ],
)
def test_explicit_specialization_field_loss_has_one_owner(
    tmp_path, edit_name, client_target, stable_clients, removed_owner, owners
):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    edit = next(edit for edit in HEADERS if edit.name == edit_name)
    snapshots = []
    for side, declarations in (("old", edit.before), ("new", edit.after)):
        header = tmp_path / f"{side}.hpp"
        header.write_text(declarations)
        for target in (client_target, *stable_clients):
            client = subprocess.run(
                [clang, "-std=c++17", "-x", "c++", "-fsyntax-only", "-"],
                input=f'#include "{header}"\n'
                + edit.client.replace(client_target, target),
                text=True,
                capture_output=True,
                check=False,
            )
            assert (client.returncode == 0) == (
                side == "old" or target != client_target
            )
        snapshot = tmp_path / f"{side}.json"
        subprocess.run(
            abicheck_command(
                "dump",
                "--depth",
                "headers",
                "-H",
                str(header),
                "--set",
                "compile.frontend=clang",
                "--set",
                "compile.lang=c++",
                "-o",
                str(snapshot),
            ),
            check=True,
        )
        snapshots.append(snapshot)
        types = json.loads(snapshot.read_text())["sections"]["types"]["payload"][
            "types"
        ]
        assert {r["name"] for r in types if r["name"].startswith("S<")} == owners
    output = tmp_path / "compare.json"
    compared = subprocess.run(
        abicheck_command(
            "compare",
            *map(str, snapshots),
            "-o",
            f"json={output}",
        ),
        check=False,
    )
    payload = json.loads(output.read_text())
    if edit_name == "explicit-dependent-enum-value":
        assert compared.returncode == 4
        assert payload["verdict"] == "BREAKING"
    assert [
        (row["kind"], row["symbol"])
        for row in payload["changes"]
        if row["kind"] == "type_field_removed"
    ] == [("type_field_removed", removed_owner)]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("helper", "type_argument"),
    [
        ("template<int N> struct Value {};", "Value<I + 1>"),
        ("template<int Width> using Value = _BitInt(Width + 1);", "Value<I>"),
    ],
    ids=["nested-expression", "bitint-width-expression"],
)
def test_nested_scalar_expression_is_not_reported_as_a_forwarded_binding(
    tmp_path, helper, type_argument
):
    if shutil.which("clang++") is None:
        pytest.skip("requires clang++")
    header = tmp_path / "expression.hpp"
    header.write_text(
        f"{helper}\n"
        "template<class T, int K> struct Node {};\n"
        f"template<int I> struct Node<{type_argument}, I> {{ int member; }};\n"
    )
    snapshot = tmp_path / "expression.json"
    subprocess.run(
        abicheck_command(
            "dump",
            "--depth",
            "headers",
            "-H",
            str(header),
            "--set",
            "compile.frontend=clang",
            "--set",
            "compile.lang=c++",
            "-o",
            str(snapshot),
        ),
        check=True,
    )
    records = json.loads(snapshot.read_text())["sections"]["types"]["payload"]["types"]
    assert any(record["name"] == "Node" for record in records)
    assert not any(record["name"].startswith("Node<") for record in records)


def _assert_sibling_ownership(pattern, symbol, record, types):
    if pattern.name == "partial-macro-enable-if":
        assert symbol == (
            "Node<svs::Box<type-parameter-0-0>, "
            "std::enable_if_t<std::is_same_v<type-parameter-0-0, int>>>"
        )
        assert any(r["name"] == symbol.replace(", int>", ", char>") for r in types)
    elif pattern.name == "partial-forwarded-enum-parameter":
        assert symbol == "Node<non-type-parameter-0-0, type-parameter-0-1 *>"
        assert any(
            record["name"] == "Node<non-type-parameter-0-0, const type-parameter-0-1 *>"
            for record in types
        )
    elif pattern.name == "partial-deprecated-enum-parameter":
        assert symbol.startswith("Node<non-type-parameter-0-0, ")
        assert "Buffer<type-parameter-0-1, 1, void>" in symbol
        assert record["deprecated"] == pattern.deprecated
        assert any(
            candidate["name"] == symbol.replace(", 1, void>", ", 2, void>")
            for candidate in types
        )
    elif pattern.name == "partial-macro-bound-scalar":
        assert (
            symbol == "Node<svs::Box<type-parameter-0-0, non-type-parameter-0-1, void>>"
        )
        assert any(
            r["name"] == symbol.replace("<type-parameter", "<const type-parameter")
            for r in types
        )
    elif pattern.name == "partial-forwarded-scalar-template-template":
        assert symbol == "Node<1, template-parameter-0-0<int>>"
        assert any(r["name"] == "Node<2, template-parameter-0-0<int>>" for r in types)
    elif pattern.name == "partial-enable-if-boolean-literals":
        assert any(
            r["name"].startswith("Node<")
            and r["name"].endswith(
                "std::enable_if_t<non-type-parameter-0-1 == 3 && "
                "non-type-parameter-0-2 == true>>"
            )
            for r in types
        )
    elif pattern.name == "partial-member-scalar-alias-ancestor-qualification":
        assert symbol == (
            "Node<svs::traits::Box<svs::backend::Key, "
            "std::integral_constant<svs::Level, non-type-parameter-0-0>>>"
        )
        assert any(r["name"] == symbol.replace("::Key", "::Other") for r in types)
    elif pattern.name == "partial-member-scalar-alias-type-argument":
        assert symbol == (
            "Node<svs::Box<svs::Key, "
            "std::integral_constant<svs::Level, non-type-parameter-0-0>, "
            "type-parameter-0-1>>"
        )
        assert any(r["name"] == symbol.replace("::Key", "::Other") for r in types)
    elif pattern.name == "partial-applied-template-binder":
        assert any(r["name"] == symbol.replace("<void>", "<int>") for r in types)
    elif pattern.name == "partial-nested-record-default":
        assert symbol.endswith(", svs::Properties<>>>")
        assert any(
            r["name"] == symbol.replace("Properties<>", "Properties<void>")
            for r in types
        )
    elif pattern.name == "partial-nested-fixed-enum":
        assert symbol.endswith(", svs::Kind::image>>")
        assert any(r["name"] == symbol.replace("::image", "::device") for r in types)
    elif pattern.name == "partial-nested-deduced-pointer":
        assert symbol == "Node<svs::FunctionTag<auto-pointer-non-type-parameter-0-0>>"
        assert any(
            r["name"] == "Node<svs::ValueTag<auto-non-type-parameter-0-0>>"
            for r in types
        )
    elif pattern.name == "partial-mixed-character-packs":
        assert symbol == (
            "Node<svs::Values<0, non-type-parameter-0-0...>, "
            "svs::Tags<non-type-parameter-0-1...>, non-type-parameter-0-2...>"
        )
        assert any(r["name"] == symbol.replace("Values<0,", "Values<1,") for r in types)
    elif pattern.name.startswith("partial-type-pack-wrapped-"):
        value, tail = (
            (
                "unsigned int",
                "std::integral_constant<unsigned int, non-type-parameter-0-1>...",
            )
            if pattern.name.endswith("values")
            else (
                "svs::Mode",
                "std::integral_constant<svs::Scope, non-type-parameter-0-1>",
            )
        )
        assert (
            symbol
            == f"Node<int, std::integral_constant<{value}, non-type-parameter-0-0>, {tail}>"
        )
        assert any(
            r["name"] == symbol.replace("Node<int,", "Node<char,") for r in types
        )
    elif pattern.name.startswith("partial-member-scalar-alias"):
        suffixes = {
            "partial-member-scalar-alias": ((0, False),),
            "partial-member-scalar-alias-pack": ((0, False), (1, True)),
            "partial-member-scalar-alias-pack-prefix": ((0, False), (1, True)),
            "partial-member-scalar-alias-permuted": ((1, False), (0, False)),
        }
        values = [
            f"std::integral_constant<unsigned int, non-type-parameter-0-{slot}>"
            + ("..." if pack else "")
            for slot, pack in suffixes[pattern.name]
        ]
        assert symbol == f"Node<svs::Box<svs::Key, {', '.join(values)}>>"
        assert any(r["name"] == symbol.replace("svs::Key", "svs::Other") for r in types)
    elif pattern.name == "partial-nested-trailing-type-default":
        assert (
            symbol == "Node<svs::Box<type-parameter-0-0, non-type-parameter-0-1, void>>"
        )
        assert any(r["name"] == symbol.replace(", void>>", ", char>>") for r in types)
    else:
        assert symbol.endswith(f", {pattern.arguments.rsplit(' ', 1)[-1]}>")
        sibling_value = pattern.sibling.rsplit(" ", 1)[-1]
        assert any(
            candidate["name"].endswith(f", {sibling_value}>") for candidate in types
        )


def _rename_enable_if_parameters(pattern, declarations, side):
    if side == "new" and pattern.name.startswith("partial-enable-if-"):
        return declarations.replace("Size", "Length")
    return declarations


def _assert_specialization_owner(pattern, symbol):
    if pattern.name.startswith("partial-ext-vector-"):
        assert symbol == (
            "Node<type-parameter-0-0 __attribute__((ext_vector_type(non-type-parameter-0-1))), 0>"
        )
    if pattern.name in {"partial-scalar-pack-prefix", "partial-enum-pack-prefix"}:
        assert symbol == "Node<non-type-parameter-0-0, non-type-parameter-0-1...>"
    if pattern.name == "partial-forwarded-binary-template":
        assert symbol == (
            "Node<type-parameter-0-0, template-parameter-0-1<type, type>, "
            "type-parameter-0-2, type-parameter-0-3...>"
        )
    if pattern.name == "partial-forwarded-variadic-value-template":
        assert (
            symbol
            == "Node<void, template-parameter-0-0<auto...>, auto-non-type-parameter-0-1...>"
        )
    applied = {
        "partial-applied-template-binder": "Node<template-parameter-0-0<void>>",
        "partial-applied-template-scalar-binder": (
            "Node<template-parameter-0-0<std::integral_constant<int, non-type-parameter-0-1>>>"
        ),
        "partial-applied-variadic-template-binder": (
            "Node<template-parameter-0-0<auto-non-type-parameter-0-1...>, "
            "template-parameter-0-0<auto-non-type-parameter-0-2...>>"
        ),
    }
    if pattern.name in applied:
        assert symbol == applied[pattern.name]
    if pattern.name == "partial-macro-bound-enum":
        assert symbol == "Node<svs::Box<non-type-parameter-0-0>>"
    predicates = {
        "partial-enable-if-nested-trait-member": (
            "Ready<Tile<type-parameter-0-0, non-type-parameter-0-1>, "
            "type-parameter-0-0>::value"
        ),
        "partial-enable-if-converted-scalar": (
            "Ready<Tile<type-parameter-0-0, non-type-parameter-0-1>, "
            "type-parameter-0-0>::value"
        ),
        "partial-enable-if-conjunction": (
            "!std::is_same_v<type-parameter-0-0, void> && non-type-parameter-0-1 != 0"
        ),
        "partial-enable-if-boolean-literals": (
            "non-type-parameter-0-1 == 3 && non-type-parameter-0-2 == false && "
            "!detail::Known<type-parameter-0-0>::value"
        ),
    }
    if predicate := predicates.get(pattern.name):
        assert symbol.replace("svs::", "").endswith(f"std::enable_if_t<{predicate}>>")
    if pattern.name == "partial-enable-if-converted-scalar":
        assert "static_cast<unsigned int>(non-type-parameter-0-1)" in symbol


def _pattern_header(pattern, side):
    declarations = pattern.header(has_field=side == "old")
    if side == "old":
        return declarations
    if pattern.name in {"partial-forwarded-integer", "partial-array-bound"}:
        return declarations.replace("Extent", "Length")
    if pattern.name == "partial-constrained-type":
        return "\n" + declarations.replace(
            "Callable T> struct Node<T>", "Callable U> struct Node<U>"
        )
    if pattern.name == "partial-nested-size-alias":
        return "\n" + declarations.replace("Extent", "Length")
    replacements = {
        "partial-nested-deduced-pointer": ("Function>", "Target>"),
        "partial-nested-record-default": ("Box<T, N>", "Box<T, N, Properties<>>"),
        "partial-nested-fixed-enum": ("Kind::image>", "::svs::Kind::image>"),
        "partial-unsigned-max": (
            "Node<T, Max>",
            "Node<T, static_cast<unsigned long>(-1)>",
        ),
    }
    if replacement := replacements.get(pattern.name):
        return declarations.replace(*replacement)
    return declarations


@pytest.mark.integration
@pytest.mark.parametrize("pattern", PATTERNS, ids=lambda pattern: pattern.name)
def test_partial_specialization_field_loss_is_reported(tmp_path, pattern):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")

    snapshots = []
    for side in ("old", "new"):
        header = tmp_path / f"{side}.hpp"
        declarations = _pattern_header(pattern, side)
        if pattern.name == "partial-structural-value" and side == "new":
            declarations = (
                declarations.replace("class C,", "class Letter,")
                .replace("<C,", "<Letter,")
                .replace(" N,", " Width,")
                .replace(" N>", " Width>")
                .replace(" Key", " Value")
            )
        if pattern.name == "partial-enum-value" and side == "new":
            declarations = declarations.replace(
                "Node<flags::First, T>", "Node<static_cast<flags::Choice>(1), T>"
            )
        if pattern.name == "partial-bitint-width" and side == "new":
            declarations = declarations.replace("Count", "Width").replace("Size", "N")
        if pattern.name == "partial-nested-index-pack" and side == "new":
            declarations = declarations.replace("Slots", "Indices")
        if pattern.name == "partial-forwarded-template-template" and side == "new":
            declarations = declarations.replace("Port", "Adapter")
        if pattern.name == "partial-forwarded-template-template-pack" and side == "new":
            declarations = declarations.replace("Checks", "Requirements")
        if pattern.name == "partial-concrete-template-argument" and side == "new":
            declarations = "\n" + declarations.replace(
                "Node<left::Box,", "Node<::svs::left::Box,"
            )
        if pattern.name == "partial-direct-integer-pack" and side == "new":
            declarations = declarations.replace("Items", "Values")
        if (
            pattern.name
            in {"partial-forwarded-enum-parameter", "partial-nested-enum-parameter"}
            and side == "new"
        ):
            declarations = declarations.replace("Position", "Selected")
        if pattern.name == "partial-void-t-member" and side == "new":
            declarations = declarations.replace(
                "class T> struct Node<T, std::void_t<typename Traits<T>",
                "class Input> struct Node<Input, ::std::void_t<typename Traits<Input>",
            )
        if (
            pattern.name
            in {"partial-associated-concept-pack", "partial-variable-template-requires"}
            and side == "new"
        ):
            declarations = "\n" + declarations.replace("Items", "Elements")
        declarations = _rename_enable_if_parameters(pattern, declarations, side)
        header.write_text(declarations)
        client_source = f'#include "{header}"\n{pattern.client}'
        client = subprocess.run(
            [clang, "-std=c++20", "-x", "c++", "-fsyntax-only", "-"],
            input=client_source,
            text=True,
            capture_output=True,
            check=False,
        )
        assert (client.returncode == 0) == (side == "old"), client.stderr
        sibling_client = {
            "partial-direct-integer-pack": ("Node<0,", "Node<1,"),
            "partial-forwarded-template-template": ("svs::Tuple", "svs::OtherTuple"),
            "partial-nested-permuted-values": ("Cell<5, 3>, 3", "Cell<3, 5>, 3"),
            "partial-constrained-type": ("CallableClient", "SizedClient"),
            "partial-concept-type-pack": ("IntClient", "CharClient"),
            "partial-associated-concept-pack": (
                "Series<float>&, int>",
                "Series<float>&, char>",
            ),
            "partial-variable-template-requires": (
                "Series<float>&, int>",
                "Series<float>&, char>",
            ),
            "partial-enum-value": ("flags::First, int", "flags::Second, int"),
            "partial-bitint-width": ("detail::Signed<9>", "detail::Unsigned<9>"),
            "partial-overloaded-predicate-requires": ("Node<int>", "Node<char>"),
            "partial-structural-value": ('"a", void>', '"a", int>'),
            "partial-void-t-member": ("Node<svs::Client>", "Node<svs::Client, int>"),
            "partial-qualified-nested-type-pack": (
                "svs::left::Tuple",
                "svs::right::Tuple",
            ),
        }.get(pattern.name)
        if sibling_client:
            subprocess.run(
                [clang, "-std=c++20", "-x", "c++", "-fsyntax-only", "-"],
                input=client_source.replace(*sibling_client),
                text=True,
                capture_output=True,
                check=True,
            )
        snapshot = tmp_path / f"{side}.json"
        subprocess.run(
            abicheck_command(
                "dump",
                "--depth",
                "headers",
                "-H",
                str(header),
                "--set",
                "compile.frontend=clang",
                "--set",
                "compile.lang=c++",
                "--set",
                "compile.std=c++20",
                "-o",
                str(snapshot),
            ),
            check=True,
        )
        snapshots.append(snapshot)

    report = tmp_path / "compare.json"
    subprocess.run(
        abicheck_command(
            "compare",
            *map(str, snapshots),
            "-o",
            f"json={report}",
        ),
        check=False,
    )
    result = json.loads(report.read_text())
    assert result["verdict"] == "BREAKING"
    # One edit, one finding, whichever of the two comparisons made it.
    losses = [
        change
        for change in result["changes"]
        if change["kind"]
        in {"type_field_removed", "class_template_specialization_changed"}
    ]
    assert len(losses) == 1, losses
    (loss,) = losses
    assert loss["symbol"].removeprefix("svs::").startswith("Node<")
    before, after = (
        {
            record["name"]: [member["name"] for member in record["fields"]]
            for record in json.loads(side.read_text())["sections"]["types"]["payload"][
                "types"
            ]
        }
        for side in snapshots
    )
    (symbol,) = [
        name
        for name, members in before.items()
        if name.startswith("Node<")
        and "removed" in members
        and "removed" not in after.get(name, ["removed"])
    ]
    _assert_specialization_owner(pattern, symbol)
    types = json.loads(snapshots[0].read_text())["sections"]["types"]["payload"][
        "types"
    ]
    record = next(record for record in types if record["name"] == symbol)
    assert record["entity_id"]["scope"] == [{"kind": "namespace", "name": "svs"}]
    if pattern.name == "partial-forwarded-integer":
        assert symbol.endswith(", non-type-parameter-0-1, false>")
    if pattern.name == "partial-forwarded-integers":
        assert symbol == (
            "Node<non-type-parameter-0-0, non-type-parameter-0-1, "
            "non-type-parameter-0-2, false>"
        )
    if pattern.name == "partial-forwarded-size-alias":
        assert symbol == "Node<int, non-type-parameter-0-0>"
    if pattern.name == "partial-array-bound":
        assert symbol == "Node<const type-parameter-0-0[non-type-parameter-0-1]>"
        assert any(
            record["name"] == "Node<type-parameter-0-0[non-type-parameter-0-1]>"
            for record in types
        )
    elif pattern.name == "partial-constrained-type":
        assert (
            symbol
            == "Node<type-parameter-0-0> requires svs::Callable<type-parameter-0-0>"
        )
        assert any(
            record["name"]
            == "Node<type-parameter-0-0> requires svs::Sized<type-parameter-0-0>"
            for record in types
        )
    elif pattern.name == "partial-concept-type-pack":
        assert (
            symbol
            == "Node<type-parameter-0-0> requires svs::Accepts<type-parameter-0-0, int>"
        )
        assert any(
            record["name"]
            == "Node<type-parameter-0-0> requires svs::Accepts<type-parameter-0-0, char>"
            for record in types
        )
    elif pattern.name == "partial-associated-concept-pack":
        args = "type-parameter-0-0, type-parameter-0-1..."
        assert symbol.endswith(f" requires (svs::Ready<svs::tags::Value, {args}>)")
        assert any(
            record["name"] == symbol.replace("svs::tags::Value", "svs::tags::Reference")
            for record in types
        )
    elif pattern.name == "partial-variable-template-requires":
        args = "type-parameter-0-0, type-parameter-0-1..."
        assert symbol.endswith(
            f" requires (svs::tags::applicable<svs::tags::Category(2), {args}>)"
        )
        assert any(
            record["name"] == symbol.replace("Category(2)", "Category(3)")
            for record in types
        )
    elif pattern.name == "partial-nested-permuted-values":
        first, second = "non-type-parameter-0-0", "non-type-parameter-0-1"
        assert f"Cell<{second}, {first}>, {first}>" in symbol
        assert any(
            f"Cell<{first}, {second}>, {first}>" in entry["name"] for entry in types
        )
    elif pattern.name == "partial-overloaded-predicate-requires":
        assert symbol.endswith(" requires (svs::tags::ready<type-parameter-0-0>())")
        assert any(
            record["name"] == symbol.replace("::ready<", "::alternate<")
            for record in types
        )
    elif pattern.name == "partial-nested-size-alias":
        assert "Buffer<type-parameter-0-0, non-type-parameter-0-1>" in symbol
    elif pattern.name == "partial-nested-index-pack":
        assert symbol.startswith("Node<std::integer_sequence<")
        assert symbol.endswith(", non-type-parameter-0-0...>>")
    elif pattern.name == "partial-bitint-width":
        width = "(non-type-parameter-0-0), type-parameter-0-1>"
        assert symbol == f"Node<_BitInt{width}"
        assert any(
            record["name"] == f"Node<unsigned _BitInt{width}" for record in types
        )
    elif pattern.name == "partial-structural-value":
        assert symbol == (
            "Node<svs::detail::Box<type-parameter-0-0, non-type-parameter-0-1, "
            "class-non-type-parameter-0-2, void>>"
        )
        assert any(
            record["name"] == symbol.replace(", void>>", ", int>>") for record in types
        )
    elif pattern.name == "partial-enum-value":
        assert symbol == "Node<svs::flags::Choice(1), type-parameter-0-0>"
        assert any(
            record["name"] == symbol.replace("Choice(1)", "Choice(2)")
            for record in types
        )
    elif pattern.name == "partial-nested-auto-value":
        assert symbol == "Node<svs::Const<auto-non-type-parameter-0-0>>"
    elif pattern.name == "partial-void-t-member":
        assert symbol == (
            "Node<type-parameter-0-0, std::void_t<typename Traits<type-parameter-0-0>::member>>"
        )
        assert any(
            record["name"] == "Node<type-parameter-0-0, int>" for record in types
        )
    elif pattern.name in {
        "partial-void-t-member-call",
        "partial-void-t-subscript",
        "partial-void-t-call-operator-address",
    }:
        expected = {
            "partial-void-t-member-call": "std::declval<type-parameter-0-0>().size()",
            "partial-void-t-subscript": "std::declval<type-parameter-0-0>().operator[](0)",
            "partial-void-t-call-operator-address": "&type-parameter-0-0::operator()",
        }
        assert (
            symbol
            == f"Node<type-parameter-0-0, std::void_t<decltype({expected[pattern.name]})>>"
        )
    elif pattern.name == "partial-qualified-nested-type-pack":
        assert symbol == "Node<svs::left::Tuple<type-parameter-0-0...>>"
        assert any(
            record["name"] == symbol.replace("::left::", "::right::")
            for record in types
        )
    elif pattern.name == "partial-nested-value-default":
        assert (
            symbol == "Node<svs::Box<type-parameter-0-0, non-type-parameter-0-1>, void>"
        )
    elif pattern.name == "partial-direct-integer-pack":
        assert symbol == "Node<0, non-type-parameter-0-0...>"
        assert any(
            record["name"] == "Node<1, non-type-parameter-0-0...>" for record in types
        )
    elif pattern.name == "partial-forwarded-template-template":
        assert (
            symbol == "Node<template-parameter-0-0, svs::Tuple<type-parameter-0-1...>>"
        )
        assert any(
            record["name"] == symbol.replace("::Tuple", "::OtherTuple")
            for record in types
        )
    elif pattern.name == "partial-nested-enum-parameter":
        assert symbol == (
            "Node<type-parameter-0-0, svs::Set<type-parameter-0-1, non-type-parameter-0-2>>"
        )
        assert any(
            record["name"] == symbol.replace("::Set", "::OtherSet") for record in types
        )
    elif pattern.name == "partial-forwarded-template-template-pack":
        # Apple Clang can omit `typename` in the unqualified spelling.
        assert symbol in {
            f"Node<type-parameter-0-0, {guard}<"
            "template-parameter-0-1<type-parameter-0-0>...>::type, "
            "template-parameter-0-1...>"
            for guard in ("typename VoidImpl", "VoidImpl", "svs::VoidImpl")
        }
        assert any(
            record["name"]
            == "Node<type-parameter-0-0, char, template-parameter-0-1...>"
            for record in types
        )
    elif pattern.name == "partial-concrete-template-argument":
        assert symbol == "Node<svs::left::Box, type-parameter-0-0>"
        assert any(
            record["name"] == "Node<svs::right::Box, type-parameter-0-0>"
            for record in types
        )
    elif pattern.name == "partial-unsigned-max":
        assert symbol == "Node<type-parameter-0-0, static_cast<unsigned long>(-1)>"
    elif pattern.sibling:
        _assert_sibling_ownership(pattern, symbol, record, types)
    assert "removed" in loss["description"]
