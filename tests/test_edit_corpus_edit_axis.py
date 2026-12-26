"""The edit axis: the model of edit classes, and which of them a run exercised.

The construct axis cannot tell two edits of one record apart: an operator
that appends a member and one that removes a member in padding both cover
``struct``. The edit axis splits ``struct``, ``inheritance`` and ``function``
into the classes ``abiforge.model.edit_model`` defines from the C/C++ layout
and declaration rules, and ``abiforge.model.edit_model_api`` splits what else a
public header declares. The model, not the operator registry, is the denominator: a class no operator
generates is an uncovered gap, reported in the coverage summary and the
ledger, never dropped.
"""

from __future__ import annotations

import ast
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from itertools import product
from pathlib import Path

import pytest

import abiforge.operators as operators
from abiforge import coverage as cov
from abiforge.model import edit_model as model, space
from abiforge.model.config import Toolchain, default_config
from abiforge.model.space import (
    ANY_EDIT,
    CONSTRUCTS,
    Point,
    cell_points,
    coverage,
    edit_class,
    edit_values,
    infeasible,
    op_constructs,
)
from abiforge.operators import OP_BY_NAME, OPERATORS
from tests._api_edit_classes import API_CLASSES, TEMPLATE_MORE

pytestmark = pytest.mark.platform_independent_matrix

GCC = Toolchain("gcc", 13, "gcc", "g++")
LAYOUT_TABLE = (
    Path(__file__).resolve().parents[1] / "formal" / "lean" / "layout_table.json"
)

# The model, written out here independently of both the model module's
# product and the operator table: (construct, class) pairs.
_MEMBER = {
    f"{op}_{pos}_{eff}"
    for op in ("insert", "remove")
    for pos in ("head", "middle", "tail")
    for eff in ("shifts", "absorbed")
} - {"insert_head_absorbed", "remove_head_absorbed"}
EXPECTED_STRUCT = _MEMBER | {
    "reorder",
    "retype_same_layout",
    "retype_grows",
    "retype_shrinks",
    "retype_align_only",
    "array_grow_shifts",
    "array_grow_absorbed",
    "array_shrink_shifts",
    "array_shrink_absorbed",
    "field_to_bitfield",
    "bitfield_to_field",
    "bitfield_width_absorbed",
    "bitfield_width_shifts",
    "bitfield_barrier_absorbed",
    "bitfield_barrier_shifts",
    "packing_change",
    "record_align_change",
    "record_kind_change",
    "record_opaque",
    "record_defined",
    "record_removed",
    "record_added",
    "record_triviality_change",
    "member_rename",
    "pointee_rename",
    "member_cv_change",
    "member_access_change",
    "no_unique_address_change",
    "flexible_array_change",
    "declaration_text_only",
}
EXPECTED_INHERITANCE = {
    "base_add_nonvirtual",
    "base_add_virtual",
    "base_remove",
    "base_reorder",
    "base_became_virtual",
    "base_became_nonvirtual",
    "base_layout_changed",
    "base_access_changed",
}
EXPECTED_FUNCTION = {
    "param_added",
    "param_removed",
    "param_retyped",
    "param_pointer_level",
    "param_pointee_cv",
    "param_renamed",
    "param_qualifier_change",
    "params_reordered",
    "default_argument_changed",
    "return_retyped",
    "return_pointer_level",
    "return_pointee_cv",
    "variadic_change",
    "calling_convention_change",
    "exception_spec_change",
    "attribute_change",
    "language_linkage_change",
    "became_inline",
    "became_out_of_line",
    "body_change",
    "overload_added",
    "function_added",
    "function_removed",
    "function_renamed",
    "export_declaration_mismatch",
    "binding_change",
    "visibility_change",
    "version_change",
    "asm_label_change",
    "symbol_type_change",
    "declaration_text_only",
}
# Itanium C++ ABI 2.5: what an edit does to the slot list, the overrider a slot
# names, the vptr, or where the vtable is emitted.
EXPECTED_CLASS_VIRTUAL = {
    "vfunc_appended",
    "vfunc_inserted",
    "vfunc_removed",
    "vfunc_reordered",
    "vfunc_signature_changed",
    "vfunc_return_covariant",
    "vfunc_exception_spec_change",
    "vfunc_became_pure",
    "vfunc_lost_pure",
    "pure_vfunc_added",
    "method_became_virtual",
    "method_became_nonvirtual",
    "override_added",
    "override_removed",
    "override_specifier_change",
    "final_specifier_change",
    "virtual_dtor_added",
    "virtual_dtor_removed",
    "key_function_change",
    "became_polymorphic",
    "lost_polymorphism",
    "polymorphic_class_added",
    "vtable_symbol_visibility",
}
_ENUM_ALL = {
    "enumerator_appended",
    "enumerator_inserted",
    "enumerator_removed",
    "enumerator_value_changed",
    "enumerator_values_swapped",
    "enumerator_renamed",
    "enumerator_alias_added",
    "range_exceeds_underlying",
    "underlying_type_change",
    "scoped_change",
    "enum_added",
    "enum_removed",
    "became_opaque",
    # Respelled: `: int` for a scoped enum, a tag for an unnamed one.
    "declaration_text_only",
}
# An unfixed enum has no opaque declaration; a fixed underlying type (always
# so for a scoped enum) cannot be outgrown.
EXPECTED_ENUM = _ENUM_ALL - {"became_opaque"}
EXPECTED_ENUM_FIXED = _ENUM_ALL - {"range_exceeds_underlying"}
EXPECTED_ENUM_CLASS = _ENUM_ALL - {"range_exceeds_underlying"}
EXPECTED_VARIABLE = {
    "retyped_same_size",
    "size_grows",
    "size_shrinks",
    "cv_change",
    "initial_value_change",
    "tls_change",
    "tls_initialization_change",
    "visibility_change",
    "binding_change",
    "alignment_change",
    "version_change",
    # Dynamic linking resolves each name of an object on its own, so sharing
    # one address between two names is a property a consumer can observe.
    "shared_storage_change",
    "variable_added",
    "variable_removed",
    "variable_renamed",
    "export_declaration_mismatch",
    "became_inline",
    # Repeated or respelled: the same object under the same symbol.
    "declaration_text_only",
}
EXPECTED_TYPEDEF = {
    "retarget_size_change",
    "retarget_same_size",
    "retarget_pointee",
    "typedef_removed",
    "typedef_renamed",
    "typedef_added",
    "operand_type_changed",
    "respelled",
}
EXPECTED_TEMPLATE = {
    "default_argument_change",
    "param_added_defaulted",
    "param_added_mandatory",
    "param_removed",
    "param_retyped",
    "instantiation_added",
    "instantiation_dropped",
    "specialization_added",
    "specialization_removed",
    "argument_renamed",
    "definition_changed",
    "template_added",
    "template_removed",
}
SPLIT = {
    "struct": EXPECTED_STRUCT,
    "inheritance": EXPECTED_INHERITANCE,
    "function": EXPECTED_FUNCTION,
    "class_virtual": EXPECTED_CLASS_VIRTUAL,
    "enum": EXPECTED_ENUM,
    "enum_fixed_underlying": EXPECTED_ENUM_FIXED,
    "enum_class": EXPECTED_ENUM_CLASS,
    "variable": EXPECTED_VARIABLE,
    "typedef": EXPECTED_TYPEDEF,
    "template": EXPECTED_TEMPLATE | TEMPLATE_MORE,
    **API_CLASSES,
}
ALL_SPLIT_CLASSES = set().union(*SPLIT.values())


def _space_edits(points: Iterable[Point]) -> dict[str, Counter[str]]:
    counts: dict[str, Counter[str]] = {construct: Counter() for construct in SPLIT}
    for point in points:
        if point.construct in counts:
            counts[point.construct][point.edit] += 1
    return counts


@pytest.fixture(scope="module")
def feasible_edits() -> dict[str, Counter[str]]:
    return _space_edits(space.feasible_points())


# --- the model is independent of the generator --------------------------------


def test_the_model_is_the_independently_written_list() -> None:
    for con, want in SPLIT.items():
        assert set(model.model_classes(con)) == want, con
        # No class listed twice.
        assert len(model.model_classes(con)) == len(want), con
    assert set(model.EDIT_MODEL) == set(SPLIT)


def test_the_model_module_imports_nothing_from_the_generator() -> None:
    tree = ast.parse(Path(model.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert not {m for m in imported if m.startswith("tests")}, imported


def test_every_model_class_enters_the_denominator(
    feasible_edits: dict[str, Counter[str]],
) -> None:
    all_edits = _space_edits(space.all_points())
    rows = coverage((), top=0)["per_axis"]["edit"]  # type: ignore[index]
    for construct, classes in SPLIT.items():
        assert set(all_edits[construct]) == set(feasible_edits[construct]) == classes
        for cls in classes:
            assert rows[cls]["feasible"] > 0, (construct, cls)


def test_a_class_with_no_operator_is_not_dropped_from_the_denominator(
    feasible_edits: dict[str, Counter[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Remove every operator mapping: no construct's denominator may shrink,
    and every one of its classes must turn into a reported gap. One pass over
    the space for all constructs; enumerating it once per construct is slow."""
    stripped = tuple(replace(op, edit_classes=()) for op in OPERATORS)
    monkeypatch.setattr(operators, "OPERATORS", stripped)
    after = _space_edits(space.feasible_points())
    gaps = set(space.edit_classes_without_operator())
    rows = coverage((), top=0)["per_axis"]["edit"]  # type: ignore[index]
    for construct, classes in SPLIT.items():
        assert after[construct] == feasible_edits[construct], construct
        assert set(after[construct]) == classes, construct
        of_construct = {g for g in gaps if g.startswith(f"{construct}/")}
        assert of_construct == {f"{construct}/{c}" for c in classes}
        assert rows.keys() >= classes, construct  # type: ignore[attr-defined]


def test_non_split_constructs_have_the_single_any_class() -> None:
    for con in CONSTRUCTS:
        if con.name in SPLIT:
            continue
        assert edit_values(con.name) == (ANY_EDIT,), con.name


# --- the operator -> class declarations ----------------------------------------


def test_every_operator_declares_real_constructs_and_one_class_per_split_construct() -> (
    None
):
    """Property over the registry: each declared construct is a space construct;
    each ``edit_classes`` entry names a model class of a split construct the
    operator exercises; and every split construct it exercises has exactly one
    class, so no operator of a split construct is left unplaced."""
    names = {c.name for c in CONSTRUCTS}
    for op in OPERATORS:
        assert set(op.constructs) <= names, op.name
        exercised = op_constructs(op)
        declared: dict[str, str] = {}
        for entry in op.edit_classes:
            con, _, cls = entry.partition("/")
            assert con in SPLIT and cls in SPLIT[con], (
                f"{op.name}: {entry!r} is not a model class"
            )
            assert con in exercised, f"{op.name} declares {entry!r} but not {con}"
            assert con not in declared, f"{op.name} declares two {con} classes"
            declared[con] = cls
        for con in exercised:
            if con in SPLIT:
                assert con in declared, f"{op.name} edits {con} with no edit class"
                assert edit_class(op, con) == declared[con]


def test_an_unplaced_operator_of_a_split_construct_raises() -> None:
    op = replace(OP_BY_NAME["struct_append_field"], edit_classes=())
    with pytest.raises(KeyError, match="has no edit class"):
        edit_class(op, "struct")


def test_gaps_are_the_model_classes_no_operator_declares() -> None:
    mapped = {tuple(e.split("/", 1)) for op in OPERATORS for e in op.edit_classes}
    want = sorted(
        f"{con}/{cls}"
        for con, classes in SPLIT.items()
        for cls in classes
        if (con, cls) not in mapped
    )
    assert sorted(space.edit_classes_without_operator()) == want
    # Every model class has an operator (the layout operators closed the last
    # 19 gaps); a class added to the model without one shows up in ``want``.


# --- the gaps are visible -------------------------------------------------------


def test_the_ledger_lists_every_gap() -> None:
    ledger = cov.load_ledger()
    assert ledger["edit_classes_without_operator"] == list(
        space.edit_classes_without_operator()
    ), "regenerate: python -m abiforge.coverage ledger --write"


def test_the_summary_names_every_gap() -> None:
    rep = cov.report([])
    text = cov.summary_markdown(rep)
    for gap in space.edit_classes_without_operator():
        assert f"| `{gap}` | **none (gap)** |" in text, gap
    n = sum(len(c) for c in SPLIT.values())
    n_gaps = len(space.edit_classes_without_operator())
    assert (
        f"Edit classes in the model (`abiforge/model/edit_model.py`): **{n}**" in text
    )
    assert f"with none (uncovered gaps, still in the denominator): **{n_gaps}**" in text


# --- the member-edit product agrees with the Lean layout table ------------------


def test_the_impossible_member_edits_are_exactly_what_the_layout_table_never_shows() -> (
    None
):
    """Each (position, effect) the model keeps is realised by some row of the
    Lean layout table, and each it excludes by none. A removal is the same row
    read backwards, so this checks insert and remove at once."""
    rows = json.loads(LAYOUT_TABLE.read_text(encoding="utf-8"))["rows"]
    seen: set[tuple[str, str]] = set()
    for r in rows:
        k, n = r["insert_at"], len(r["base"])
        pos = "head" if k == 0 else "tail" if k == n else "middle"
        others = r["new_offsets"][:k] + r["new_offsets"][k + 1 :]
        moved = others != r["old_offsets"] or r["old_size"] != r["new_size"]
        seen.add((pos, "shifts" if moved else "absorbed"))
    every = set(product(model.MEMBER_POSITIONS, model.LAYOUT_EFFECTS))
    assert seen == every - set(model.IMPOSSIBLE_MEMBER_EDITS)


# --- points ----------------------------------------------------------------------


def test_a_point_on_an_edit_value_its_construct_lacks_is_infeasible() -> None:
    fn_split = Point(
        "function", "c", "c17", "baseline", "gcc", "gcc", "headers", "retype_grows"
    )
    assert infeasible(fn_split) == "retype_grows is not an edit sub-class of function"
    struct_any = Point("struct", "c", "c17", "baseline", "gcc", "gcc", "headers")
    assert infeasible(struct_any) == "any is not an edit sub-class of struct"


def test_a_padding_insertion_exercises_only_its_own_edit_class() -> None:
    op = OP_BY_NAME["field_inserted_in_padding"]
    cfg = default_config("c++", GCC)
    ran = frozenset(c.id for c in cfg.consumer_set)
    points = cell_points(op, cfg, ran)
    assert points, "the cell exercised no point"
    assert {p.construct for p in points} == {"struct"}
    assert {p.edit for p in points} == {"insert_middle_absorbed"}


def test_coverage_counts_the_edit_class_that_ran() -> None:
    op = OP_BY_NAME["field_removed_without_shrink"]
    cfg = default_config("c++", GCC)
    ran = frozenset(c.id for c in cfg.consumer_set)
    covered = cell_points(op, cfg, ran)
    rep = coverage(covered, top=1)
    rows = rep["per_axis"]["edit"]  # type: ignore[index]
    assert set(rows) == ALL_SPLIT_CLASSES | {ANY_EDIT}
    assert rows["remove_middle_absorbed"]["covered"] == len(covered)
    for cls in ALL_SPLIT_CLASSES - {"remove_middle_absorbed"}:
        assert rows[cls]["covered"] == 0, cls
    per_class = rep["edit_classes"]["struct"]["remove_middle_absorbed"]  # type: ignore[index]
    assert per_class["covered"] == len(covered)
    assert per_class["operators"] == [
        "btf_field_removed",
        "field_removed_without_shrink",
        "used_middle_member_removed_into_gap",
    ]


@pytest.mark.parametrize(
    "construct,edit,others",
    [
        ("enum", "scoped_change", set()),
        ("variable", "became_inline", {"tls_initialization_change"}),
        ("typedef", "respelled", set()),
        ("struct", "no_unique_address_change", set()),
    ],
)
def test_a_cxx_only_class_of_a_c_construct_has_no_c_point(
    construct: str, edit: str, others: set[str]
) -> None:
    """C has no scoped enum, inline variable, constinit, alias-declaration or
    empty member that shares its storage."""
    edits_by_lang = {
        lang: {
            p.edit
            for p in space.feasible_points()
            if p.construct == construct and p.lang == lang
        }
        for lang in ("c", "c++")
    }
    assert edit not in edits_by_lang["c"]
    assert edit in edits_by_lang["c++"]
    assert edits_by_lang["c"] == SPLIT[construct] - {edit} - others


def test_the_enum_exclusions_are_the_stated_rules() -> None:
    assert {c: set(r) for c, r in model.IMPOSSIBLE_ENUM_EDITS.items()} == {
        "enum": {"became_opaque"},
        "enum_fixed_underlying": {"range_exceeds_underlying"},
        "enum_class": {"range_exceeds_underlying"},
    }


def test_vtable_edits_name_the_slot_effect_they_have() -> None:
    """Spot-check placements against each operator's edit text."""
    want = {
        # perimeter is declared between area and kind: kind's slot moves
        "virtual_method_add": "vfunc_inserted",
        "virtual_appended_after_last_slot": "vfunc_appended",
        "override_added": "override_added",
        "destructor_became_virtual": "virtual_dtor_added",
    }
    for op_name, cls in want.items():
        assert edit_class(OP_BY_NAME[op_name], "class_virtual") == cls, op_name


def test_a_pre_edit_axis_point_id_is_refused_not_guessed() -> None:
    from abiforge.model.space import AXES, point_from_id

    current = "/".join(f"v{i}" for i in range(len(AXES)))
    legacy = current.rsplit("/", 1)[0]
    assert point_from_id(current).edit == f"v{len(AXES) - 1}"
    with pytest.raises(ValueError, match="predates the edit axis"):
        point_from_id(legacy)
    with pytest.raises(ValueError, match="not a space point id"):
        point_from_id("a/b")


@pytest.mark.parametrize(
    "op_name,constructs,classes",
    [
        ("field_renamed", ("struct",), {"struct": "member_rename"}),
        # One operator, two split constructs: the record and the function removed.
        (
            "func_removed_and_private_record_grew",
            ("struct", "function"),
            {"struct": "insert_middle_shifts", "function": "function_removed"},
        ),
    ],
)
def test_declared_constructs_and_classes_are_read_from_the_operator(
    op_name: str, constructs: tuple[str, ...], classes: dict[str, str]
) -> None:
    op = OP_BY_NAME[op_name]
    assert op_constructs(op) == constructs
    assert {con: edit_class(op, con) for con in constructs if con in SPLIT} == classes


def test_function_edits_name_the_signature_part_they_change() -> None:
    """Spot-check placements against the edit each operator's text makes."""
    want = {
        "func_param_append": "param_added",
        "params_reordered": "params_reordered",
        "func_became_extern_c": "language_linkage_change",
        "func_became_weak": "binding_change",
        "comment_only": "declaration_text_only",
    }
    for op_name, cls in want.items():
        assert edit_class(OP_BY_NAME[op_name], "function") == cls, op_name


@pytest.mark.parametrize(
    "edit",
    [
        "default_argument_changed",
        "exception_spec_change",
        "language_linkage_change",
        "overload_added",
    ],
)
def test_a_cxx_only_function_edit_has_no_c_point(edit: str) -> None:
    """C has no default arguments, exception specifications, language linkage
    or overloads: such a point is infeasible in C and feasible in C++."""
    c_points = {
        p
        for p in space.feasible_points()
        if p.construct == "function" and p.lang == "c"
    }
    cxx_points = {
        p
        for p in space.feasible_points()
        if p.construct == "function" and p.lang == "c++"
    }
    assert edit not in {p.edit for p in c_points}
    assert edit in {p.edit for p in cxx_points}
    # Every other function class keeps its C points.
    assert {p.edit for p in c_points} == EXPECTED_FUNCTION - {
        "default_argument_changed",
        "exception_spec_change",
        "language_linkage_change",
        "overload_added",
    }
