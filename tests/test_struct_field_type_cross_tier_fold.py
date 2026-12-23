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
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind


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
        [
            sys.executable,
            "-m",
            "abicheck",
            "compare",
            *map(str, inputs),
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
        ],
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
