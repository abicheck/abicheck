"""Compiler-oracled declarator combinations and stable-symbol comparisons."""

import json
import platform
import shutil
from dataclasses import replace

import pytest
from defusedxml.ElementTree import parse

from abicheck.checker import compare
from abicheck.dumper import dump
from abicheck.errors import SnapshotError
from abicheck.extract.headers.castxml import clang_semantics_join
from abicheck.extract.headers.castxml.callback_noexcept import resolve_callback_noexcept
from abicheck.extract.headers.clang.pointer_depth import _pointer_depth
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.storage import SECTIONS_KEY
from abicheck.storage.callable_alias_parameters import RESOLVED_CALLABLE_PARAMETERS
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.parameter_interactions import (
    BOUNDARIES,
    FORMS,
    callback_noexcept_case,
    member_pointer_case,
    parameter_cases,
)
from abiforge.run.parameter_interactions import _compile_release, replay
from abiforge.run.single_factors import DRAFT, inspect, run
from formal.experiments.callback_noexcept import replay as replay_callback_noexcept
from formal.experiments.member_pointer_qualifiers import (
    replay as replay_member_pointer_qualifiers,
)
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
        ("int Owner::*", 0),
        ("int Owner::*&&", 0),
        ("int Owner::**", 1),
        ("int (Owner::*const &)() const &&", 0),
    ],
)
def test_pointer_depth_respects_declarator_grouping_and_member_indirection(
    spelling, depth
):
    assert _pointer_depth(spelling) == depth


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("castxml", "clang"))
def test_compact_interactions_preserve_parameter_findings(tmp_path, backend):
    _require_linux_tools("g++", "nm", "clang++")
    if backend == "castxml":
        _require_linux_tools("castxml")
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
    for case in (
        "callback-variadic-0",
        "callback-variadic-1",
        "callback-noexcept-0",
        "callback-noexcept-1",
        "method-ref-0",
        "method-ref-1",
        "method-noexcept-0",
        "method-noexcept-1",
    ):
        assert by_case[case]["c_findings"] == ["FUNC_PARAMS_CHANGED"]


@pytest.mark.integration
def test_saved_castxml_parameter_changes_are_attributed_to_stable_exports(tmp_path):
    _require_linux_tools("g++", "castxml", "clang++")
    examples = {
        "method-owner-1": "c_method_owner_1",
        "method-cv-0": "c_method_cv_0",
        "member-array-extent-0": "c_member_array_extent_0",
        "callback-noexcept-0": "c_callback_noexcept_0",
        "method-ref-0": "c_method_ref_0",
        "method-noexcept-0": "c_method_noexcept_0",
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
    comparison = run(
        abicheck_command("compare", *files, "-o", f"json={report}"),
        tmp_path,
        check=False,
    )
    assert comparison.returncode == 4, comparison.stderr
    changes = json.loads(report.read_text())["changes"]
    assert {
        change["symbol"]
        for change in changes
        if change["symbol"].startswith("c_") and change["kind"] == "func_params_changed"
    } == set(examples.values())


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("castxml", "clang"))
def test_direct_callback_literal_spellings_preserve_type(tmp_path, backend):
    _require_linux_tools("g++", "nm", "clang++")
    if backend == "castxml":
        _require_linux_tools("castxml")
    result = replay_callback_noexcept(tmp_path, "g++", "c++17", backend, reduced=False)
    assert result["scheduled_cells"] == 16
    assert sum(row["exact_old_type"] for row in result["rows"]) == 8


@pytest.mark.integration
@pytest.mark.parametrize("missing", ("old", "new"))
@pytest.mark.parametrize(
    ("reader", "member"),
    (
        ("castxml-without-clang", False),
        ("castxml-without-clang", True),
        ("dwarf", False),
    ),
)
def test_missing_castxml_callback_specification_is_declined(
    tmp_path, monkeypatch, missing, reader, member
):
    _require_linux_tools("g++", "castxml", "clang++")
    flags = ["-std=c++17"]
    stable = "install"
    builds = []
    for side, spec in (("old", "noexcept(true)"), ("new", "noexcept")):
        work = tmp_path / side
        work.mkdir()
        header, library = work / "api.hpp", work / "libapi.so"
        parameter = (
            f"int (Owner::*callback)(int) & {spec}"
            if member
            else f"int (*callback)(int) {spec}"
        )
        signature = f'extern "C" int install({parameter})'
        owner = "struct Owner;\n" if member else ""
        header.write_text(f"{owner}{signature};\n", encoding="utf-8")
        result = "0" if member else "callback(42)"
        run(
            ["g++", *flags, "-g", "-fPIC", "-shared", "-x", "c++", "-", "-o", library],
            work,
            f'#include "api.hpp"\n{signature} {{ return {result}; }}\n',
        )
        builds.append((library, header))

    def unavailable(*args, **kwargs):
        raise SnapshotError("clang callback evidence unavailable")

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    files = tmp_path / "baseline.json", tmp_path / "fresh.json"
    for side, path, build in zip(("old", "new"), files, builds, strict=True):
        observed = side != missing
        if not observed and reader == "dwarf":
            snapshot = dump(build[0], [])
        else:
            with monkeypatch.context() as patch:
                if not observed:
                    patch.setattr(
                        clang_semantics_join, "clang_header_dump", unavailable
                    )
                snapshot = inspect(*build, "castxml", flags)
        save_snapshot(snapshot, path)
        param = load_snapshot(path).function_map[stable].params[0]
        assert param.callback_noexcept_observed is observed
        assert param.type.endswith(" noexcept") is observed

    if reader == "dwarf":
        # Compare the two inputs directly. The CLI selects binary depth when
        # only one side has headers and so already projects this slot out.
        result = compare(*(load_snapshot(path) for path in files))
        assert not result.changes
        assert any(
            entity == stable and "callback exception specification" in reason
            for detector in result.detector_results
            for entity, reason in detector.declined
        )
        return

    report = tmp_path / "changes.json"
    comparison = run(
        abicheck_command("compare", *files, "-o", f"json={report}"),
        tmp_path,
        check=False,
    )
    assert comparison.returncode == 0, comparison.stderr
    data = json.loads(report.read_text())
    assert data["changes"] == []
    reason = (
        "member function pointer qualifiers"
        if member
        else "callback exception specification"
    )
    assert any(
        decline["entity"] == stable and reason in decline["reason"]
        for detector in data["detectors"]
        for decline in detector["declined"]
    )


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("castxml", "clang"))
def test_top_level_callback_qualifier_preserves_noexcept_evidence(tmp_path, backend):
    _require_linux_tools("g++", "clang++")
    if backend == "castxml":
        _require_linux_tools("castxml")
    flags = ["-std=c++17"]
    changed = replace(
        callback_noexcept_case((False, False), (True, False)),
        new="int (*const callback)(int) noexcept",
    )
    unchanged = replace(
        callback_noexcept_case((True, False), (True, True)),
        old="int (*const callback)(int) noexcept",
    )
    builds = [
        _compile_release(tmp_path / name, "g++", flags, (changed, unchanged), old=old)
        for name, old in (("old", True), ("new", False))
    ]
    files = (tmp_path / "old.json", tmp_path / "new.json")
    for build, file in zip(builds, files, strict=True):
        save_snapshot(inspect(*build, backend, flags), file)
    for operands in (
        files,
        (
            builds[0][0],
            builds[1][0],
            "-H",
            f"old={builds[0][1]}",
            "-H",
            f"new={builds[1][1]}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            "compile.std=c++17",
        ),
    ):
        report = tmp_path / "report.json"
        result = run(
            abicheck_command("compare", *operands, "-o", f"json={report}"),
            tmp_path,
            check=False,
        )
        assert result.returncode == 4, result.stderr
        assert [
            entry["symbol"]
            for entry in json.loads(report.read_text())["changes"]
            if entry["kind"] == "func_params_changed"
            and entry["symbol"].startswith("c_")
        ] == ["c_callback_noexcept_01_00"]


@pytest.mark.integration
@pytest.mark.parametrize("target", ("x86_64-apple-darwin", "x86_64-linux-gnu"))
def test_callback_join_uses_target_symbol_spelling(tmp_path, target):
    _require_linux_tools("clang", "castxml")
    api = tmp_path / "api.hpp"
    api.write_text(
        'extern "C" int install(int (*)(int) noexcept);\n'
        'namespace api { extern "C" int _scoped(int (*)(int) noexcept); }\n'
        "int cpp(int (*)(int));\n"
        'extern "C" int literal(int (*)(int) noexcept) asm("_other");\n',
        encoding="utf-8",
    )
    flags = ["-target", target, "-std=c++17", "-x", "c++", api]
    clang = run(
        ["clang", "-Xclang", "-ast-dump=json", "-fsyntax-only", *flags], tmp_path
    )
    xml_path = tmp_path / "api.xml"
    run(["castxml", "--castxml-output=1", *flags, "-o", xml_path], tmp_path)
    xml = parse(xml_path).getroot()
    local_ids = {el.get("id") for el in xml.iterfind("File")}
    slots = {el.get("name"): f"{el.get('id')}:0" for el in xml.iterfind("Function")}
    found = resolve_callback_noexcept(xml, json.loads(clang.stdout), local_ids, target)
    assert found == {
        slots["install"]: True,
        slots["_scoped"]: True,
        slots["cpp"]: False,
    }


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("castxml", "clang"))
def test_member_pointer_ref_and_exception_qualifiers_match_compiler(tmp_path, backend):
    _require_linux_tools("g++", "nm", "clang++")
    if backend == "castxml":
        _require_linux_tools("castxml")
    result = replay_member_pointer_qualifiers(
        tmp_path, "g++", "c++17", backend, reduced=True
    )
    assert (result["full_cells"], result["scheduled_cells"]) == (144, 36)
    by_case = {row["case"]: row for row in result["rows"]}
    joint = by_case["member-pointer-qualifiers-10_21-00"]
    assert joint["receiver_acceptance"] == ((True, False), (False, True))
    assert joint["throwing_acceptance"] == (True, False)
    assert joint["c_findings"] == ["FUNC_PARAMS_CHANGED"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("castxml", "clang"))
@pytest.mark.parametrize("alias", ("using", "typedef"))
def test_saved_callable_aliases_attribute_type_changes_to_stable_exports(
    tmp_path, backend, alias
):
    _require_linux_tools("g++", "nm", "clang++")
    if backend == "castxml":
        _require_linux_tools("castxml")

    cases = (
        callback_noexcept_case((False, False), (True, False)),
        member_pointer_case((1, False, False), (2, True, False)),
        callback_noexcept_case((True, False), (True, True)),
    )
    symbols = {f"c_{case.name.replace('-', '_')}": case for case in cases}
    flags = ["-std=c++17"]
    files = []
    for side in ("old", "new"):
        old = side == "old"
        library, header = _compile_release(
            tmp_path / side, "g++", flags, cases, old=old, alias=alias
        )
        path = tmp_path / f"{side}.json"
        save_snapshot(inspect(library, header, backend, flags), path)
        stored = load_snapshot(path)
        for symbol, case in symbols.items():
            parameter = stored.function_map[symbol].params[0]
            assert parameter.type.endswith(f"Alias_{symbol}")
            assert parameter.resolved_callable_type == (
                case.old if old else case.canonical
            )
        files.append(path)

    differences = tmp_path / "changes.json"
    comparison = run(
        abicheck_command("compare", *files, "-o", f"json={differences}"),
        tmp_path,
        check=False,
    )
    assert comparison.returncode == 4, comparison.stderr
    changes = json.loads(differences.read_text())["changes"]
    symbols_changed = {symbol for symbol, case in symbols.items() if not case.same_type}
    assert {
        c["symbol"]
        for c in changes
        if c["kind"] == "func_params_changed" and c["symbol"] in symbols
    } == symbols_changed

    old_document = json.loads(files[0].read_text())
    fact = RESOLVED_CALLABLE_PARAMETERS
    del old_document[SECTIONS_KEY][fact.section]["extensions"][fact.name]
    files[0].write_text(json.dumps(old_document))
    mixed = compare(*(load_snapshot(path) for path in files))
    assert (
        not {c.symbol for c in mixed.changes if c.kind.value == "func_params_changed"}
        & symbols.keys()
    )
    assert symbols_changed <= {
        entity
        for report in mixed.detector_results
        for entity, reason in report.declined
        if "callable parameter alias target" in reason
    }
