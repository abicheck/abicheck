"""Compiler-oracled declarator combinations and stable-symbol comparisons."""

import json
import platform
import shutil
import subprocess

import pytest

from abicheck.extract.headers.clang.pointer_depth import _pointer_depth
from abicheck.serialization import save_snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.parameter_interactions import BOUNDARIES, FORMS, parameter_cases
from abiforge.run.parameter_interactions import _compile_release, replay
from abiforge.run.single_factors import DRAFT, inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.parametrize("standard", DRAFT)
def test_every_spelling_has_an_executed_type_representative(standard):
    cases = parameter_cases(STANDARD_BY_NAME[standard].year)
    by_name = {case.name: case for case in cases}
    selected = {case.name for case in cases if case.selected}
    assert len(by_name) == len(cases)
    assert len(selected) < len(cases) / 2
    assert {case.family for case in cases if case.spelling_control} == set(FORMS)
    assert all(
        (rep.family, rep.old, rep.canonical, rep.same_type)
        == (case.family, case.old, case.canonical, case.same_type)
        and rep.name in selected
        and rep.new == rep.canonical
        for case in cases
        if (rep := by_name[case.representative])
    )
    for name, (before, after, since) in BOUNDARIES.items():
        if STANDARD_BY_NAME[standard].year >= since:
            assert {(case.old, case.new) for case in cases if case.family == name} == {
                (before, after),
                (after, before),
            }
            assert {f"{name}-0", f"{name}-1"} <= selected


def _require_linux_tools(*tools):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires Linux x86-64 Itanium C++ linkage")
    if missing := [tool for tool in tools if not shutil.which(tool)]:
        pytest.skip(f"requires {', '.join(missing)}")


@pytest.mark.parametrize(
    ("spelling", "depth"),
    [
        ("decltype(nullptr)", 0),
        ("decltype(nullptr) (*)[2]", 1),
        ("decltype(nullptr) (**)[2]", 2),
        ("decltype((value)) (&)[3]", 0),
        ("typeof(value) (*)(int *)", 1),
        ("_BitInt(64) *", 1),
    ],
)
def test_grouped_declarator_follows_a_parenthesized_type_specifier(spelling, depth):
    assert _pointer_depth(spelling) == depth


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("castxml", "clang"))
def test_compact_interactions_preserve_parameter_findings(tmp_path, backend):
    _require_linux_tools("g++", "nm", "castxml" if backend == "castxml" else "clang++")
    report = replay(tmp_path, "g++", "c++23", backend, reference=False)
    by_case = {row["case"]: row for row in report["rows"]}
    assert not {
        case: row["c_findings"]
        for case, row in by_case.items()
        if row["static"] in ("mismatch", "unavailable") or not row["import_attribution"]
    }
    for case in ("member-owner-0", "member-array-extent-0", "method-variadic-1"):
        assert by_case[case]["static"] == "matched"
        assert by_case[case]["c_findings"] == ["FUNC_PARAMS_CHANGED"]
    for case in ("callback-variadic-0", "callback-variadic-1"):
        assert by_case[case]["c_findings"] == ["FUNC_PARAMS_CHANGED"]
    unsupported = {
        r["family"] for r in by_case.values() if r["static"] == "unsupported"
    }
    assert unsupported == (
        {"callback-noexcept", "method-noexcept", "method-ref"}
        if backend == "castxml"
        else set()
    )


@pytest.mark.integration
def test_saved_castxml_parameter_changes_are_attributed_to_stable_exports(tmp_path):
    _require_linux_tools("g++", "castxml")
    examples = {
        "method-owner-1": "c_method_owner_1",
        "method-cv-0": "c_method_cv_0",
        "member-array-extent-0": "c_member_array_extent_0",
    }
    cases = tuple(
        case
        for case in parameter_cases(2023)
        if case.name in examples
        or (case.family == "method-member" and case.spelling_control)
    )
    flags = ["-std=c++23"]
    files = []
    for side in ("old", "new"):
        lib, header = _compile_release(
            tmp_path / side, "g++", flags, cases, old=side == "old"
        )
        path = tmp_path / f"{side}.json"
        save_snapshot(inspect(lib, header, "castxml", flags), path)
        files.append(path)
    report = tmp_path / "changes.json"
    comparison = subprocess.run(
        abicheck_command("compare", *files, "-o", f"json={report}"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert comparison.returncode == 4, comparison.stderr
    changes = json.loads(report.read_text())["changes"]
    assert {
        change["symbol"]
        for change in changes
        if change["symbol"].startswith("c_") and change["kind"] == "func_params_changed"
    } == set(examples.values())
