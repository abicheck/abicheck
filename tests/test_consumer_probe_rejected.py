"""A fixed consumer that stops compiling is observable in the paired matrices."""

import json
import shutil
import sys
from dataclasses import replace

import pytest

from abicheck.diff_build_config import diff_matrix
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.probe_matrix import Probe, ProbeConfiguration, ProbeSpec
from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.workflows.findings import load_matrix_snapshot, write_matrix_snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.consumer_witnesses import PROJECT_CONTROLS, probe_manifest
from abiforge.model.single_factors import HEADERS
from abiforge.model.static_assert_messages import PROBES, reason
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from formal.experiments.contract_assertions import build as build_contracts
from formal.experiments.static_assert_messages import build, check_pair
from tests._abicheck_subprocess import abicheck_command

pytestmark = pytest.mark.integration
_REQUIRES_ELF = pytest.mark.skipif(
    sys.platform != "linux", reason="builds ELF providers"
)


@pytest.mark.parametrize(
    ("profile", "diagnostic_format"), (("json", "json"), ("sarif", "sarif-stderr"))
)
@_REQUIRES_ELF
def test_gcc_structured_diagnostic_preserves_friend_access_rejection(
    tmp_path, profile, diagnostic_format
):
    compiler = "g++"
    if not all(shutil.which(tool) for tool in (compiler, "nm")):
        pytest.skip("requires GCC and binutils")
    flags = ("-std=c++17", f"-fdiagnostics-format={diagnostic_format}")
    support = run(
        [compiler, *flags, "-fsyntax-only", "-x", "c++", "-"], tmp_path, "", check=False
    )
    if support.returncode:
        pytest.skip(f"GCC does not accept {diagnostic_format} diagnostics")
    probe = Probe(
        "read",
        ("api.hpp",),
        "struct Reader { int read(Vault& v) { return v.value; } };",
    )
    releases = []
    for label, friend in (("old", "friend struct Reader;"), ("new", "")):
        root = tmp_path / label
        _, library = build_release(
            root,
            compiler,
            flags[0],
            f'extern "C" int anchor();\nclass Vault {{ int value = 0; {friend} }};\n',
        )
        matrix = run_probe_matrix(
            ProbeSpec(
                "read-value",
                (
                    ProbeConfiguration(
                        profile, compiler, flags, include_dirs=(str(root),)
                    ),
                ),
                (probe,),
                release_root=str(root),
            ),
            library_name=library.name,
            version=label,
            work_dir=root / "probes",
            snapshot=False,
        )
        releases.append((root, library, matrix))
    old, new = releases
    assert old[2].results[0].object_path
    assert new[2].results[0].error and "is private" in new[2].results[0].error
    expected = [(ChangeKind.CONSUMER_PROBE_REJECTED, f"{profile}/read")]
    assert [
        (change.kind, change.symbol) for change in diff_matrix(old[2], new[2])
    ] == expected

    given = parse_probe_spec(
        {
            "name": "diagnostics",
            "configurations": [
                {"id": profile, "compiler": compiler, "flags": list(flags)}
            ],
            "probes": [
                {"name": probe.name, "headers": list(probe.headers), "body": probe.body}
            ],
        }
    )
    assert given.configurations[0].flags == flags

    diagnostic = run(
        [compiler, *flags, "-I", new[0], "-fsyntax-only", "-x", "c++", "-"],
        new[0],
        probe.render(),
        check=False,
    )
    assert diagnostic.returncode == 1
    entries = json.loads(diagnostic.stderr)
    if profile == "json":
        assert entries[0]["locations"][0]["caret"]["line"] > 0
    else:
        first = entries["runs"][0]["results"][0]
        assert first["locations"][0]["physicalLocation"]["region"]["startLine"] > 0
    raw_error = "compilation failed (rc=1): " + diagnostic.stderr.strip()
    legacy = replace(new[2], results=[replace(new[2].results[0], error=raw_error)])
    assert [
        (change.kind, change.symbol) for change in diff_matrix(old[2], legacy)
    ] == expected

    report = tmp_path / "report.json"
    old_path, new_path = old[0] / "matrix.json", new[0] / "matrix.json"
    write_matrix_snapshot(old[2], old_path)
    write_matrix_snapshot(legacy, new_path)
    result = run(
        abicheck_command(
            "compare",
            old[1],
            new[1],
            "--build-info",
            f"old={old_path}",
            "--build-info",
            f"new={new_path}",
            "-o",
            f"json={report}",
        ),
        tmp_path,
        check=False,
    )
    assert result.returncode == 2, result.stderr
    data = json.loads(report.read_text())
    assert data["verdict"] == "API_BREAK"
    assert [(change["kind"], change["symbol"]) for change in data["changes"]] == [
        ("consumer_probe_rejected", f"{profile}/read")
    ]
    assert "is private" in data["changes"][0]["description"]

    if profile == "json":
        controls = [
            [
                {
                    **entries[0],
                    "message": "example.cpp:2: error: unlocated",
                    "locations": [],
                }
            ],
            [{**entries[0], "kind": "warning"}],
        ]
    else:
        controls = [
            {"version": "2.1.0", "runs": [{"results": [{**first, **edit}]}]}
            for edit in ({"locations": []}, {"level": "warning"})
        ]
    for control in controls:
        legacy.results[0].error = "compilation failed (rc=1): " + json.dumps(control)
        assert not diff_matrix(old[2], legacy)


@_REQUIRES_ELF
def test_gcc26_contracts_report_each_new_consumer_rejection(tmp_path):
    compiler = "g++-16"
    if not all(shutil.which(tool) for tool in (compiler, "nm")):
        pytest.skip("requires GCC 16 and binutils")
    old, new = (
        build_contracts(tmp_path / side, compiler, "c++26", state)
        for side, state in (
            ("old", (False, False, False, 0)),
            ("new", (True, True, True, 3)),
        )
    )
    for artifact in ("libprobe.so", "snapshot.json"):
        report = tmp_path / "contracts.json"
        report.unlink(missing_ok=True)
        result = run(
            abicheck_command(
                "compare",
                old[0].parent / artifact,
                new[0].parent / artifact,
                "--build-info",
                f"old={old[1]}",
                "--build-info",
                f"new={new[1]}",
                "-o",
                f"json={report}",
            ),
            tmp_path,
            check=False,
        )
        assert result.returncode == 2, result.stderr
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["verdict"] == "API_BREAK"
        assert {(c["kind"], c["symbol"]) for c in data["changes"]} == {
            ("consumer_probe_rejected", f"{profile}/{case}")
            for profile in ("text", "sarif")
            for case in ("before_call", "after_call", "in_body")
        }
        assert all(
            "api.hpp:" in c["description"] and "unavailable" in c["description"]
            for c in data["changes"]
        )


@pytest.mark.parametrize(
    "edit", [e for e in HEADERS if e.name in PROJECT_CONTROLS], ids=lambda e: e.name
)
def test_fixed_client_regression(tmp_path, edit):
    matrices = []
    for side, header in (("old", edit.before), ("new", edit.after)):
        root = tmp_path / side
        root.mkdir()
        (root / "api.hpp").write_text(header)
        for name, content in edit.include_files:
            (root / name).write_text(content)
        manifest = probe_manifest(edit, root)
        manifest["configurations"] = [
            c for c in manifest["configurations"] if shutil.which(c["compiler"])
        ]
        if not manifest["configurations"]:
            pytest.skip("requires GCC or Clang")
        result = run_probe_matrix(
            parse_probe_spec(manifest),
            library_name="lib",
            version=side,
            work_dir=root / "objects",
            snapshot=False,
        )
        path = root / "matrix.json"
        write_matrix_snapshot(result, path)
        matrices.append(load_matrix_snapshot(path))
    old, new = matrices
    expected = set() if edit.compatible else {f"{c}/client" for c in old.cxx_stds}
    assert {(c.kind, c.symbol) for c in diff_matrix(old, new)} == {
        (ChangeKind.CONSUMER_PROBE_REJECTED, name) for name in expected
    }
    assert not diff_matrix(new, old)
    for r in new.results:
        if r.probe_id == "client":
            r.witness_digest = None
    assert not diff_matrix(old, new)


@pytest.mark.parametrize(
    "difference",
    [
        "body",
        "flags",
        "include",
        "driver_error",
        "colored_driver_error",
        "timeout",
        "duplicate",
        "legacy",
    ],
)
def test_unmatched_or_failed_measurement_is_not_client_regression(tmp_path, difference):
    if not shutil.which("g++"):
        pytest.skip("requires GCC")
    edit = next(e for e in HEADERS if e.name == "using-overload")
    matrices = []
    for side in ("old", "new"):
        root = tmp_path / side
        root.mkdir()
        (root / "api.hpp").write_text(edit.before if side == "old" else edit.after)
        manifest = probe_manifest(edit, root)
        manifest["configurations"] = manifest["configurations"][:1]
        cfg = manifest["configurations"][0]
        if side == "new":
            if difference == "body":
                manifest["probes"][0]["body"] += "\n// different client"
            if difference == "flags":
                cfg["flags"].append("-Wall")
            if difference == "include":
                cfg["include_dirs"].append(str(root / "extra"))
        matrix = run_probe_matrix(
            parse_probe_spec(manifest),
            library_name="lib",
            version=side,
            work_dir=root / "obj",
            snapshot=False,
        )
        matrices.append(matrix)
    result = matrices[1].results[0]
    if difference == "driver_error":
        result.error = "compilation failed (rc=1): g++: error: invalid command option"
    elif difference == "colored_driver_error":
        result.error = "compilation failed (rc=1): g++: \x1b[31merror:\x1b[0m invalid command option"
    elif difference == "timeout":
        result.error = "compilation timed out"
    elif difference == "duplicate":
        matrices[0].results.append(matrices[0].results[0])
    elif difference == "legacy":
        matrices[0].results[0].witness_digest = None
    assert not diff_matrix(*matrices)


@pytest.mark.parametrize("compiler", ("clang++", "g++"))
@_REQUIRES_ELF
def test_colored_static_assert_message_retains_source_rejection(tmp_path, compiler):
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME["c++26"])
    if standard is None or shutil.which("nm") is None:
        pytest.skip("requires a C++26 compiler and binutils")
    flag = f"-std={standard}"
    available = run(
        [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        tmp_path,
        "struct M { constexpr int size() const { return 1; } "
        'constexpr const char* data() const { return "x"; } };\n'
        "static_assert(true, M{});\n",
        check=False,
    )
    if available.returncode:
        pytest.skip("requires constant-expression static assertion messages")

    old = build(tmp_path / "old", (True, True, 0), compiler, flag)
    new = build(tmp_path / "new", (False, True, 3), compiler, flag)
    equivalent = build(tmp_path / "equivalent", (False, True, 2), compiler, flag)
    assert check_pair(new, equivalent) == {"verdict": "NO_CHANGE", "findings": []}
    assert check_pair(old, new) == {
        "verdict": "API_BREAK",
        "findings": [("consumer_probe_rejected", "strict/first")],
    }

    # Older matrices can already contain a colored source headline when the
    # producing compiler retained it. Reuse the real diagnostic for this case.
    legacy = load_matrix_snapshot(new.matrix)
    actual = run(
        [
            compiler,
            flag,
            "-pedantic-errors",
            "-fdiagnostics-color=always",
            "-fsyntax-only",
            "-x",
            "c++",
            "-",
        ],
        new.matrix.parent,
        f'#include "api.hpp"\n{PROBES[0][1]}\n',
        check=False,
    )
    message = reason("first", 3)
    assert actual.returncode == 1
    headline = next(line for line in actual.stderr.splitlines() if message in line)
    assert "\x1b[" in headline
    legacy.results[0].error = f"compilation failed (rc=1): {headline}"
    older_matrix = new.matrix.parent / "colored.json"
    write_matrix_snapshot(legacy, older_matrix)

    output = tmp_path / "report.json"
    result = run(
        abicheck_command(
            "compare",
            old.abi,
            new.abi,
            "--build-info",
            f"old={old.matrix}",
            "--build-info",
            f"new={older_matrix}",
            "-o",
            f"json={output}",
        ),
        tmp_path,
        check=False,
    )
    report = json.loads(output.read_text())
    assert result.returncode == 2, report
    assert report["verdict"] == "API_BREAK"
    assert [(c["kind"], c["symbol"]) for c in report["changes"]] == [
        ("consumer_probe_rejected", "strict/first")
    ]
    description = report["changes"][0]["description"]
    assert "static assertion failed" in description and message in description
    assert "\x1b" not in description


@_REQUIRES_ELF
def test_shared_parameter_artifact_retains_distinct_clients(tmp_path):
    from pathlib import Path

    from abicheck.probe_harness import load_probe_spec
    from abiforge.model.single_factors import PARAMETERS
    from abiforge.run.single_factors import parameter_campaign

    if not all(shutil.which(tool) for tool in ("g++", "nm", "castxml")):
        pytest.skip("needs the Linux ELF single-factor toolchain")
    edits = tuple(e for e in PARAMETERS if e.name in {"bool", "alias"})
    broken, compatible = parameter_campaign(
        tmp_path, "g++", "c++17", "castxml", edits=edits
    )
    left, right = (Path(row["consumer_manifests"][1]) for row in (broken, compatible))
    assert left.parent == right.parent and left != right
    for row, rejected in ((broken, True), (compatible, False)):
        matrices = []
        for side, manifest in enumerate(row["consumer_manifests"]):
            path = tmp_path / manifest
            spec = load_probe_spec(path)
            assert spec.name == row["name"]
            matrix = run_probe_matrix(
                spec,
                library_name="probe",
                version=str(side),
                work_dir=tmp_path / f"objects-{side}-{row['name']}",
                snapshot=False,
            )
            gcc = next(r for r in matrix.results if r.configuration_id == "gcc")
            if side == 0 or not rejected:
                assert gcc.object_path and not gcc.error
            matrices.append(matrix)
        findings = {(c.kind, c.symbol) for c in diff_matrix(*matrices)}
        assert (
            (ChangeKind.CONSUMER_PROBE_REJECTED, "gcc/client") in findings
        ) == rejected
