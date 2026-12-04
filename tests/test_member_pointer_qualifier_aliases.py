"""Check how a frozen API client observes a member-pointer alias qualifier."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import CHECKER
from abiforge.run.member_pointer_qualifier_aliases import (
    EXPORT,
    QUALIFIER_ADDITION,
    QUALIFIER_CHANGE,
    SIGNATURE_CHANGE,
    Release,
    build,
    parameter_type,
    replay,
    source_client_accepts,
)
from abiforge.run.member_pointer_reference_aliases import Spelling
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_modern_clang


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    "shape",
    [
        "scalar",
        "scalar-lref",
        "scalar-rref",
        "array",
        "array-lref",
        "array-rref",
        "method",
        "method-lref",
        "method-rref",
    ],
)
def test_member_pointer_qualifier_alias_schedule(
    tmp_path: Path, backend: str, shape: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    compact_path = tmp_path / "compact"
    compact_path.mkdir()
    indirection = {"lref": "&", "rref": "&&"}.get(shape.rsplit("-", 1)[-1], "*")
    shapes = {
        "array_member": shape.startswith("array"),
        "method_member": shape.startswith("method"),
        "indirection": indirection,
    }
    reference = replay(tmp_path, "clang++", "c++20", backend, **shapes)
    compact = replay(
        compact_path,
        "clang++",
        "c++20",
        backend,
        reduced=True,
        **shapes,
    )
    states = 4 if shape.startswith("method") or indirection != "*" else 2
    assert (reference["compiled_releases"], reference["executed_scenarios"]) == (
        states * 3,
        (states * 3) ** 2,
    )
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (
        states,
        states**2,
    )
    assert reference["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    ("first", "second"),
    [
        pytest.param(Release(False), Release(True), id="scalar"),
        pytest.param(
            Release(False, indirection="&"),
            Release(True, indirection="&"),
            id="scalar-lref",
        ),
        pytest.param(
            Release(False, indirection="&&"),
            Release(True, indirection="&&"),
            id="scalar-rref",
        ),
        pytest.param(
            Release(False, Spelling.DIRECT, indirection="&"),
            Release(True, Spelling.DIRECT, indirection="&", field_type="Other"),
            id="scalar-lref-field",
        ),
        pytest.param(
            Release(True, indirection="&"),
            Release(False, indirection="&&"),
            id="scalar-ref-category",
        ),
        pytest.param(
            Release(False, array_extent=2), Release(True, array_extent=2), id="array"
        ),
        pytest.param(
            Release(False, array_extent=2, indirection="&"),
            Release(True, array_extent=2, indirection="&"),
            id="array-lref",
        ),
        pytest.param(
            Release(False, array_extent=2, indirection="&&"),
            Release(True, array_extent=2, indirection="&&"),
            id="array-rref",
        ),
        pytest.param(
            Release(False, array_extent=2, indirection="&"),
            Release(True, array_extent=3, indirection="&"),
            id="array-lref-bound",
        ),
        pytest.param(
            Release(True, array_extent=2, indirection="&"),
            Release(False, array_extent=2, indirection="&&"),
            id="array-ref-category",
        ),
        pytest.param(
            Release(False, method_const=True),
            Release(True, method_const=True),
            id="method-pointer",
        ),
        pytest.param(
            Release(False, method_const=False),
            Release(False, method_const=True),
            id="method-receiver",
        ),
        pytest.param(
            Release(False, method_const=False),
            Release(True, method_const=True),
            id="method-joint",
        ),
        pytest.param(
            Release(False, method_const=True, indirection="&"),
            Release(True, method_const=True, indirection="&"),
            id="method-lref",
        ),
        pytest.param(
            Release(False, method_const=True, indirection="&&"),
            Release(True, method_const=True, indirection="&&"),
            id="method-rref",
        ),
        pytest.param(
            Release(True, method_const=True, indirection="&"),
            Release(False, method_const=True, indirection="&&"),
            id="method-ref-category",
        ),
    ],
)
def test_member_pointer_qualifier_alias_live_and_saved(
    tmp_path: Path,
    backend: str,
    first: Release,
    second: Release,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    left, right = tmp_path / "left", tmp_path / "right"
    for path, release in ((left, first), (right, second)):
        snapshot = build(path, "clang++", "c++20", backend, release)
        save_snapshot(snapshot, path / "snapshot.json")
    for old, new, before, after in (
        (left, right, first, second),
        (right, left, second, first),
    ):
        category_changed = before.indirection != after.indirection
        if (
            category_changed
            or before.method_const != after.method_const
            or before.array_extent != after.array_extent
            or before.field_type != after.field_type
        ):
            kind, verdict, code = SIGNATURE_CHANGE, "BREAKING", 4
        elif before.qualified:
            kind, verdict, code = QUALIFIER_CHANGE, "API_BREAK", 2
        else:
            kind, verdict, code = QUALIFIER_ADDITION, "COMPATIBLE_WITH_RISK", 0
        if category_changed:
            # The const lvalue reference can bind the old rvalue. The mutable
            # rvalue reference cannot bind the old const lvalue.
            assert source_client_accepts(
                new, "clang++", "c++20", before, address=False
            ) == (before.indirection == "&&")
        live = [
            old / "libprobe.so",
            new / "libprobe.so",
            "-H",
            f"old={old / 'api.hpp'}",
            "-H",
            f"new={new / 'api.hpp'}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            "compile.std=c++20",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]
        saved = [old / "snapshot.json", new / "snapshot.json"]
        for route, inputs in (("live", live), ("saved", saved)):
            output = old / f"{route}.json"
            proc = subprocess.run(
                abicheck_command("compare", *inputs, "-o", f"json={output}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert proc.returncode == code, proc.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert report["verdict"] == verdict
            assert [
                (row["kind"], row["symbol"], row["old_value"], row["new_value"])
                for row in report["changes"]
            ] == [
                (
                    kind.lower(),
                    EXPORT,
                    parameter_type(before),
                    parameter_type(after),
                )
            ]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_array_member_pointer_qualification_keeps_bound_change(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    old = Release(False, array_extent=2)
    new = Release(True, array_extent=3)
    left, right = tmp_path / "old", tmp_path / "new"
    before = build(left, "clang++", "c++20", backend, old)
    after = build(right, "clang++", "c++20", backend, new)
    result = CHECKER.judge(before, after)
    assert result.verdict == "BREAKING"
    assert [
        (finding.kind, finding.old_value, finding.new_value)
        for finding in result.findings
        if finding.symbol == EXPORT
    ] == [("FUNC_PARAMS_CHANGED", parameter_type(old), parameter_type(new))]
    assert not source_client_accepts(right, "clang++", "c++20", old, address=False)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("alias", [False, True], ids=["direct", "alias"])
def test_qualifying_a_scalar_field_keeps_its_source_finding(
    tmp_path: Path, backend: str, alias: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    compiler = ["clang++", "-std=c++20", "-pedantic-errors", "-x", "c++", "-"]
    releases = []
    for name, cv in (("Mutable", ""), ("Const", "const ")):
        root = tmp_path / name
        root.mkdir()
        member_type = f"{cv}int api::D::*&"
        header = root / "api.hpp"
        header.write_text(
            "namespace api { struct D { int value{23}; const int other{23}; }; }\n"
            "using Mutable = int api::D::*&;\n"
            "using Const = const int api::D::*&;\n"
            f'extern "C" int {EXPORT}({name if alias else member_type});\n',
            encoding="utf-8",
        )
        library = root / "libprobe.so"
        run(
            [*compiler, "-shared", "-fPIC", "-s", "-o", library],
            root,
            '#include "api.hpp"\n'
            f"int {EXPORT}({member_type} slot) {{ return api::D{{}}.*slot; }}",
        )
        snapshot = inspect(
            library, header, backend, ["-std=c++20"], castxml_compiler="clang++"
        )
        releases.append((root, member_type, snapshot))
    for before, after in (releases, releases[::-1]):
        _, before_type, old = before
        new_root, after_type, new = after
        direct = run(
            [*compiler, "-fsyntax-only"],
            new_root,
            '#include "api.hpp"\n'
            f"int old_call({before_type} slot) {{ return {EXPORT}(slot); }}",
            check=False,
        )
        assert direct.returncode != 0
        result = CHECKER.judge(old, new)
        assert result.verdict == "API_BREAK", result.findings
        assert [
            (f.kind, f.symbol, f.old_value, f.new_value) for f in result.findings
        ] == [(QUALIFIER_CHANGE, EXPORT, before_type, after_type)]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("indirection", ["&", "&&"], ids=["lvalue", "rvalue"])
@pytest.mark.parametrize("shape", ["method", "array", "scalar"])
def test_adding_volatile_to_const_member_pointer_reference(
    tmp_path: Path,
    backend: str,
    indirection: str,
    shape: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    if shape == "scalar":
        member, member_type, read = "int value{23};", "int api::D::*{}", ""
    elif shape == "array":
        member, member_type, read = (
            "int value[2]{23, 22};",
            "int (api::D::*{})[2]",
            "[0]",
        )
    else:
        member, member_type, read = (
            "int value(int n) { return n; }",
            "int (api::D::*{})(int)",
            "(23)",
        )
    snapshots = []
    accepted = []
    for suffix in ("const", "const volatile"):
        root = tmp_path / suffix
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            f"namespace api {{ struct D {{ {member} }}; }}\n"
            f"using Field = {member_type.format('')};\n"
            f'extern "C" int {EXPORT}(Field {suffix}{indirection});\n',
            encoding="utf-8",
        )
        library = root / "libprobe.so"
        compiler = ["clang++", "-std=c++20", "-pedantic-errors", "-x", "c++", "-"]
        run(
            [*compiler, "-shared", "-fPIC", "-s", "-o", library],
            root,
            '#include "api.hpp"\n'
            + f"int {EXPORT}(Field {suffix}{indirection} slot) {{ return (api::D{{}}.*slot){read}; }}",
        )
        snapshots.append(
            inspect(
                library, header, backend, ["-std=c++20"], castxml_compiler="clang++"
            )
        )
        accepted.append(
            run(
                [*compiler, "-fsyntax-only"],
                root,
                '#include "api.hpp"\n'
                + f"int use_temporary() {{ return {EXPORT}(&api::D::value); }}",
                check=False,
            ).returncode
            == 0
        )
    result = CHECKER.judge(*snapshots)
    preserves_rvalue = indirection == "&&"
    assert accepted == [True, preserves_rvalue]
    assert result.verdict == (
        "COMPATIBLE_WITH_RISK" if preserves_rvalue else "API_BREAK"
    )
    assert [
        (finding.kind, finding.old_value, finding.new_value)
        for finding in result.findings
    ] == [
        (
            QUALIFIER_ADDITION if preserves_rvalue else QUALIFIER_CHANGE,
            member_type.format(f"const {indirection}"),
            member_type.format(f"const volatile {indirection}"),
        )
    ]
