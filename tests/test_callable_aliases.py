"""Native C++ type equality and alias findings through the comparison workflow."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys

import pytest

from abicheck.checker import compare
from abicheck.extract.headers.clang.nested_callable_aliases import (
    nested_callable_signature,
)
from abicheck.model import AbiSnapshot
from abicheck.storage.snapshot_codec import decode_snapshot, save_snapshot
from abiforge.run.callable_alias_chains import replay as replay_chains
from abiforge.run.callable_aliases import ALIAS_FINDINGS, _build, replay
from abiforge.run.callable_composed_declarators import (
    FUNCTION_AND_MEMBER_PROFILES,
    replay as replay_composed,
)
from abiforge.run.callable_conventions_and_depth import (
    Profile,
    callable_declarations,
    replay as replay_conventions_depth,
)
from abiforge.run.callable_sibling_indirections import replay as replay_siblings
from abiforge.run.callable_specializations_and_vectorcall import (
    OWNERS as SPECIALIZATION_OWNERS,
    replay as replay_specializations,
)
from abiforge.run.callable_template_arrays_and_depth import (
    OWNERS as TEMPLATE_OWNERS,
    replay as replay_template_depth,
)
from abiforge.run.deep_callable_aliases import replay as replay_deep
from abiforge.run.mixed_callable_slots import replay as replay_mixed
from abiforge.run.nested_callable_aliases import (
    check_alias_replay,
    replay as replay_nested,
)
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.parametrize(
    ("old", "new", "changed"),
    [
        ("int (*)(int) noexcept(0)", "int (*)(int)", False),
        ("int (Owner::*)(int) & noexcept(1)", "int (Owner::*)(int) & noexcept", False),
        ("int (*const)(int) noexcept(false)", "int (*)(int)", True),
        ("int (*)(int) noexcept(1)", "int (*)(int) noexcept(0)", True),
        (
            "int (*)(int) noexcept(sizeof(int) > 0)",
            "int (*)(int) noexcept(sizeof(int) == 0)",
            True,
        ),
        ("int (*)(int (*)() noexcept(1))", "int (*)(int (*)())", True),
    ],
)
def test_callable_aliases_from_legacy_snapshots(old, new, changed):
    before, after = (
        AbiSnapshot(
            library="libaliases.so", version="1", typedefs={"Callback": spelling}
        )
        for spelling in (old, new)
    )
    findings = compare(before, after).changes
    assert [
        (c.old_value, c.new_value)
        for c in findings
        if c.kind.name == "TYPEDEF_BASE_CHANGED"
    ] == ([(old, new)] if changed else [])


@pytest.mark.integration
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    "evaluated_noexcept", [False, True], ids=["literal", "evaluated"]
)
def test_callable_alias_findings_follow_compiler_type_equality(
    tmp_path, reduced, backend, evaluated_noexcept
):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay(
        tmp_path,
        "g++",
        "c++17",
        reduced=reduced,
        backend=backend,
        evaluated_noexcept=evaluated_noexcept,
    )
    assert report["scheduled_pairs_per_profile"] == (4 if reduced else 36)
    assert len(report["rows"]) == (34 if reduced else 226)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]

    if reduced:
        return
    settings = ["--set", f"compile.frontend={backend}", "--set", "compile.std=c++17"]
    libraries = [tmp_path / side / "libaliases.so" for side in ("old", "new")]
    headers = [library.with_name("api.hpp") for library in libraries]
    frozen = []
    for library, header in zip(libraries, headers, strict=True):
        path = library.with_name("snapshot.json")
        save_snapshot(inspect(library, header, backend, ["-std=c++17"]), path)
        frozen.append(path)
    live = [
        *libraries,
        "-H",
        f"old={headers[0]}",
        "-H",
        f"new={headers[1]}",
        *settings,
    ]
    expected = {
        (row["alias"], kind.lower())
        for row in report["rows"]
        for kind in row["expected"]
    }
    kinds = (
        {kind.lower() for kind in ALIAS_FINDINGS}
        if backend == "clang" and not evaluated_noexcept
        else {"typedef_base_changed"}
    )
    for inputs in (live, frozen):
        output = tmp_path / "report.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 4, proc.stderr
        changes = json.loads(output.read_text())["changes"]
        assert {
            (c["symbol"], c["kind"]) for c in changes if c["kind"] in kinds
        } == expected


@pytest.mark.integration
def test_castxml_distinguishes_scoped_aliases_and_unobserved_suffixes(tmp_path):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", "castxml")
    ):
        pytest.skip("requires ELF, GCC, Clang, nm and CastXML")
    (tmp_path / "owners.hpp").write_text("", encoding="utf-8")
    flags = ["-std=c++17"]
    before, after = (
        inspect(
            *_build(
                tmp_path / side,
                "g++",
                flags[0],
                [
                    f"namespace east {{ using Callback = int (*)(int) {east}; }}",
                    f"namespace west {{ typedef int (*Callback)(int) {west}; }}",
                ],
            ),
            "castxml",
            flags,
        )
        for side, east, west in (
            ("old", "noexcept", "noexcept(false)"),
            ("new", "noexcept(0)", ""),
        )
    )
    matches = [
        c
        for c in compare(before, after).changes
        if c.kind.name == "TYPEDEF_BASE_CHANGED"
    ]
    assert len(matches) == 1
    change = matches[0]
    assert change.entity_id is not None
    assert change.entity_id.scope[0].name == "east"
    assert (change.old_value, change.new_value) == (
        "int (*)(int) noexcept",
        "int (*)(int)",
    )

    path = tmp_path / "baseline.json"
    save_snapshot(before, path)
    document = json.loads(path.read_text())
    rows = document["sections"]["semantic_ir"]["payload"]["semantic_ir"]["occurrences"]
    for row in rows:
        row["entity"].pop("callable_alias_suffix", None)
        row["entity"].pop("nested_callable_alias_signature", None)
    legacy, _ = decode_snapshot(document)
    for old, new in ((legacy, after), (after, legacy)):
        assert not [
            c
            for c in compare(old, new).changes
            if c.kind.name == "TYPEDEF_BASE_CHANGED"
        ]


@pytest.mark.integration
def test_castxml_callable_member_aliases_follow_joint_lean_schedule(tmp_path):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", "castxml")
    ):
        pytest.skip("requires ELF, GCC, Clang, nm and CastXML")
    report = replay(
        tmp_path,
        "g++",
        "c++17",
        reduced=True,
        backend="castxml",
        member_combinations=True,
    )
    assert (
        report["reference_pairs_per_profile"],
        report["scheduled_pairs_per_profile"],
    ) == (324, 36)
    assert len(report["rows"]) == 82
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_alias_chains_match_compiler_oracle_and_saved_report(
    tmp_path, backend
):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay_chains(tmp_path, "g++", "c++17", backend, reduced=False)
    assert report["scheduled_pairs_per_profile"] == 64
    assert len(report["rows"]) == 256
    assert not report["controls"]
    assert not [row for row in report["rows"] if row["mismatches"]]
    expected = {
        name
        for row in report["rows"]
        if row["compiler_type_changed"]
        for name in row["aliases"]
    }

    frozen = []
    for side in ("old", "new"):
        directory = tmp_path / side
        path = directory / "snapshot.json"
        save_snapshot(
            inspect(
                directory / "libaliases.so",
                directory / "api.hpp",
                backend,
                ["-std=c++17"],
            ),
            path,
        )
        frozen.append(path)
    output = tmp_path / "changes.json"
    proc = subprocess.run(
        abicheck_command("compare", *frozen, "-o", f"json={output}"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 4, proc.stderr
    changes = json.loads(output.read_text())["changes"]
    assert {
        change["symbol"]
        for change in changes
        if change["kind"] == "typedef_base_changed"
    } == expected
    assert not any(
        change["symbol"] == "ControlAlias" and change["kind"] == "handle_type_changed"
        for change in changes
    )


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_alias_chain_preserves_top_level_pointer_cv(tmp_path, backend):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    (tmp_path / "owners.hpp").write_text("", encoding="utf-8")
    flag = "-std=c++17"
    releases = [
        _build(
            tmp_path / side,
            "g++",
            flag,
            ["using Root = int (*)(int);", f"using Outer = Root{cv};"],
        )
        for side, cv in (("old", " const"), ("new", ""))
    ]
    old, new = (inspect(*release, backend, [flag]) for release in releases)
    changes = [
        c for c in compare(old, new).changes if c.kind.name == "TYPEDEF_BASE_CHANGED"
    ]
    assert [c.symbol for c in changes] == ["Outer"]
    assert "const" in changes[0].old_value
    assert "const" not in changes[0].new_value


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_alias_comparison_preserves_opaque_handle_changes(tmp_path, backend):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, nm and {backend}")
    (tmp_path / "owners.hpp").write_text(
        "struct OldToken;\nstruct NewToken;\n", encoding="utf-8"
    )
    flag = "-std=c++17"
    old, new = (
        inspect(
            *_build(tmp_path / side, "g++", flag, [f"using Handle = {token} *;"]),
            backend,
            [flag],
        )
        for side, token in (("old", "OldToken"), ("new", "NewToken"))
    )
    assert [
        c.symbol
        for c in compare(old, new, pattern_verdicts=True).changes
        if c.kind.name == "HANDLE_TYPE_CHANGED"
    ] == ["Handle"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("evaluated", [False, True], ids=["literal", "evaluated"])
def test_older_snapshot_does_not_supply_callable_chain_evidence(
    tmp_path, backend, evaluated
):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    (tmp_path / "owners.hpp").write_text("", encoding="utf-8")
    flag = "-std=c++17"
    specifications = ("noexcept(Policy)",) * 2 if evaluated else ("noexcept", "")
    before, after = (
        inspect(
            *_build(
                tmp_path / side,
                "g++",
                flag,
                [
                    f"constexpr bool Policy = {value};",
                    f"using Root = int (*)(int) {spec};",
                    "using Outer = Root;",
                ],
            ),
            backend,
            [flag],
        )
        for side, value, spec in zip(
            ("old", "new"), ("true", "false"), specifications, strict=True
        )
    )

    def changed_outer(old, new):
        return any(
            c.symbol == "Outer" and c.kind.name == "TYPEDEF_BASE_CHANGED"
            for c in compare(old, new).changes
        )

    assert changed_outer(before, after)
    path = tmp_path / "old-without-chain-facts.json"
    save_snapshot(before, path)
    document = json.loads(path.read_text())
    rows = document["sections"]["semantic_ir"]["payload"]["semantic_ir"]["occurrences"]
    for row in rows:
        row["entity"].pop("callable_alias_suffix", None)
        row["entity"].pop("callable_alias_target", None)
        row["entity"].pop("nested_callable_alias_signature", None)
    legacy, _ = decode_snapshot(document)
    assert not changed_outer(legacy, after)
    assert not changed_outer(after, legacy)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_nested_callable_types_follow_the_compiler(tmp_path, backend, reduced):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay_nested(tmp_path, "g++", "c++17", backend, reduced=reduced)
    assert report["scheduled_pairs_per_profile"] == (16 if reduced else 64)
    assert len(report["rows"]) == (128 if reduced else 512)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]
    if reduced:
        return

    names = {row["alias"] for row in report["rows"]}
    expected = {row["alias"] for row in report["rows"] if row["expected"]}
    frozen = []
    snapshots = []
    for side in ("old", "new"):
        directory = tmp_path / side
        snapshot = inspect(
            directory / "libaliases.so", directory / "api.hpp", backend, ["-std=c++17"]
        )
        path = directory / "snapshot.json"
        save_snapshot(snapshot, path)
        frozen.append(path)
        snapshots.append(snapshot)
    output = tmp_path / "nested-changes.json"
    proc = subprocess.run(
        abicheck_command("compare", *frozen, "-o", f"json={output}"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 4, proc.stderr
    changes = {
        change["symbol"]: change
        for change in json.loads(output.read_text())["changes"]
        if change["kind"] == "typedef_base_changed" and change["symbol"] in names
    }
    assert set(changes) == expected
    displayed_types = [
        '#include "owners.hpp"',
        'namespace old {\n#include "old/api.hpp"\n}',
        'namespace newer {\n#include "new/api.hpp"\n}',
    ]
    for name, change in changes.items():
        displayed_types.extend(
            (
                f"static_assert(__is_same(old::{name}, {change['old_value']}));",
                f"static_assert(__is_same(newer::{name}, {change['new_value']}));",
            )
        )
    run(
        ["g++", "-std=c++17", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        tmp_path,
        "\n".join(displayed_types),
    )

    document = json.loads(frozen[0].read_text())
    occurrences = document["sections"]["semantic_ir"]["payload"]["semantic_ir"][
        "occurrences"
    ]
    for row in occurrences:
        row["entity"].pop("nested_callable_alias_signature", None)
    legacy, _ = decode_snapshot(document)
    nested_only = {
        row["alias"]
        for row in report["rows"]
        if row["expected"]
        and row["old"][0] == row["new"][0]
        and row["old"][2] == row["new"][2] == 1
    }
    assert len(nested_only) == 32
    for old, new in ((legacy, snapshots[1]), (snapshots[1], legacy)):
        assert nested_only.isdisjoint(
            change.symbol
            for change in compare(old, new).changes
            if change.kind.name == "TYPEDEF_BASE_CHANGED"
        )


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_mixed_callable_slots_follow_the_compiler(tmp_path, backend, reduced):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay_mixed(tmp_path, "g++", "c++17", backend, reduced=reduced)
    assert report["scheduled_pairs_per_profile"] == (49 if reduced else 196)
    assert len(report["rows"]) == (196 if reduced else 784)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]
    if reduced:
        return

    libraries = [tmp_path / side / "libaliases.so" for side in ("old", "new")]
    headers = [library.with_name("api.hpp") for library in libraries]
    frozen = []
    snapshots = []
    for library, header in zip(libraries, headers, strict=True):
        snapshot = inspect(library, header, backend, ["-std=c++17"])
        snapshots.append(snapshot)
        path = library.with_name("snapshot.json")
        save_snapshot(snapshot, path)
        frozen.append(path)
    live = [
        *libraries,
        "-H",
        f"old={headers[0]}",
        "-H",
        f"new={headers[1]}",
        "--set",
        f"compile.frontend={backend}",
        "--set",
        "compile.std=c++17",
    ]
    names = {row["alias"] for row in report["rows"]}
    expected = {row["alias"] for row in report["rows"] if row["expected"]}
    for index, inputs in enumerate((live, frozen)):
        output = tmp_path / f"mixed-changes-{index}.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 4, proc.stderr
        assert {
            change["symbol"]
            for change in json.loads(output.read_text())["changes"]
            if change["kind"] == "typedef_base_changed" and change["symbol"] in names
        } == expected

    name = next(
        row["alias"]
        for row in report["rows"]
        if row["alias"].startswith("Alias_0_0_")
        and row["old"] == (0, 1)
        and row["new"] == (3, 1)
    )
    document = json.loads(frozen[0].read_text())
    occurrences = document["sections"]["semantic_ir"]["payload"]["semantic_ir"][
        "occurrences"
    ]
    for row in occurrences:
        row["entity"].pop("nested_callable_alias_signature", None)
    legacy, _ = decode_snapshot(document)
    for old, new in ((legacy, snapshots[1]), (snapshots[1], legacy)):
        assert name not in {
            change.symbol
            for change in compare(old, new).changes
            if change.kind.name == "TYPEDEF_BASE_CHANGED"
        }


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_callable_sibling_indirections_follow_the_compiler(tmp_path, backend, reduced):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay_siblings(tmp_path, "g++", "c++17", backend, reduced=reduced)
    assert report["scheduled_pairs_per_profile"] == {
        "lvalue": 16 if reduced else 64,
        "rvalue": 16 if reduced else 64,
        "reference_category": 16 if reduced else 64,
        "pointee_cv": 16 if reduced else 64,
        "pointer_reference": 16 if reduced else 64,
        "parameter_cv": 4 if reduced else 64,
    }
    assert len(report["rows"]) == (336 if reduced else 1536)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]
    if reduced:
        return

    libraries = [tmp_path / side / "libaliases.so" for side in ("old", "new")]
    headers = [library.with_name("api.hpp") for library in libraries]
    frozen = []
    snapshots = []
    for library, header in zip(libraries, headers, strict=True):
        snapshot = inspect(library, header, backend, ["-std=c++17"])
        snapshots.append(snapshot)
        path = library.with_name("snapshot.json")
        save_snapshot(snapshot, path)
        frozen.append(path)
    live = [
        *libraries,
        "-H",
        f"old={headers[0]}",
        "-H",
        f"new={headers[1]}",
        "--set",
        f"compile.frontend={backend}",
        "--set",
        "compile.std=c++17",
    ]
    names = {row["alias"] for row in report["rows"]}
    expected = {row["alias"] for row in report["rows"] if row["expected"]}
    for index, inputs in enumerate((live, frozen)):
        output = tmp_path / f"sibling-changes-{index}.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert proc.returncode == 4, proc.stderr
        changes = {
            change["symbol"]: change
            for change in json.loads(output.read_text())["changes"]
            if change["kind"] == "typedef_base_changed" and change["symbol"] in names
        }
        assert set(changes) == expected

    displayed = [
        '#include "owners.hpp"',
        'namespace old {\n#include "old/api.hpp"\n}',
        'namespace newer {\n#include "new/api.hpp"\n}',
    ]
    for prefix in report["scheduled_pairs_per_profile"]:
        name = next(
            name for name in sorted(changes) if name.startswith(f"Alias_{prefix}_")
        )
        change = changes[name]
        displayed.extend(
            (
                f"static_assert(__is_same(old::{name}, {change['old_value']}));",
                f"static_assert(__is_same(newer::{name}, {change['new_value']}));",
            )
        )
    run(
        ["g++", "-std=c++17", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        tmp_path,
        "\n".join(displayed),
    )

    name = next(
        row["alias"]
        for row in report["rows"]
        if row["alias"].startswith("Alias_lvalue_0_0_")
        and row["old"] == (1, 0, 1)
        and row["new"] == (1, 1, 1)
    )
    document = json.loads(frozen[0].read_text())
    occurrences = document["sections"]["semantic_ir"]["payload"]["semantic_ir"][
        "occurrences"
    ]
    for row in occurrences:
        row["entity"].pop("nested_callable_alias_signature", None)
    legacy, _ = decode_snapshot(document)
    for old, new in ((legacy, snapshots[1]), (snapshots[1], legacy)):
        assert name not in {
            change.symbol
            for change in compare(old, new).changes
            if change.kind.name == "TYPEDEF_BASE_CHANGED"
        }


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_callable_composed_declarators_follow_the_compiler(tmp_path, backend, reduced):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay_composed(tmp_path, "g++", "c++17", backend, reduced=reduced)
    assert len(report["rows"]) == (520 if reduced else 2176)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_composed_declarators_preserve_qualifiers_and_report_valid_types(
    tmp_path, backend
):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    (tmp_path / "owners.hpp").write_text("#pragma once\nstruct Owner {};\n")
    fixed = "using Stable = int (*)(char);"
    before = [
        fixed,
        "using Matrix = int *[2][3];",
        "using Callback = int (*)(char);",
        "using Member = int (Owner::*)(char) const &;",
        "using Same = void (*)(const Matrix &, Stable);",
        "using SameDecay = void (*)(Stable, int[3]);",
        "using Cv = void (*)(const Matrix &, Stable);",
        "using DecayCv = void (*)(Stable, const int[3]);",
        "using Ref = void (*)(Callback &);",
        "using MemberRef = void (*)(Member const &);",
        "using Incomplete = void (*)(Stable, int (*)[3]);",
        "using Return = auto (*)(Stable) -> int (*const)[3];",
    ]
    after = [
        fixed,
        "using Matrix = int *[2][3];",
        "using Callback = int (*)(char) noexcept;",
        "using Member = int (Owner::*)(char) const & noexcept;",
        "using Same = void (*)(int *const (&)[2][3], Stable);",
        "using SameDecay = void (*)(Stable, int *);",
        "using Cv = void (*)(int *(&)[2][3], Stable);",
        "using DecayCv = void (*)(Stable, int[3]);",
        "using Ref = void (*)(Callback &);",
        "using MemberRef = void (*)(Member const &);",
        "using Incomplete = void (*)(Stable, int (*)[]);",
        "using Return = auto (*)(Stable) -> int (*const)[4];",
    ]
    expected = {"Cv", "DecayCv", "Ref", "MemberRef", "Incomplete", "Return"}
    equivalent = {"Same", "SameDecay"}
    checked = expected | equivalent
    findings = check_alias_replay(
        tmp_path,
        "g++",
        "-std=c++17",
        backend,
        before,
        after,
        dict.fromkeys(expected, True) | dict.fromkeys(equivalent, False),
    )
    assert findings & checked == expected

    _assert_composed_alias_reports(tmp_path, backend, expected, checked)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_function_reference_and_data_member_slots_follow_the_compiler(
    tmp_path, backend, reduced
):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay_composed(
        tmp_path,
        "g++",
        "c++17",
        backend,
        reduced=reduced,
        profiles=FUNCTION_AND_MEMBER_PROFILES,
    )
    assert len(report["rows"]) == (400 if reduced else 1792)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_function_reference_and_data_member_reports_compile(tmp_path, backend):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\nstruct Other {};\n"
    )
    unchanged = [
        "using Stable = int (*)(char);",
        "using Ref = void (*)(Function &);",
        "using Data = void (Owner::*)(Slot, Stable) const &;",
    ]
    before = [
        "using Function = int(char);",
        "using Slot = int Owner::*;",
        *unchanged,
        "using MemberArray = auto (*)(Stable) -> int (Owner::*)[3];",
        "using Adjusted = void (*)(int (char) noexcept);",
        "using MemberCv = void (*)(int Owner::*const, Stable);",
    ]
    after = [
        "using Function = int(char) noexcept;",
        "using Slot = int Other::*;",
        *unchanged,
        "using MemberArray = auto (*)(Stable) -> int (Owner::*)[4];",
        "using Adjusted = void (*)(int (*)(char) noexcept);",
        "using MemberCv = void (*)(int Owner::*, Stable);",
    ]
    expected = {"Ref", "Data", "MemberArray"}
    equivalent = {"Adjusted", "MemberCv"}
    checked = expected | equivalent
    findings = check_alias_replay(
        tmp_path,
        "g++",
        "-std=c++17",
        backend,
        before,
        after,
        dict.fromkeys(expected, True) | dict.fromkeys(equivalent, False),
    )
    assert findings & checked == expected
    _assert_composed_alias_reports(tmp_path, backend, expected, checked)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_template_arrays_and_three_callable_levels_follow_the_compiler(
    tmp_path, backend, reduced
):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay_template_depth(tmp_path, "g++", "c++17", backend, reduced=reduced)
    per_profile = {
        profile: sum(row["profile"] == profile for row in report["rows"])
        for profile in {row["profile"] for row in report["rows"]}
    }
    assert per_profile == {
        "template_array_ref": 64 if reduced else 256,
        "template_matrix_pointer": 64 if reduced else 256,
        "template_element_cv": 64 if reduced else 256,
        "template_decayed_extent": 8 if reduced else 128,
        "three_levels": 512 if reduced else 2048,
    }
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_template_array_and_third_callable_level_reports_compile(tmp_path, backend):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    (tmp_path / "owners.hpp").write_text(TEMPLATE_OWNERS, encoding="utf-8")
    shared = [
        "using Stable = int (*)(char);",
        "template<unsigned N> using Row = ApiArray<N>;",
        "using Extent = void (*)(Stable, const Buffer &);",
        "using Element = auto (*)(Stable) -> Typed &;",
        "using Middle = int (*)(Leaf);",
        "using Depth = auto (Owner::*)(short) const & -> Middle;",
        "using LeafArray = int (*)(const Buffer &);",
        "using MiddleArray = auto (*)(int) -> LeafArray;",
        "using DepthArray = void (*)(MiddleArray);",
        "using SameMiddle = auto (*)(int) -> SameLeaf;",
        "using SameDepthArray = void (*)(SameMiddle);",
    ]
    before = [
        "using Buffer = ApiArray<3>;",
        "using Typed = ApiBlock<const int *>;",
        "using Leaf = int (Owner::*)(char) const &;",
        "using SameLeaf = int (*)(const ApiArray<3> &);",
        *shared,
        "using SameArray = void (*)(Stable, Row<3> &);",
        "using Adjusted = void (*)(Stable, ApiArray<3>);",
    ]
    after = [
        "using Buffer = ApiArray<4>;",
        "using Typed = ApiBlock<int *const>;",
        "using Leaf = int (Owner::*)(char) const & noexcept;",
        "using SameLeaf = int (*)(const int (&)[3]);",
        *shared,
        "using SameArray = void (*)(Stable, int (&)[3]);",
        "using Adjusted = void (*)(Stable, int *);",
    ]
    expected = {"Extent", "Element", "Depth", "DepthArray"}
    equivalent = {"SameArray", "Adjusted", "SameDepthArray"}
    checked = expected | equivalent
    findings = check_alias_replay(
        tmp_path,
        "g++",
        "-std=c++17",
        backend,
        before,
        after,
        dict.fromkeys(expected, True) | dict.fromkeys(equivalent, False),
    )
    assert findings & checked == expected
    _assert_composed_alias_reports(tmp_path, backend, expected, checked)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_calling_conventions_and_four_levels_follow_the_compiler(
    tmp_path, backend, reduced
):
    if (
        sys.platform != "linux"
        or platform.machine() != "x86_64"
        or not all(shutil.which(tool) for tool in ("g++", "clang++", "nm", backend))
    ):
        pytest.skip(f"requires x86-64 Linux, GCC, Clang, nm and {backend}")
    report = replay_conventions_depth(
        tmp_path, "g++", "c++17", backend, reduced=reduced
    )
    expected = 576 if reduced else 2624
    assert len(report["rows"]) == expected
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_calling_convention_and_fourth_level_reported_types_compile(tmp_path, backend):
    if (
        sys.platform != "linux"
        or platform.machine() != "x86_64"
        or not all(shutil.which(tool) for tool in ("g++", "clang++", "nm", backend))
    ):
        pytest.skip(f"requires x86-64 Linux, GCC, Clang, nm and {backend}")
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    shared = [
        "using Stable = int (__attribute__((ms_abi)) Owner::*)(char) const & noexcept;",
        "using Third = int (*)(Leaf);",
        "using Second = auto (*)(int) -> Third;",
        "using Fourth = void (*)(Second);",
        "using Same = void (*)(SameLeaf);",
    ]
    before = [
        "using Leaf = int (Owner::*)(char) const & noexcept;",
        "using SameLeaf = int (*)(char) noexcept;",
        *shared,
        "using OuterAbi = auto (*)(char) -> Stable;",
        "using SameOuter = auto (*)(char) -> Stable;",
    ]
    after = [
        "using Leaf = int (__attribute__((ms_abi)) Owner::*)(char) const & noexcept;",
        "using SameLeaf = int (__attribute__((sysv_abi)) *)(char) noexcept;",
        *shared,
        "using OuterAbi = auto (__attribute__((ms_abi)) *)(char) -> Stable;",
        "using SameOuter = auto (__attribute__((sysv_abi)) *)(char) -> Stable;",
    ]
    expected = {"Fourth", "OuterAbi"}
    equivalent = {"Same", "SameOuter"}
    checked = expected | equivalent
    findings = check_alias_replay(
        tmp_path,
        "g++",
        "-std=c++17",
        backend,
        before,
        after,
        dict.fromkeys(expected, True) | dict.fromkeys(equivalent, False),
    )
    assert findings & checked == expected
    _assert_composed_alias_reports(tmp_path, backend, expected, checked)


def test_callable_renderer_uses_a_work_stack_at_1200_levels():
    depth = 1200
    result = {"kind": "BuiltinType", "type": {"qualType": "int"}}
    node: dict[str, object] = {"kind": "BuiltinType", "type": {"qualType": "long"}}
    for _ in range(depth):
        node = {
            "kind": "PointerType",
            "inner": [
                {"kind": "FunctionProtoType", "cc": "cdecl", "inner": [result, node]}
            ],
        }
    alias = {"kind": "TypeAliasDecl", "inner": [node]}
    assert nested_callable_signature(alias) == "int (*)(" * depth + "long" + ")" * depth


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_deep_callable_aliases_follow_the_compiler(tmp_path, backend, reduced):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay_deep(tmp_path, "g++", "c++17", backend, reduced=reduced)
    for depth in (5, 8):
        depth_rows = [row for row in report["rows"] if row["depth"] == depth]
        assert sum(not row["joint"] for row in depth_rows) == 2 * (2 * depth + 1) * (
            1 if reduced else 4
        )
        assert sum(row["joint"] for row in depth_rows) == 8
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_deep_callable_reports_compile_with_multiple_prototype_operands(
    tmp_path, backend
):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    depth = 32
    profile = Profile(
        "alternating", tuple(level % 2 == 0 for level in range(depth - 1)), False
    )
    common = (
        "using Stable = int (*)(long);",
        "using Branch = auto (Owner::*)(short, Stable, Chain) const & -> Stable;",
    )
    before = [
        *callable_declarations("Chain", profile, (0,) * depth, 1, True, 0),
        *common,
    ]
    after = [
        *callable_declarations("Chain", profile, (0,) * (depth - 1) + (1,), 1, True, 0),
        *common,
    ]
    expected = {"Chain", "Branch"}
    checked = expected | {"Stable"}
    findings = check_alias_replay(
        tmp_path,
        "g++",
        "-std=c++17",
        backend,
        before,
        after,
        dict.fromkeys(expected, True) | {"Stable": False},
    )
    assert findings & checked == expected
    _assert_composed_alias_reports(tmp_path, backend, expected, checked)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    "vectorcall", [False, True], ids=["specializations", "vectorcall"]
)
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
def test_specialization_and_vectorcall_follow_the_compiler(
    tmp_path, backend, vectorcall, reduced
):
    cc = "clang++" if vectorcall else "g++"
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in (cc, "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, {cc}, Clang, nm and {backend}")
    if vectorcall and platform.machine() != "x86_64":
        pytest.skip("vectorcall oracle requires x86-64 Linux")
    report = replay_specializations(
        tmp_path, cc, "c++17", backend, reduced=reduced, vectorcall=vectorcall
    )
    full, compact = (576, 64) if vectorcall else (1280, 272)
    assert len(report["rows"]) == (compact if reduced else full)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    "vectorcall", [False, True], ids=["specializations", "vectorcall"]
)
def test_specialization_and_vectorcall_reported_types_compile(
    tmp_path, backend, vectorcall
):
    cc = "clang++" if vectorcall else "g++"
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in (cc, "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, {cc}, Clang, nm and {backend}")
    if vectorcall and platform.machine() != "x86_64":
        pytest.skip("vectorcall oracle requires x86-64 Linux")
    (tmp_path / "owners.hpp").write_text(SPECIALIZATION_OWNERS, encoding="utf-8")
    shared = [
        "using Callback = int (*)(char);",
        "using Operand = void (*)(Callback, Slot);",
        "using MemberOwner = auto (*)(Callback) -> OwnerSlot;",
        "using TemplateArgument = auto (*)(Callback) -> BinderSlot *;",
        "using SameDefault = void (*)(Callback, DefaultSlot);",
    ]
    before = [
        "using Slot = api::Box<api::Signed> const &;",
        "using OwnerSlot = int api::Box<int>::*;",
        "using BinderSlot = api::Binder<api::First>;",
        "using DefaultSlot = api::Defaulted<int>;",
        *shared,
    ]
    after = [
        "using Slot = api::Box<long> const &;",
        "using OwnerSlot = int api::Box<long>::*;",
        "using BinderSlot = api::Binder<api::Second>;",
        "using DefaultSlot = api::Defaulted<int, 2>;",
        *shared,
    ]
    expected = {"Operand", "MemberOwner", "TemplateArgument"}
    equivalent = {"SameDefault"}
    if vectorcall:
        before += [
            "using VectorLeaf = int (Owner::*)(char) const & noexcept;",
            "using VectorOperand = void (*)(VectorLeaf, Slot);",
            "using Root = auto (*)(Callback) -> api::Box<int> *;",
            "using SameVector = void (*)(int (__vectorcall *)(char) noexcept);",
        ]
        after += [
            "using VectorLeaf = int (__attribute__((vectorcall)) Owner::*)(char) const & noexcept;",
            "using VectorOperand = void (*)(VectorLeaf, Slot);",
            "using Root = auto (__attribute__((vectorcall)) *)(Callback) -> api::Box<int> *;",
            "using SameVector = void (*)(int (__attribute__((vectorcall)) *)(char) noexcept);",
        ]
        expected.update(("VectorOperand", "Root"))
        equivalent.add("SameVector")
    checked = expected | equivalent
    findings = check_alias_replay(
        tmp_path,
        cc,
        "-std=c++17",
        backend,
        before,
        after,
        dict.fromkeys(expected, True) | dict.fromkeys(equivalent, False),
    )
    assert findings & checked == expected
    _assert_composed_alias_reports(tmp_path, backend, expected, checked, cc=cc)


def _assert_composed_alias_reports(tmp_path, backend, expected, checked, *, cc="g++"):
    libraries = [tmp_path / side / "libaliases.so" for side in ("old", "new")]
    headers = [library.with_name("api.hpp") for library in libraries]
    frozen = []
    for library, header in zip(libraries, headers, strict=True):
        path = library.with_name("snapshot.json")
        save_snapshot(inspect(library, header, backend, ["-std=c++17"]), path)
        frozen.append(path)
    live = [
        *libraries,
        "-H",
        f"old={headers[0]}",
        "-H",
        f"new={headers[1]}",
        "--set",
        f"compile.frontend={backend}",
        "--set",
        "compile.std=c++17",
    ]
    for index, inputs in enumerate((live, frozen)):
        output = tmp_path / f"composed-changes-{index}.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert proc.returncode == 4, proc.stderr
        changes = {
            row["symbol"]: row
            for row in json.loads(output.read_text())["changes"]
            if row["kind"] == "typedef_base_changed" and row["symbol"] in checked
        }
        assert set(changes) == expected
        statements = [
            '#include "owners.hpp"',
            'namespace before {\n#include "old/api.hpp"\n}',
            'namespace after {\n#include "new/api.hpp"\n}',
            *(
                f"static_assert(__is_same({side}::{name}, {change[field]}));"
                for name, change in sorted(changes.items())
                for side, field in (("before", "old_value"), ("after", "new_value"))
            ),
        ]
        run(
            [
                cc,
                "-std=c++17",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            tmp_path,
            "\n".join(statements),
        )
