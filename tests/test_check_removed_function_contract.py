"""``diff_symbols._check_removed_function``: the finding it builds.

Pins the whole contract of one removed-or-hidden function's finding -- its
kind, its description, and the split export facts it carries for the side
it is about -- with each expectation derived from the facts this test
constructs, never from the module's own helpers. Before this file the
``surface_facts`` payload, the description's visibility label, the
"still declared but no longer exported" guard and the ELF-only exception
were all executed by the suite but asserted by nothing (PR #1519's
mutation gate).
"""

from __future__ import annotations

import pytest

from abicheck.compare.function_removal import check_removed_function
from abicheck.model import Function, Visibility
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.fact import Fact

_T, _F = Fact.present(True), Fact.present(False)


def _fn(
    *, exported: Fact[bool] | None, vis: Visibility = Visibility.PUBLIC, **kw: object
) -> Function:
    return Function(
        name="foo",
        mangled="_Z3foov",
        return_type="void",
        visibility=vis,
        declared_in_headers_fact=kw.pop("declared", _T),  # type: ignore[arg-type]
        in_public_contract_fact=kw.pop("contract", _T),  # type: ignore[arg-type]
        binary_exported_fact=exported,
        **kw,  # type: ignore[arg-type]
    )


def _tri(fact: Fact[bool] | None) -> str:
    return "unknown" if fact is None else ("true" if fact.value else "false")


def test_hidden_on_the_new_side_reports_the_new_sides_facts() -> None:
    old = _fn(exported=_T)
    new = _fn(exported=_F, vis=Visibility.HIDDEN, contract=_F)
    change = check_removed_function("_Z3foov", old, {"_Z3foov": new}, False)
    assert change.kind == ChangeKind.FUNC_VISIBILITY_CHANGED
    assert change.old_value == "public" and change.new_value == "hidden"
    # The facts are the *new* side's: declared, out of the contract, unexported.
    assert change.surface_facts == {
        "declared_in_headers": "true",
        "in_public_contract": "false",
        "binary_exported": "false",
    }


@pytest.mark.parametrize("still_exported", [_T, None])
def test_a_new_side_record_that_is_not_confirmed_unexported_is_a_removal(
    still_exported: Fact[bool] | None,
) -> None:
    """Only a confirmed-absent export makes it a visibility change; a record
    that is still (or not known not to be) exported is not that finding."""
    old = _fn(exported=_T)
    new = _fn(exported=still_exported)
    change = check_removed_function("_Z3foov", old, {"_Z3foov": new}, False)
    assert change.kind != ChangeKind.FUNC_VISIBILITY_CHANGED


def test_export_table_only_record_in_elf_only_mode_is_a_removal_even_if_hidden() -> (
    None
):
    old = _fn(exported=_T, vis=Visibility.ELF_ONLY, declared=None, contract=None)
    new = _fn(exported=_F, vis=Visibility.HIDDEN)
    change = check_removed_function("_Z3foov", old, {"_Z3foov": new}, True)
    assert change.kind == ChangeKind.FUNC_REMOVED_ELF_ONLY


@pytest.mark.parametrize(
    ("exported", "vis", "label"),
    [(_T, Visibility.PUBLIC, "Public"), (_T, Visibility.ELF_ONLY, "Elf_only")],
)
def test_removal_reports_the_old_sides_facts_and_visibility(
    exported: Fact[bool] | None, vis: Visibility, label: str
) -> None:
    old = _fn(exported=exported, vis=vis)
    change = check_removed_function("_Z3foov", old, {}, False)
    assert change.kind == ChangeKind.FUNC_REMOVED
    assert change.description.startswith(f"{label} function removed: foo")
    assert change.surface_facts == {
        "declared_in_headers": "true",
        "in_public_contract": "true",
        "binary_exported": _tri(exported),
    }


def test_old_clang_template_reference_does_not_prove_a_zero_argument_overload():
    from abicheck.model.identity import EntityId, EntityKind

    header = "/sdk/include/table.hpp"
    old = Function(
        name="get",
        mangled="get",
        return_type="float",
        source_header=header,
        source_location=header,
        declared_in_headers_fact=Fact.present(True, producer="clang"),
        binary_exported_fact=Fact.present(False),
        entity_id=EntityId(
            scope=(),
            kind=EntityKind.FUNCTION,
            leaf_name="get",
            extra=("sig", "ret", "float", "tmpl", "type"),
        ),
    )
    removal = check_removed_function("get", old, {}, elf_only_mode=False)
    assert removal.kind is ChangeKind.INLINE_FUNCTION_REMOVED
    assert removal.effective_verdict is Verdict.COMPATIBLE_WITH_RISK
    assert removal.source_location == header
    assert "old parameter list unverified" in removal.description
    assert "get()" not in removal.description


@pytest.mark.integration
def test_public_template_overload_removal_with_surviving_sibling(tmp_path, monkeypatch):
    import json
    import shutil
    import subprocess
    import sys

    from click.testing import CliRunner

    from abicheck.cli import main

    if (
        sys.platform != "linux"
        or not shutil.which("g++")
        or not shutil.which("clang++")
    ):
        pytest.skip("requires ELF, g++, and native Clang")
    monkeypatch.setenv("ABICHECK_AST_FRONTEND", "clang")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    library = tmp_path / "libtest.so"
    subprocess.run(
        ["g++", "-std=c++17", "-shared", "-fPIC", "-x", "c++", "-", "-o", str(library)],
        input='extern "C" int control() { return 1; }\n',
        text=True,
        check=True,
    )
    common = 'extern "C" int control();\n'
    surviving = "template<class T> T get(int x) { return T(x); }\n"
    removed = "template<class T> T get(int x, long y) { return T(x + y); }\n"
    header = tmp_path / "table.hpp"
    old = tmp_path / "old.json"
    new = tmp_path / "new.json"
    runner = CliRunner()
    for path, declarations in ((old, surviving + removed), (new, surviving)):
        header.write_text(common + declarations)
        result = runner.invoke(
            main, ["dump", str(library), "-H", str(header), "-o", str(path)]
        )
        assert result.exit_code == 0, result.output
    out = tmp_path / "compare.json"
    result = runner.invoke(main, ["compare", str(old), str(new), "-o", f"json={out}"])
    assert result.exit_code == 2, result.output
    findings = [
        change
        for change in json.loads(out.read_text())["changes"]
        if change["kind"] == "inline_function_removed"
    ]
    assert len(findings) == 1
    assert "get(int, long)" in findings[0]["old_value"]
    assert findings[0]["source_location"] == f"{header}:3"
