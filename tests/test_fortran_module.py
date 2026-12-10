# SPDX-License-Identifier: Apache-2.0
"""Intel compiler module validation and standalone comparisons."""

import json
import os
import shutil
import struct
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.errors import SnapshotError, ValidationError
from abicheck.extract.fortran_module import _gnu_module_facts, _intel_name_table
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fortran_module import (
    FortranArgument,
    FortranCallback,
    FortranComponent,
    FortranGeneric,
    FortranIntegerParameter,
    FortranLogicalParameter,
    FortranMachineProcedure,
    FortranModule,
    FortranProcedure,
    FortranRecord,
    FortranRecordLayout,
)
from abicheck.model.snapshot import AbiSnapshot
from abicheck.storage.fortran_module_facts import FORTRAN_MODULE
from abiforge.run.fortran_modules import replay
from abiforge.run.fortran_records import replay as replay_records


def test_intel_module_names_handle_reexports_and_reject_truncation():
    records = [b"gen@ACTION", b"ALIAS+PROVIDER=ORIGINAL", b"ACTION%FORMAL"]
    table = b"".join(
        struct.pack("<4I", 17 + len(name), 12, 0, 0) + name + b"\0" for name in records
    )
    module = struct.pack("<HHII", 13, 1, 16, len(records)) + b"\0" * 4 + table
    index = _intel_name_table(module)
    assert index.table == 16
    assert index.definitions == {"action": set(), "alias": {12}}
    assert index.generics == {"action": {12}}
    assert index.providers == {"provider"}
    with pytest.raises(SnapshotError, match="Invalid Intel Fortran module name entry"):
        _intel_name_table(module[:-1])


def test_gnu_module_uses_only_the_public_symtree():
    module = (
        b"GFORTRAN module version '16' created from m.f90\n"
        b"()\n()\n(('action' 'm' 1 2))\n()\n()\n()\n"
        b"(2 'stable' 'm' '' 1 ((PARAMETER X) () (INTEGER 4 0 0 0 INTEGER ()) "
        b"0 0 () (CONSTANT (INTEGER 4 0 0 0 INTEGER ()) 0 '-17') () 0) "
        b"7 'private' 'm' '' 1 ((VARIABLE X) ('unicode ()')))\n"
        b"('stable' 0 2 'reexport' 0 2 '__generated' 0 7)\n"
    )
    facts = _gnu_module_facts("m", module)
    assert facts.imports == ("action", "reexport", "stable")
    assert [(p.name, p.kind, p.value) for p in facts.integer_parameters] == [
        ("reexport", 4, -17),
        ("stable", 4, -17),
    ]
    with pytest.raises(SnapshotError, match="Truncated GNU Fortran module"):
        _gnu_module_facts("m", module[:-2])


def test_fortran_names_are_compared_without_claiming_binary_symbol_changes():
    before = AbiSnapshot(
        library="m.mod", version="old", fortran_module=FortranModule("m", ("retired",))
    )
    after = AbiSnapshot(
        library="m.mod",
        version="new",
        fortran_module=FortranModule("m", ("replacement",)),
    )
    result = compare(before, after)
    assert result.verdict.value == "API_BREAK"
    assert {(c.kind.value, c.symbol) for c in result.changes} == {
        ("fortran_module_name_added", "m::replacement"),
        ("fortran_module_name_removed", "m::retired"),
    }


def test_intel_module_cannot_compare_as_a_host_binary():
    old = AbiSnapshot(library="m.mod", version="old", platform="intel-fortran-module")
    new = AbiSnapshot(library="m.so", version="new", platform="elf")
    with pytest.raises(ValidationError, match="requires the same compiler family"):
        compare(old, new)


def test_old_gnu_snapshot_reads_without_parameter_evidence():
    previous = FORTRAN_MODULE.decode({"name": "m", "imports": ["limit"]})
    current = FortranModule("m", ("limit",), (FortranIntegerParameter("limit", 8, 17),))
    before = AbiSnapshot(library="m.mod", version="old", fortran_module=previous)
    after = AbiSnapshot(library="m.mod", version="new", fortran_module=current)
    assert not compare(before, after).changes


@pytest.mark.parametrize(
    ("old_flags", "new_flags", "breaks"),
    [
        ((("value", True),), (("value", False),), True),
        ((("value", False),), (("value", True),), False),
        ((), (("value", False),), False),
        ((("value", True),), (), False),
    ],
    ids=["became-required", "became-optional", "unknown-old", "unknown-new"],
)
def test_intel_formal_optionality_reports_only_newly_required_arguments(
    old_flags, new_flags, breaks
):
    def snapshot(version, flags):
        procedure = FortranMachineProcedure(
            "apply", False, "", ("integer(4)",), formal_optionality=flags
        )
        module = FortranModule("m", ("apply",), machine_procedures=(procedure,))
        stored = FORTRAN_MODULE.decode(FORTRAN_MODULE.encode(module))
        assert stored == module
        return AbiSnapshot(library="m.mod", version=version, fortran_module=stored)

    findings = compare(snapshot("old", old_flags), snapshot("new", new_flags)).changes
    if breaks:
        (finding,) = findings
        assert finding.kind == ChangeKind.FORTRAN_MODULE_PROCEDURE_CHANGED
        assert finding.symbol == "m::apply"
        assert finding.old_value.endswith("(optional value)")
        assert finding.new_value.endswith("(required value)")
    else:
        assert not findings


def test_scalar_module_parameter_type_changes_are_reported_when_observed():
    old = FortranModule("m", ("flag",), (FortranIntegerParameter("flag", 4, 1),))
    new = FortranModule(
        "m", ("flag",), logical_parameters=(FortranLogicalParameter("flag", 4, True),)
    )
    assert FORTRAN_MODULE.decode(FORTRAN_MODULE.encode(new)) == new
    findings = compare(
        AbiSnapshot(library="m.mod", version="old", fortran_module=old),
        AbiSnapshot(library="m.mod", version="new", fortran_module=new),
    ).changes
    assert [
        (change.kind, change.symbol, change.old_value, change.new_value)
        for change in findings
    ] == [
        (ChangeKind.CONSTANT_CHANGED, "m::flag", "1_4", ".true._4"),
    ]


def test_gnu_operator_interfaces_compare_only_when_observed_by_both_snapshots():
    previous = FORTRAN_MODULE.decode({"name": "m", "imports": []})
    operators = (
        FortranGeneric("assignment(=)", ("assign",)),
        FortranGeneric("operator(.mix.)", ("mix_int", "mix_real")),
        FortranGeneric("operator(==)", ("equal",)),
    )
    current = FortranModule("m", (), operators=operators)
    changed = FortranModule(
        "m",
        (),
        operators=(operators[0], FortranGeneric("operator(.mix.)", ("mix_int",))),
    )
    assert FORTRAN_MODULE.decode(FORTRAN_MODULE.encode(current)) == current
    empty = FortranModule("m", (), operators=())
    assert FORTRAN_MODULE.decode(FORTRAN_MODULE.encode(empty)) == empty
    before = AbiSnapshot(library="m.mod", version="old", fortran_module=current)
    unknown = AbiSnapshot(library="m.mod", version="new", fortran_module=previous)
    after = AbiSnapshot(library="m.mod", version="new", fortran_module=changed)
    assert not compare(before, unknown).changes
    assert not compare(unknown, before).changes
    assert {
        (change.kind, change.symbol) for change in compare(before, after).changes
    } == {
        (ChangeKind.FORTRAN_MODULE_NAME_REMOVED, "m::operator(==)"),
        (ChangeKind.FORTRAN_MODULE_GENERIC_MEMBERS_CHANGED, "m::operator(.mix.)"),
    }


def test_old_gnu_procedure_snapshot_reads_without_argument_details():
    previous = FORTRAN_MODULE.decode(
        {
            "name": "m",
            "imports": ["apply"],
            "procedures": [
                {"name": "apply", "flavor": "subroutine", "arguments": ["n"]}
            ],
        }
    )
    current = FortranModule(
        "m",
        ("apply",),
        procedures=(
            FortranProcedure(
                "apply",
                "subroutine",
                ("n",),
                argument_details=(FortranArgument("INTEGER 8", 0),),
            ),
        ),
    )
    before = AbiSnapshot(library="m.mod", version="old", fortran_module=previous)
    after = AbiSnapshot(library="m.mod", version="new", fortran_module=current)
    assert not compare(before, after).changes


def test_gnu_interface_changes_keep_procedure_and_generic_findings_distinct():
    names = ("apply", "choose", "extend")
    before = FortranModule(
        "m",
        names,
        procedures=(
            FortranProcedure("apply", "subroutine", ("a", "b")),
            FortranProcedure("extend", "subroutine", ("a",)),
        ),
        generics=(FortranGeneric("choose", ("from_int", "from_real")),),
    )
    after = FortranModule(
        "m",
        names,
        procedures=(
            FortranProcedure("apply", "subroutine", ("b", "a")),
            FortranProcedure("extend", "subroutine", ("a", "new")),
        ),
        generics=(FortranGeneric("choose", ("from_int",)),),
    )
    result = compare(
        AbiSnapshot(library="m.mod", version="old", fortran_module=before),
        AbiSnapshot(library="m.mod", version="new", fortran_module=after),
    )
    assert result.verdict.value == "API_BREAK"
    assert {c.symbol for c in result.changes} == {"m::apply", "m::choose"}
    assert {c.kind for c in result.changes} == {
        ChangeKind.FORTRAN_MODULE_PROCEDURE_CHANGED,
        ChangeKind.FORTRAN_MODULE_GENERIC_MEMBERS_CHANGED,
    }


def test_legacy_gnu_procedure_argument_reads_without_callback_interface():
    procedure = FortranProcedure(
        "apply",
        "subroutine",
        ("fn",),
        argument_details=(FortranArgument("PROCEDURE", None),),
    )
    before = FortranModule("m", ("apply",), procedures=(procedure,))
    current = FortranModule(
        "m",
        ("apply",),
        procedures=(
            FortranProcedure(
                "apply",
                "subroutine",
                ("fn",),
                argument_details=(
                    FortranArgument(
                        "PROCEDURE", None, callback=FortranCallback("subroutine")
                    ),
                ),
            ),
        ),
    )
    previous = FORTRAN_MODULE.decode(FORTRAN_MODULE.encode(before))
    decoded = FORTRAN_MODULE.decode(FORTRAN_MODULE.encode(current))
    assert decoded == current
    assert not compare(
        AbiSnapshot(library="m.mod", version="old", fortran_module=previous),
        AbiSnapshot(library="m.mod", version="new", fortran_module=decoded),
    ).changes


def test_gnu_record_components_compare_when_layout_targets_differ():
    left = FortranRecord(
        "payload",
        (FortranComponent("tag", "INTEGER 4"),),
        FortranRecordLayout("a", 4, (("tag", 0),)),
    )
    right = FortranRecord(
        "payload",
        (FortranComponent("tag", "INTEGER 8"),),
        FortranRecordLayout("b", 8, (("tag", 0),)),
    )
    before = FortranModule("m", ("payload",), records=(left,))
    after = FortranModule("m", ("payload",), records=(right,))
    assert FORTRAN_MODULE.decode(FORTRAN_MODULE.encode(after)) == after
    findings = compare(
        AbiSnapshot(library="m.mod", version="old", fortran_module=before),
        AbiSnapshot(library="m.mod", version="new", fortran_module=after),
    ).changes
    assert [change.kind for change in findings] == [
        ChangeKind.FORTRAN_MODULE_RECORD_COMPONENTS_CHANGED
    ]


@pytest.mark.integration
def test_fortran_module_comparison_live_and_stored(tmp_path):
    ifx = shutil.which(os.environ.get("ABICHECK_IFX", "ifx"))
    if ifx is None:
        pytest.skip("requires Intel ifx")
    result = replay(tmp_path, Path(ifx))
    assert result["matches"], result
    binary = json.loads((tmp_path / "old/witness.json").read_text())["sections"][
        "binary"
    ]
    module = binary["extensions"]["abicheck.fortran_module"]
    assert module["imports"] == [
        "alias",
        "box",
        "enabled",
        "machine_argument",
        "machine_array",
        "machine_callback",
        "machine_optional",
        "machine_result",
        "machine_stable",
        "machine_text",
        "provider_box",
        "reexported_optional",
        "retired",
        "stable",
        "stable_generic",
        "unchanged",
    ]
    assert module["integer_parameters"] == [
        {"name": "alias", "kind": 4, "value": 7},
        {"name": "retired", "kind": 4, "value": 3},
        {"name": "stable", "kind": 4, "value": -17},
    ]
    assert module["logical_parameters"] == [
        {"name": "enabled", "kind": 4, "value": True},
        {"name": "unchanged", "kind": 4, "value": False},
    ]
    procedures = {entry["name"]: entry for entry in module["machine_procedures"]}
    assert len(procedures["machine_argument"]["arguments"]) == 1
    assert procedures["machine_optional"]["formal_optionality"] == [["input", True]]
    assert procedures["machine_text"]["formal_optionality"] == [["input", True]]
    assert procedures["reexported_optional"]["formal_optionality"] == [
        ["box", False],
        ["text", True],
    ]
    assert procedures["machine_result"]["is_function"]


@pytest.mark.integration
def test_gnu_fortran_module_comparison_live_and_stored(tmp_path):
    compiler = shutil.which(os.environ.get("ABICHECK_GFORTRAN", "gfortran"))
    if compiler is None:
        pytest.skip("requires GNU Fortran")
    result = replay(tmp_path, Path(compiler), gnu=True)
    assert result["matches"], result
    for mode in ("live", "stored"):
        assert {
            ("fortran_module_name_added", "witness::replacement"),
            ("fortran_module_name_removed", "witness::retired"),
            ("fortran_module_procedure_changed", "witness::scale"),
            ("fortran_module_generic_members_changed", "witness::stable_generic"),
        } <= set(result[mode]["findings"])


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux", reason="record layout probe reads ELF DWARF"
)
def test_gnu_fortran_record_layout_comparison_live_and_stored(tmp_path):
    compiler = shutil.which(os.environ.get("ABICHECK_GFORTRAN", "gfortran"))
    if compiler is None:
        pytest.skip("requires GNU Fortran")
    result = replay_records(tmp_path, Path(compiler))
    assert result["matches"], result
    for mode in ("live", "stored"):
        assert "fortran_module_record_components_changed" in {
            row[0] for row in result[mode]["findings"]
        }


@pytest.mark.parametrize(
    ("operator_row", "extra_slot", "expected"),
    [
        (b"( \t2\n  3 \t )", b"", (FortranGeneric("operator(+)", ("add", "sum")),)),
        (b"(2? 3)", b"", None),
        (b"((2) 3)", b"", None),
        (b"(2 3)", b" ()", None),
    ],
)
def test_gnu_operator_rows_validate_flat_decimal_references(
    operator_row, extra_slot, expected
):
    data = (
        b"GFORTRAN module version '16' created from m.f90\n"
        b"(() () " + operator_row + b" ()" * 24 + extra_slot + b")\n"
        b"()\n()\n()\n()\n()\n"
        b"(2 'add' 'm' '' 1 ((PROCEDURE)) 3 'sum' 'm' '' 1 ((PROCEDURE)))\n()"
    )
    assert _gnu_module_facts("m", data).operators == expected
