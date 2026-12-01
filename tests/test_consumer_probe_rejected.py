"""A fixed consumer that stops compiling is observable in the paired matrices."""

import shutil

import pytest

from abicheck.diff_build_config import diff_matrix
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.workflows.findings import load_matrix_snapshot, write_matrix_snapshot
from abiforge.model.consumer_witnesses import PROJECT_CONTROLS, probe_manifest
from abiforge.model.single_factors import HEADERS

pytestmark = pytest.mark.integration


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
    expected = {f"{c}/client" for c in old.cxx_stds}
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
    ["body", "flags", "include", "driver_error", "timeout", "duplicate", "legacy"],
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
    elif difference == "timeout":
        result.error = "compilation timed out"
    elif difference == "duplicate":
        matrices[0].results.append(matrices[0].results[0])
    elif difference == "legacy":
        matrices[0].results[0].witness_digest = None
    assert not diff_matrix(*matrices)


def test_shared_parameter_artifact_retains_distinct_clients(tmp_path):
    import sys
    from pathlib import Path

    from abicheck.probe_harness import load_probe_spec
    from abiforge.model.single_factors import PARAMETERS
    from abiforge.run.single_factors import parameter_campaign

    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "nm", "castxml")
    ):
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
