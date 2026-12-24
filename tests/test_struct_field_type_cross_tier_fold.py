"""The DWARF ``struct_field_type_changed`` folds into the AST lane's twin.

Bug class: one member retype was reported twice -- the DWARF layout diff's
``struct_field_type_changed`` beside the header lane's finding -- in two
shapes the edit corpus found: a *union* member (the AST kind is
``union_field_type_changed``, which the fold table did not list, and which
carried no ``field_name``), and an array member under the native gcc header
backend (``char [8]`` there, ``char[8]`` in DWARF). Oracle, on the inputs:
the DWARF finding is dropped iff an AST finding of an equivalent kind names
the same record and field with the same transition, spelling aside; a
genuinely different transition keeps both.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.compare.finding_dedup import deduplicate_ast_dwarf
from abicheck.model import AbiSnapshot, RecordType, TypeField
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.dwarf_facts import DwarfMetadata, FieldInfo, StructLayout
from abicheck.model.execution_cache import (
    REFERENCE_MODE_ENV_VAR,
    cache_stats,
    reset_cache_stats,
)
from abicheck.model.fact import Fact
from tests._abicheck_subprocess import abicheck_command, abicheck_env


def _dwarf(old: str, new: str) -> Change:
    return Change(
        kind=ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        symbol="rec::tag",
        description="dwarf",
        field_name="tag",
        old_value=old,
        new_value=new,
    )


def _ast(kind: ChangeKind, old: str, new: str) -> Change:
    return Change(
        kind=kind,
        symbol="rec",
        description="ast",
        field_name="tag",
        old_value=old,
        new_value=new,
    )


@pytest.mark.parametrize(
    "ast_kind",
    [ChangeKind.TYPE_FIELD_TYPE_CHANGED, ChangeKind.UNION_FIELD_TYPE_CHANGED],
)
@pytest.mark.parametrize(
    ("dwarf_t", "ast_t", "folds"),
    [
        (("float", "double"), ("float", "double"), True),
        (("char[8]", "char[16]"), ("char [8]", "char [16]"), True),
        (("char[8]", "char[16]"), ("char [ 8 ]", "char [ 16 ]"), True),
        (("char[8]", "char[16]"), ("char [8]", "char [32]"), False),
        (("float", "double"), ("float", "long double"), False),
        (
            ("Callback<void()>", "Callback<void(const Event&) >"),
            ("Callback<void ()>", "Callback<void (const Event &)>"),
            True,
        ),
        (
            ("Callback<void()>", "Callback<void(const Event&) >"),
            ("Callback<void ()>", "Callback<void (const Event & &)>"),
            False,
        ),
    ],
)
def test_dwarf_twin_folds_iff_the_ast_finding_states_the_same_transition(
    ast_kind: ChangeKind,
    dwarf_t: tuple[str, str],
    ast_t: tuple[str, str],
    folds: bool,
) -> None:
    dwarf, ast = _dwarf(*dwarf_t), _ast(ast_kind, *ast_t)
    kept = deduplicate_ast_dwarf([dwarf, ast])
    assert ast in kept
    assert (dwarf not in kept) is folds


@pytest.mark.parametrize(
    ("case", "folds"),
    [
        ("qualified", True),
        ("identity", True),
        ("conflicting_identity", False),
        ("missing_layout", False),
        ("odr_conflict", False),
        ("stale_transition", False),
    ],
)
def test_member_dedup_respects_evidence_in_each_snapshot(
    case: str, folds: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def snapshot(old: bool) -> AbiSnapshot:
        arg = "int" if old else "double"
        kind = f"Slot<{arg}>"
        header = f"actual::{kind}" if case != "identity" else f"Slot< {arg} >"
        identity = f"{'other' if case == 'conflicting_identity' and not old else 'actual'}::{kind}"
        field = TypeField(
            name="tag", type=header, type_identities_fact=Fact.present((identity,))
        )
        layout = StructLayout(
            "rec",
            8,
            fields=[
                FieldInfo("tag", kind, 0, 8, qualified_type_name=f"actual::{kind}"),
            ],
        )
        if case == "conflicting_identity" and not old:
            field = TypeField(name="tag", type=identity)
        return AbiSnapshot(
            library="libcase.so",
            version="1" if old else "2",
            from_headers=True,
            types=[RecordType(name="rec", kind="struct", fields=[field])],
            dwarf=None
            if case == "missing_layout" and not old
            else DwarfMetadata(
                structs={"rec": layout},
                has_dwarf=True,
                struct_odr_conflicts={"rec": [layout]}
                if case == "odr_conflict" and not old
                else {},
            ),
        )

    old, new = snapshot(True), snapshot(False)
    before, after = (snap.declarations.types[0].fields[0].type for snap in (old, new))
    dwarf = _dwarf("Slot<int>", "Slot<double>")
    ast = _ast(
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        before,
        "actual::Slot<float>" if case == "stale_transition" else after,
    )
    monkeypatch.delenv(REFERENCE_MODE_ENV_VAR, raising=False)
    optimized = deduplicate_ast_dwarf([dwarf, ast], old, new)
    monkeypatch.setenv(REFERENCE_MODE_ENV_VAR, "1")
    reset_cache_stats()
    reference = deduplicate_ast_dwarf([dwarf, ast], old, new)
    assert optimized == reference == ([ast] if folds else [dwarf, ast])
    if case == "qualified":
        for property_name in ("headers", "resolver"):
            name = f"abicheck.compare.qualified_field_transitions._Side.{property_name}"
            assert cache_stats()[name]["bypasses"] > 0


@pytest.mark.integration
@pytest.mark.parametrize(
    ("backend", "stale_header"), [("castxml", False), ("clang", False), ("clang", True)]
)
def test_function_type_field_transition_is_reported_once(
    tmp_path: Path, backend: str, stale_header: bool
) -> None:
    compiler = shutil.which("g++")
    if (
        not compiler
        or not shutil.which("castxml")
        or (backend == "clang" and not shutil.which("clang++"))
        or not sys.platform.startswith("linux")
    ):
        pytest.skip("needs Linux ELF, g++, and CastXML")

    inputs: list[Path] = []
    headers: list[Path] = []
    for side, signature in (("old", "void()"), ("new", "void(const Event&)")):
        directory = tmp_path / side
        directory.mkdir()
        header = directory / "api.hpp"
        header.write_text(
            "namespace wraps { template<class Signature> struct Callback { Signature* call; }; }\n"
            "namespace api { struct Event {};\n"
            f"struct Config {{ wraps::Callback<{signature}> callback; }}; }}\n"
            'extern "C" bool present(const api::Config&);\n',
            encoding="utf-8",
        )
        source = directory / "api.cpp"
        source.write_text(
            '#include "api.hpp"\nextern "C" bool present(const api::Config& cfg) '
            "{ return cfg.callback.call != nullptr; }\n",
            encoding="utf-8",
        )
        library = directory / "libapi.so"
        subprocess.run(
            [
                compiler,
                "-std=c++17",
                "-shared",
                "-fPIC",
                "-g",
                str(source),
                "-o",
                str(library),
            ],
            check=True,
            capture_output=True,
        )
        inputs.append(library)
        headers.append(header)

    if stale_header:
        changed = headers[1].read_text(encoding="utf-8")
        headers[1].write_text(changed.replace("wraps", "other"), encoding="utf-8")

    report = tmp_path / "report.json"
    result = subprocess.run(
        abicheck_command(
            "compare",
            *inputs,
            "--header",
            f"old={headers[0]}",
            "--header",
            f"new={headers[1]}",
            "--depth",
            "headers",
            "--set",
            f"compile.frontend={backend}",
            "-o",
            f"json={report}",
        ),
        env=abicheck_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 4, result.stderr
    document = json.loads(report.read_text(encoding="utf-8"))
    assert {"dwarf", "header"} <= set(document["evidence_tiers"])
    changes = [
        row
        for row in document["changes"]
        if "callback" in row["description"]
        and row["kind"] in {"type_field_type_changed", "struct_field_type_changed"}
    ]
    expected = {"type_field_type_changed"}
    if stale_header:
        expected.add("struct_field_type_changed")
    assert sorted(row["kind"] for row in changes) == sorted(expected)
