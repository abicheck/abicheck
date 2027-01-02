"""The variants goal: other types, places, scopes and standards of each edit class.

``abiforge.model.api_variants`` schedules the instances, Lean computes their
outcomes and ``python -m abiforge.run.api_variants`` measures them. Here the
schedule is held to its rules, the table to the schedule and the receipts to
the generator, without a compiler. A sample of instances runs through both
compilers and both header backends.
"""

from __future__ import annotations

import platform
import re
import shutil
from collections import Counter
from itertools import combinations, product

import pytest

from abiforge import goal, variant_goal
from abiforge.model.api_variants import rules, schedule
from abiforge.model.api_variants.core import Instance
from abiforge.model.api_variants.types import (
    ALL_TYPES,
    GROWS,
    SAME_SIZE,
    SHRINKS,
    TYPES,
)
from formal.experiments.proof_coverage import conflict
from tests._integration_platform import LINUX_ONLY

TYPED = [c for c in goal.classes() if rules.is_typed(c)]


def _rows(cls: str) -> list[Instance]:
    return [i for i in variant_goal.scheduled()[cls] if i.type != "-"]


def _values(inst: Instance) -> dict[str, str]:
    return {name: getattr(inst, name) for name in rules.domain(inst.cls)}


# --- the denominator ---------------------------------------------------------


def test_every_class_has_instances() -> None:
    assert set(variant_goal.scheduled()) == set(goal.classes())
    assert all(variant_goal.scheduled().values())


def test_a_class_with_an_operand_exists_and_is_listed_once() -> None:
    for table in (rules.TYPED, rules.UNWRITTEN):
        named = [f"{c}/{e}" for c, edits in table.items() for e in edits]
        assert set(named) <= set(goal.classes())
        assert len(named) == len(set(named))
    assert not any(
        e in rules.UNWRITTEN.get(c, ()) for c, es in rules.TYPED.items() for e in es
    )


@pytest.mark.parametrize("cls", TYPED)
def test_every_scheduled_instance_exists(cls: str) -> None:
    rows = _rows(cls)
    assert len(rows) == len(set(rows))
    assert {rules.problem(i) for i in rows} == {""}


#: One class per schema and strength; the search below visits every row.
_SEARCHED = (
    "struct/insert_tail_absorbed",
    "struct/member_access_change",
    "struct/record_triviality_change",
    "struct/pointee_rename",
    "union/union_member_added_grows",
    "function/param_added_defaulted"
    if rules.is_typed("function/param_added_defaulted")
    else "method/param_added_defaulted",
    "typedef/respelled",
    "callback/callback_noexcept_change",
    "variable/cv_change",
    "special_member/ctor_param_retyped",
    "special_member/conversion_retyped",
    "special_member/ctor_defaulted",
    "inheritance/base_became_virtual",
    "class_virtual/vfunc_appended",
    "class_virtual/vfunc_signature_changed",
    "template/instantiation_dropped",
)


@pytest.mark.parametrize("cls", _SEARCHED)
def test_a_value_is_missing_only_where_a_rule_excludes_it(cls: str) -> None:
    """The covering search gives up on a combination only when no row holds it.
    Every row of the domain is tried here, without the search."""
    domain = rules.domain(cls)
    strength = schedule.strength_of(cls)
    covered = {
        tuple((n, _values(i)[n]) for n in group)
        for i in _rows(cls)
        for group in combinations(domain, strength)
    }
    possible = set()
    for row in product(*domain.values()):
        chosen = dict(zip(domain, row))
        inst = Instance(cls, new_type=rules.new_type(cls, chosen["type"]), **chosen)
        if not rules.problem(inst):
            possible |= {
                tuple((n, chosen[n]) for n in group)
                for group in combinations(domain, strength)
            }
    assert covered == possible


def test_a_retype_goes_the_way_its_class_says() -> None:
    for table, relation in (
        (GROWS, lambda a, b: a < b),
        (SHRINKS, lambda a, b: a > b),
        (SAME_SIZE, lambda a, b: a == b),
    ):
        for old, new in table.items():
            assert relation(TYPES[old].size, ALL_TYPES[new].size), (old, new)


# --- the three tracks --------------------------------------------------------


def test_the_table_holds_the_schedule_and_its_outcomes() -> None:
    keys = [i.key for i in variant_goal.written()]
    assert list(variant_goal.computed()) == keys, (
        "python -m abiforge.run.api_variants schedule > formal/fixtures/"
        "api_variants.csv, then run ApiVariantsExport.lean"
    )


def test_the_instances_show_every_outcome() -> None:
    seen = Counter((c.old_client, c.rebuilt) for c in variant_goal.computed().values())
    assert set(seen) == {
        ("keeps", "accepts"),
        ("keeps", "rejects"),
        ("keeps", "differs"),
        ("breaks", "accepts"),
        ("breaks", "rejects"),
        ("breaks", "differs"),
    }


def test_the_receipts_are_of_the_instances_the_generator_writes() -> None:
    stale = [
        cls
        for cls, found in variant_goal.receipt().items()
        if found["digest"] != variant_goal.digest(variant_goal.measured(cls))
    ]
    assert stale == [], "python -m abiforge.run.api_variants measure"


def test_a_header_includes_only_what_its_release_installs() -> None:
    included = 0
    for inst in variant_goal.written():
        pair = schedule.render(inst)
        for side, text in enumerate(pair.header):
            names = re.findall(r'^#include "([^"]+)"', text, re.M)
            included += len(names)
            assert set(names) <= dict(pair.files[side]).keys(), inst.key
    assert included


def test_a_receipt_holds_instances_of_the_schedule_only() -> None:
    for cls, found in variant_goal.receipt().items():
        written = {i.key for i in variant_goal.scheduled()[cls] if schedule.renderer(i)}
        held = {i.key for i in variant_goal.measured(cls)}
        assert set(variant_goal.open_cells(cls)) <= held <= written, cls
        assert found["instances"] == len(written), cls


def test_an_open_instance_has_a_known_cause() -> None:
    """A new disagreement is fixed or explained; it does not join a list."""
    unexplained = {
        key: reason
        for cls in goal.classes()
        for key, reason in variant_goal.open_cells(cls).items()
        if not variant_goal.cause_of(Instance.parse(key))
    }
    assert unexplained == {}


def test_a_listed_cause_still_has_an_open_instance() -> None:
    cells = [
        Instance.parse(k) for c in goal.classes() for k in variant_goal.open_cells(c)
    ]
    seen = {variant_goal.cause_of(i) for i in cells}
    assert {cause.reason for cause in variant_goal.CAUSES} == seen


#: The weighted share of the scheduled instances each track covers. A share
#: may only rise. The checker's was 0.093 until the survey grew from 63 to 198
#: libraries: that added 32 classes and 4,026 instances, none of them measured.
FLOOR = {"generator": 0.937, "lean": 0.937, "checker": 0.937}


@pytest.mark.parametrize("track", variant_goal.TRACKS)
def test_a_track_keeps_what_it_covers(track: str) -> None:
    assert variant_goal.share(track, goal.classes()) >= FLOOR[track]


# --- judging a measured row --------------------------------------------------


def _computed(old: str, rebuilt: str, shown: str = "yes", others: str = "accepts"):
    return variant_goal.Computed(old, rebuilt, shown, others)


def _row(shown: str, said: str) -> dict[str, str]:
    return {
        "gcc": shown,
        "clang": shown,
        "castxml said": said,
        "clang said": said,
    }


@pytest.mark.parametrize(
    ("lean", "row", "problem"),
    [
        (_computed("breaks", "accepts"), _row("breaks/accepts", "BREAKING X"), ""),
        (_computed("breaks", "accepts"), _row("breaks/accepts", "NO_CHANGE"), "said"),
        (_computed("breaks", "accepts"), _row("keeps/accepts", "BREAKING X"), "Lean"),
        (
            _computed("breaks", "accepts", "may"),
            _row("keeps/accepts", "BREAKING X"),
            "",
        ),
        # A break the platform hides must still be reported.
        (
            _computed("breaks", "accepts", "may"),
            _row("keeps/accepts", "COMPATIBLE X"),
            "said",
        ),
        (_computed("keeps", "accepts"), _row("keeps/accepts", "BREAKING X"), "said"),
        (
            _computed("keeps", "accepts", others="breaks"),
            _row("keeps/accepts", "BREAKING X"),
            "",
        ),
        (_computed("keeps", "rejects"), _row("keeps/rejects", "API_BREAK X"), ""),
        (_computed("keeps", "rejects"), _row("keeps/accepts", "API_BREAK X"), "Lean"),
        (_computed("keeps", "accepts"), _row("keeps/accepts", "REFUSED E"), "REFUSED"),
        (
            _computed("keeps", "accepts"),
            {"gcc": "unavailable", "clang": "unavailable"},
            "no compiler",
        ),
    ],
)
def test_a_measured_row_supports_only_what_it_shows(
    lean: variant_goal.Computed, row: dict[str, str], problem: str
) -> None:
    inst = Instance("struct/reorder", "int", "-", "object", "global", "direct")
    found = variant_goal.why_not(inst, lean, row)
    assert (problem in found) if problem else found == ""


# --- through the compilers ---------------------------------------------------

# A stride moves when a generator fills an earlier gap. Keep regressions
# from each frontend on the native lane independently of that movement.
# Each of these classes covers all operand types. Keep a concrete native
# witness per edit, including both directions of the virtual-base change.
_CXX_PINNED = (
    "inheritance/base_add_nonvirtual,array,-,pointee,global,direct,c++17",
    "inheritance/base_add_virtual,memfn,-,referent,class_template,using,c++23",
    "inheritance/base_remove,rref,-,callback_parameter,namespace,direct,c++11",
    "inheritance/base_reorder,vector,-,pointee,class,typedef,c++20",
    "inheritance/base_became_virtual,ldouble,-,template_argument,global,using,c++17",
    "inheritance/base_became_nonvirtual,int128,-,plain,namespace,macro,c++11",
    "inheritance/base_layout_changed,big,-,callback_parameter,class,elaborated,c++20",
    "class_virtual/vfunc_appended,union,-,plain,class_template,elaborated,c++23",
    "class_virtual/vfunc_inserted,ushort,-,callback_parameter,class_template,direct,c++23",
    "class_virtual/vfunc_removed,ulong,-,referent,inline_namespace,direct,c++14",
    "class_virtual/vfunc_reordered,char32,-,plain,class,macro,c++14",
    "class_virtual/vfunc_signature_changed,int128,long,plain,namespace,macro,c++11",
    "class_virtual/pure_vfunc_added,uint128,-,callback_parameter,inline_namespace,direct,c++14",
    "template/instantiation_added,big,-,callback_parameter,class_template,elaborated,c++20",
    "template/instantiation_dropped,char16,-,callback_parameter,class_template,using,c++11",
)
_PINNED = (
    *_CXX_PINNED,
    "callback/callback_typedef_added,vector,-,pointee,global,typedef,c23",
    "callback/callback_typedef_removed,nullptr,-,referent,class_template,direct,c++17",
    "method/became_out_of_line,big,-,plain,class_template,macro,c++20",
    "method/nonpublic_method_removed,fnptr,-,template_argument,inline_namespace,macro,c++14",
    "method/undeleted,-,deleted_overload_defined,-,inline_namespace,-,c++17",
    "special_member/ctor_overload_added,char8,-,template_argument,class_template,macro,c++23",
    "special_member/ctor_noexcept_change,big,-,callback_parameter,class_template,elaborated,c++20",
    "struct/retype_same_layout,enum_class,int,element,class_template,typedef,c++20",
    "typedef/retarget_same_size,enum_fixed,uchar,callback_parameter,global,typedef,c23",
    "union/union_member_retyped_same_size,enum_fixed,uchar,result,class_template,elaborated,c++14",
    "variable/retyped_same_size,enum_class,int,callback_parameter,extern_c,elaborated,c++20",
)
_SAMPLE = list(
    dict.fromkeys([i.key for i in variant_goal.written()][::97] + list(_PINNED))
)


def test_native_regressions_keep_their_generator() -> None:
    assert set(_PINNED) <= {i.key for i in variant_goal.written()}


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="Requires the ELF loader")
@pytest.mark.parametrize("key", _SAMPLE)
def test_an_instance_is_what_lean_and_the_checker_say(key: str) -> None:
    from abiforge.run import api_variants

    if not all(map(shutil.which, ("g++", "clang++", "castxml"))):
        pytest.skip("Requires g++, clang++ and castxml")
    inst = Instance.parse(key)
    row = api_variants.measure(inst)
    if key in variant_goal.open_cells(inst.cls):
        pytest.xfail(variant_goal.cause_of(inst))
    if set(row.values()) == {"unavailable"}:
        pytest.skip(f"No compiler here has {inst.std}")
    assert variant_goal.why_not(inst, variant_goal.computed()[key], row) == ""


def test_generated_instances_have_no_open_comparisons() -> None:
    assert not {
        c: cells for c in goal.classes() if (cells := variant_goal.open_cells(c))
    }


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="Requires g++")
def test_the_sizes_the_edits_rely_on_are_the_compilers(tmp_path) -> None:
    import subprocess

    from abiforge.model.api_variants.core import includes

    types = [t for t in ALL_TYPES.values() if t.category != "reference"]
    needs = includes("\n".join(t.header for t in types), "c++20")
    checks = "\n".join(
        f"using T{n} = {t.unit}; static_assert(sizeof(T{n}) == {t.size} && "
        f'alignof(T{n}) == {t.align}, "{t.name}");'
        for n, t in enumerate(types)
    )
    source = tmp_path / "sizes.cpp"
    source.write_text(f"{needs}\n{checks}\n")
    done = subprocess.run(
        ["g++", "-std=c++20", "-fsyntax-only", str(source)],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("cls", [Instance.parse(key).cls for key in _CXX_PINNED])
def test_cpp_operand_schedule(cls: str) -> None:
    assert rules.is_typed(cls)
    rows = _rows(cls)
    assert len(rows) == 43
    assert {row.type for row in rows} == set(TYPES)
    outcomes = set()
    for row in rows:
        assert not row.is_c
        pair = schedule.render(row)
        assert pair.header[0] != pair.header[1] or pair.source[0] != pair.source[1]
        if row.construct == "template":
            assert row.context != "extern_c"
            old, new = pair.source
            assert old != new
            assert "take(T x)" in old and "take(T x)" in new
        result = variant_goal.computed()[row.key]
        outcomes.add((result.old_client, result.rebuilt))
    if cls == "template/instantiation_added":
        assert outcomes == {("keeps", "accepts")}
    elif cls == "class_virtual/vfunc_signature_changed":
        assert outcomes == {("breaks", "accepts"), ("breaks", "rejects")}
    elif cls in {
        "inheritance/base_remove",
        "class_virtual/pure_vfunc_added",
        "class_virtual/vfunc_removed",
        "template/instantiation_dropped",
    }:
        assert outcomes == {("breaks", "rejects")}
    else:
        assert outcomes == {("breaks", "accepts")}


@pytest.mark.parametrize(
    ("cls", "std", "context", "supported"),
    [
        ("template/instantiation_added", "c17", "global", "c++11"),
        ("template/instantiation_dropped", "c23", "global", "c++11"),
        ("template/instantiation_added", "c++17", "extern_c", "c++17"),
        ("template/instantiation_dropped", "c++20", "extern_c", "c++20"),
        ("template/variable_template_changed", "c++11", "global", "c++14"),
        ("inheritance/base_add_virtual", "c23", "global", "c++11"),
        ("class_virtual/vfunc_removed", "c11", "global", "c++11"),
        ("inline_function/constexpr_added", "c23", "global", "c++11"),
        ("variable/became_inline", "c++14", "global", "c++17"),
        ("enum_fixed_underlying/underlying_type_change", "c17", "global", "c23"),
    ],
)
def test_language_restrictions(
    cls: str, std: str, context: str, supported: str
) -> None:
    def trial(language: str, scope: str) -> Instance:
        return Instance(
            cls, "int", rules.new_type(cls, "int"), "plain", scope, "direct", language
        )

    assert rules.problem(trial(std, context))
    assert conflict(cls, std, context)
    assert not rules.problem(trial(supported, "global"))
    assert not conflict(cls, supported, "global")


def test_every_scheduled_point_respects_the_language_profile() -> None:
    assert not [
        i.key
        for rows in variant_goal.scheduled().values()
        for i in rows
        if conflict(i.cls, i.std, i.context)
    ]


def test_a_second_backend_failure_is_not_hidden_by_the_first() -> None:
    inst = Instance("struct/reorder", "int", "-", "object", "global", "direct")
    row = _row("keeps/accepts", "BREAKING X")
    row["clang said"] = "BREAKING Y"
    reason = variant_goal.why_not(inst, _computed("keeps", "accepts"), row)
    assert "castxml:" in reason and "[X]" in reason
    assert "clang:" in reason and "[Y]" in reason


@pytest.mark.parametrize("key", _CXX_PINNED)
def test_unrelated_finding_cannot_certify_cpp_operand(key: str) -> None:
    inst = Instance.parse(key)
    lean = variant_goal.computed()[key]
    verdict = "BREAKING" if lean.old_client == "breaks" else "COMPATIBLE"
    row = {
        "gcc": f"{lean.old_client}/{lean.rebuilt}",
        "clang": f"{lean.old_client}/{lean.rebuilt}",
        "castxml said": f"{verdict} PUBLIC_SURFACE_GREW",
        "clang said": f"{verdict} PUBLIC_SURFACE_GREW",
    }
    reason = variant_goal.why_not(inst, lean, row)
    assert "castxml: missing" in reason and "clang: missing" in reason
