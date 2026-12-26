# SPDX-License-Identifier: Apache-2.0
"""Internal record layouts scored under explicit compatibility contracts."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.model import AbiSnapshot, RecordType, ScopeOrigin
from abicheck.serialization import load_snapshot, snapshot_to_json
from abiforge.model.debug_layout_contracts import (
    PUBLIC_RECORD_REEXPORT_CLIENT,
    PUBLIC_TEMPLATE_PARAMETER_CLIENT,
    PUBLIC_TEMPLATE_PARAMETER_PROVIDER,
    SELECTED_TEMPLATE_BASE_CLIENT,
    public_record_reexport_header,
    public_template_parameter_header,
    selected_template_base_header,
)

_CLANG = shutil.which("clang++")


@pytest.mark.skipif(
    sys.platform != "linux" or _CLANG is None, reason="requires Clang and ELF"
)
@pytest.mark.parametrize("partial", [False, True], ids=["primary", "partial"])
def test_hybrid_contract_keeps_by_value_record_from_public_using(
    tmp_path: Path,
    partial: bool,
) -> None:
    assert _CLANG is not None
    runner = CliRunner()
    binaries: dict[str, Path] = {}
    headers: dict[str, Path] = {}
    snapshots: list[Path] = []
    clang_options = [
        "--set",
        "compile.frontend=clang",
        "--set",
        "compile.lang=c++",
        "--set",
        "compile.std=c++17",
    ]
    for side in ("old", "new"):
        directory = tmp_path / side
        directory.mkdir()
        header = directory / "api.hpp"
        header.write_text(
            public_template_parameter_header(grow=side == "new", partial=partial)
        )
        source = directory / "api.cpp"
        source.write_text(PUBLIC_TEMPLATE_PARAMETER_PROVIDER)
        client = directory / "client.cpp"
        client.write_text(PUBLIC_TEMPLATE_PARAMETER_CLIENT)
        compiled = subprocess.run(
            [_CLANG, "-std=c++17", "-fsyntax-only", str(client)],
            check=False,
            capture_output=True,
            text=True,
        )
        if side == "old":
            assert compiled.returncode == 0, compiled.stderr
        else:
            assert compiled.returncode != 0 and "frozen value layout" in compiled.stderr
        library = directory / "libapi.so"
        subprocess.run(
            [
                _CLANG,
                "-std=c++17",
                "-g",
                "-O0",
                "-shared",
                "-fPIC",
                str(source),
                "-o",
                str(library),
            ],
            check=True,
            capture_output=True,
        )
        binary_snapshot = directory / "snapshot.json"
        dump = runner.invoke(
            main,
            [
                "dump",
                str(library),
                "-H",
                str(header),
                *clang_options,
                "-o",
                str(binary_snapshot),
            ],
        )
        assert dump.exit_code == 0, dump.output
        debug = load_snapshot(binary_snapshot).declarations.debug_layout
        assert debug is not None and debug.function_signatures is not None
        slot = debug.function_signatures["value_size"].params[0]
        assert slot.type_name == "Public"
        assert slot.record_by_value is not None
        assert slot.record_by_value.startswith("api::detail::Value<")
        assert slot.record_by_value in debug.structs
        assert (
            debug.function_signatures["opaque_size"].params[0].record_by_value is None
        )
        binaries[side] = library
        headers[side] = header
        snapshots.append(binary_snapshot)

    for label, inputs in (
        (
            "live",
            [
                str(binaries["old"]),
                str(binaries["new"]),
                "-H",
                f"old={headers['old']}",
                "-H",
                f"new={headers['new']}",
                *clang_options,
            ],
        ),
        ("stored", [str(path) for path in snapshots]),
    ):
        report = tmp_path / f"{label}.json"
        run = runner.invoke(
            main,
            ["compare", *inputs, "--contract", "public", "-o", f"json={report}"],
        )
        assert report.exists(), run.output
        payload = json.loads(report.read_text())
        assert payload["verdict"] == "BREAKING"
        assert any(
            change["kind"] == "struct_size_changed"
            and "api::detail::Value<" in change["symbol"]
            for change in payload["changes"]
        )
        assert not any(
            change["kind"] == "struct_size_changed"
            and "api::detail::Opaque<" in change["symbol"]
            for change in payload["changes"]
        )


def test_all_contract_keeps_internal_layout_churn(tmp_path: Path) -> None:
    old, new = (
        AbiSnapshot(
            library="libfoo.so",
            version=version,
            types=[
                RecordType(
                    name="ns::detail::Internal",
                    kind="struct",
                    size_bits=size,
                    origin=ScopeOrigin.PUBLIC_HEADER,
                )
            ],
        )
        for version, size in (("old", 64), ("new", 128))
    )
    old_path, new_path = tmp_path / "old.json", tmp_path / "new.json"
    old_path.write_text(snapshot_to_json(old))
    new_path.write_text(snapshot_to_json(new))
    runner = CliRunner()
    for mode, verdict in (("public", "NO_CHANGE"), ("all", "BREAKING")):
        report = tmp_path / f"{mode}.json"
        run = runner.invoke(
            main,
            [
                "compare",
                str(old_path),
                str(new_path),
                "--contract",
                mode,
                "-o",
                f"json={report}",
            ],
        )
        assert report.exists(), run.output
        payload = json.loads(report.read_text())
        assert payload["verdict"] == verdict
        if mode == "all":
            assert any(
                change["kind"] == "type_size_changed" for change in payload["changes"]
            )


@pytest.mark.skipif(_CLANG is None, reason="requires Clang")
def test_public_using_exposes_only_its_exact_template_target(tmp_path: Path) -> None:
    assert _CLANG is not None
    runner = CliRunner()
    paths: list[str] = []
    for side in ("old", "new"):
        directory = tmp_path / side
        directory.mkdir()
        header = directory / "api.hpp"
        header.write_text(public_record_reexport_header(remove=side == "new"))
        client = directory / "client.cpp"
        client.write_text(PUBLIC_RECORD_REEXPORT_CLIENT)
        compiled = subprocess.run(
            [_CLANG, "-std=c++17", "-fsyntax-only", str(client)],
            check=False,
            capture_output=True,
            text=True,
        )
        if side == "old":
            assert compiled.returncode == 0, compiled.stderr
        else:
            assert compiled.returncode != 0 and "tracked" in compiled.stderr
        path = directory / "snap.json"
        run = runner.invoke(
            main,
            [
                "dump",
                "-H",
                str(header),
                "--set",
                "compile.frontend=clang",
                "--set",
                "compile.lang=c++",
                "--set",
                "compile.std=c++17",
                "-o",
                str(path),
            ],
        )
        assert run.exit_code == 0, run.output
        assert load_snapshot(path).public_record_reexports == {
            "sample::Record": "sample::detail::Record"
        }
        paths.append(str(path))

    report = tmp_path / "compare.json"
    run = runner.invoke(
        main, ["compare", *paths, "--contract", "public", "-o", f"json={report}"]
    )
    assert report.exists(), run.output
    payload = json.loads(report.read_text())
    assert payload["verdict"] == "BREAKING"
    kept = {
        (change["symbol"], change["contract_relevance"])
        for change in payload["changes"]
        if change["kind"] == "type_field_removed"
    }
    assert kept == {("sample::detail::Record", "IN_CONTRACT")}
    excluded = {
        (change["symbol"], change["contract_relevance"])
        for change in payload["surface_scope"]["out_of_surface_changes"]
        if change["kind"] == "type_field_removed"
    }
    assert excluded == {("sample::impl::Record", "PROVEN_OUT_OF_CONTRACT")}


@pytest.mark.skipif(_CLANG is None, reason="requires Clang")
@pytest.mark.parametrize(
    ("use_default", "include_witness"),
    [(False, True), (True, True), (True, False)],
    ids=["written-base", "alias", "automatic-witness"],
)
def test_public_template_reaches_only_the_base_pattern_selected_by_clang(
    tmp_path: Path,
    use_default: bool,
    include_witness: bool,
) -> None:
    assert _CLANG is not None
    expected = (
        "sample::detail::Base<type-parameter-0-0, non-type-parameter-0-1, "
        "sample::detail::Mode<true>>"
    )
    runner = CliRunner()
    paths: list[str] = []
    for side in ("old", "new"):
        directory = tmp_path / side
        directory.mkdir()
        header = directory / "api.hpp"
        header.write_text(
            selected_template_base_header(
                remove=side == "new",
                use_default=use_default,
                include_witness=include_witness,
            )
        )
        client = directory / "client.cpp"
        client.write_text(SELECTED_TEMPLATE_BASE_CLIENT)
        compiled = subprocess.run(
            [_CLANG, "-std=c++17", "-fsyntax-only", str(client)],
            check=False,
            capture_output=True,
            text=True,
        )
        if side == "old":
            assert compiled.returncode == 0, compiled.stderr
        else:
            assert compiled.returncode != 0 and "frozen base layout" in compiled.stderr
        path = directory / "snap.json"
        run = runner.invoke(
            main,
            [
                "dump",
                "-H",
                str(header),
                "--set",
                "compile.frontend=clang",
                "--set",
                "compile.lang=c++",
                "--set",
                "compile.std=c++17",
                "-o",
                str(path),
            ],
        )
        assert run.exit_code == 0, run.output
        snap = load_snapshot(path)
        record = snap.type_by_name("sample::detail::Range")
        assert record is not None and record.instantiated_base_patterns == (expected,)
        written = "Base<T, N>" if use_default else "Base<T, N, Mode<true>>"
        assert record.resolved_bases() == [written]
        paths.append(str(path))

    report = tmp_path / "compare.json"
    run = runner.invoke(
        main, ["compare", *paths, "--contract", "public", "-o", f"json={report}"]
    )
    assert report.exists(), run.output
    payload = json.loads(report.read_text())
    assert payload["verdict"] == "BREAKING"
    # The pattern, and the base of the specialization a client can name.
    pattern = expected.removeprefix("sample::detail::")
    # Its name leaves out an argument that equals the template's default.
    name = "Base<int, 2>" if use_default else "Base<int, 2, sample::detail::Mode<true>>"
    concrete = [name] if include_witness else []
    kept = {
        c["symbol"]: c["contract_relevance"]
        for c in payload["changes"]
        if c["kind"] == "type_field_removed"
    }
    assert kept == dict.fromkeys([*concrete, pattern], "IN_CONTRACT")
    (excluded,) = [
        c
        for c in payload["surface_scope"]["out_of_surface_changes"]
        if c["kind"] == "type_field_removed"
    ]
    assert excluded["symbol"] == pattern.replace("Mode<true>", "Mode<false>")
    assert excluded["contract_relevance"] == "PROVEN_OUT_OF_CONTRACT"


@pytest.mark.skipif(_CLANG is None, reason="requires Clang")
def test_rejected_automatic_base_witness_does_not_change_the_header_dump(
    tmp_path: Path,
) -> None:
    header = tmp_path / "api.hpp"
    header.write_text(
        selected_template_base_header(
            remove=False, use_default=True, include_witness=False, reject_sample=True
        )
    )
    snapshot = tmp_path / "snap.json"
    run = CliRunner().invoke(
        main,
        [
            "dump",
            "-H",
            str(header),
            "--set",
            "compile.frontend=clang",
            "--set",
            "compile.lang=c++",
            "--set",
            "compile.std=c++17",
            "-o",
            str(snapshot),
        ],
    )
    assert run.exit_code == 0, run.output
    observed = load_snapshot(snapshot)
    assert observed.public_record_reexports == {
        "sample::Range": "sample::detail::Range"
    }
    record = observed.type_by_name("sample::detail::Range")
    assert record is not None and record.instantiated_base_patterns is None
