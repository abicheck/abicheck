# SPDX-License-Identifier: Apache-2.0
"""Use the same generated C ABI witnesses against the two header frontends."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.model.change_catalog.kinds import ChangeKind
from abiforge.model.c_abi_l2_inventory import OBLIGATIONS, SOURCE_REFERENCES
from abiforge.run.c_abi_l2 import FAMILIES, frontend_families, native_glibc_version, run
from abiforge.run.c_abi_l2_receipts import family_obligations


def test_linux_c_abi_l2_families_have_abi_obligations() -> None:
    assert set(family_obligations()) == set(FAMILIES)
    assert all(
        obligation.sources and set(obligation.sources) <= SOURCE_REFERENCES.keys()
        for obligation in OBLIGATIONS.values()
    )


def _need_tool(message: str) -> None:
    if (
        os.environ.get("ABICHECK_REQUIRE_C_ABI_L2") == "1"
        or os.environ.get("GITHUB_ACTIONS") == "true"
    ):
        pytest.fail(message)
    pytest.skip(message)


@pytest.mark.integration
@pytest.mark.skipif(
    native_glibc_version() is None,
    reason="ABI witnesses require native glibc Linux x86-64 LP64",
)
@pytest.mark.parametrize(
    ("family", "frontend"),
    [
        (family, frontend)
        for frontend in ("clang", "castxml", "gcc")
        for family in frontend_families(frontend)
    ],
)
def test_c_abi_l2_witnesses(tmp_path: Path, frontend: str, family: str) -> None:
    tools = {frontend} if frontend == "gcc" else {"clang", frontend}
    if frontend == "gcc":
        from abicheck.errors import SnapshotError
        from abicheck.extract.headers.gcc.discovery import find_plugin, resolve_compiler

        try:
            find_plugin(resolve_compiler("gcc"), "c")
        except SnapshotError as exc:
            _need_tool(str(exc))
    if family == "dependency_record":
        tools.add("c++")
    if family in {
        "dependency_weak_version",
        "dependency_shared_aliases",
        "dependency_weak_alias_interposition",
        "dependency_weak_version_interpose",
        "tls_model",
        "tls_desc",
        "tls_symbol_kind",
        "tls_object_alignment",
        "symbol_version_default",
        "object_storage_alias",
        "weak_object_storage_alias",
        "versioned_object_storage_alias",
        "tls_storage_alias",
        "versioned_weak_tls_alias",
        "dependency_object_shadow",
        "dependency_ifunc_shadow",
        "ifunc_to_object",
        "object_to_ifunc",
    }:
        tools.add("readelf")
    if family == "tls_desc":
        tools.add("gcc")
    if family in {"fortran_bridge", "fortran_descriptor", "fortran_complex_argument"}:
        tools.add("gfortran")
    if family in {"rust_bridge", "rust_aggregate_argument"}:
        tools.update(("rustc", "cbindgen"))
    for tool in tools:
        if not shutil.which(tool):
            _need_tool(f"requires {tool}")
    if family in {"go_bridge", "go_packet"}:
        go = shutil.which("go")
        if not go or not subprocess.run(
            [go, "version"], capture_output=True, check=False
        ).stdout.startswith(b"go version "):
            _need_tool("requires the Go compiler")
    receipt = run(tmp_path, frontend, (family,))
    assert receipt["abi"] == "sysv-amd64-lp64"
    assert receipt["libc"] == native_glibc_version()
    assert set(receipt["cases"]) == {
        f"{family}/{variant}" for variant in ("old", *FAMILIES[family])
    }
    assert receipt["inventory"]["tested_families"] == [family]

    if family == "preserved_signature_edits":
        changed = receipt["cases"][family + "/break"]
        assert changed["source_assignments"] == "rejected"
        assert changed["client_exit"] == 17
        assert changed["verdict"] == "API_BREAK"
        assert changed["signature_verdicts"] == dict.fromkeys(
            ("drop_last", "drop_sse", "word_arg", "word_result", "new_result"),
            "API_BREAK",
        )
    if family == "avx_vector_union_arrays":
        assert set(receipt["cases"][family + "/break"]["findings"]) == {
            ("calling_convention_changed", "entry")
        }
    if family in {
        "c23_typeof_callback_paths",
        "c23_typeof_array_paths",
        "c23_typeof_qualified_path",
    }:
        assert not receipt["cases"][family + "/control"]["findings"]
        changes = receipt["cases"][family + "/break"]["findings"]
        assert ("type_field_type_changed", "Packet") in changes
        if family != "c23_typeof_qualified_path":
            assert ("var_type_changed", "payload") in changes
            assert ("func_params_changed", "entry") in changes
    if family == "object_storage_alias":
        findings = receipt["cases"]["object_storage_alias/break"]["findings"]
        assert (ChangeKind.EXPORTED_OBJECT_ALIAS_CHANGED.value, "mirror") in findings
    if family == "dependency_needed":
        findings = receipt["cases"]["dependency_needed/break"]["findings"]
        assert (ChangeKind.RUNTIME_NEEDED_UNRESOLVED.value, "libbias.so") in findings

    if family == "trailing_parameter_call_preserved":
        candidate = tmp_path / family / "break"
        for filename in ("report.json", "report-live.json"):
            report = json.loads((candidate / filename).read_text())
            (axis,) = report["call_axis_shadow"]
            assert axis["symbol"] == "entry"
            assert axis["status"] == "preserved"
            assert axis["abi"] == "sysv_amd64"
            assert axis["disagreement"] is None
            assert axis["existing_verdict"] == "API_BREAK"
            assert report["exit"]["code"] == 2

    char_roots = {
        "plain_char_array_option": {"entry", "table"},
        "plain_char_callback_option": {"entry", "hook"},
        "plain_char_inline_callback_result": {"factory"},
        "plain_char_callback_array_option": {"packet"},
    }
    if family in char_roots:
        report = json.loads((tmp_path / family / "break" / "report.json").read_text())
        char = next(
            change
            for change in report["changes"]
            if change["kind"] == "char_signedness_changed"
        )
        assert char_roots[family] <= set(char["affected_symbols"])
