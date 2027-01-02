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
FLOOR = {"generator": 0.915, "lean": 0.915, "checker": 0.915}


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
_PINNED = (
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


@pytest.mark.parametrize("edit", ["instantiation_added", "instantiation_dropped"])
def test_instantiation_schedule(edit: str) -> None:
    from formal.experiments.proof_coverage import conflict

    rows = _rows("template/" + edit)
    assert len(rows) == 43
    for row in rows:
        invalid = row.is_c or row.context == "extern_c"
        assert conflict(row.cls, row.std, row.context) == invalid
        assert (schedule.renderer(row) is None) == invalid
        if not invalid:
            old, new = schedule.render(row).source
            assert old != new
            assert "take(T x)" in old and "take(T x)" in new


def test_variable_templates_need_cpp14() -> None:
    from formal.experiments.proof_coverage import conflict

    cls = "template/variable_template_changed"
    assert conflict(cls, "c++11", "global")
    assert not conflict(cls, "c++14", "global")


def test_a_second_backend_failure_is_not_hidden_by_the_first() -> None:
    inst = Instance("struct/reorder", "int", "-", "object", "global", "direct")
    row = _row("keeps/accepts", "BREAKING X")
    row["clang said"] = "BREAKING Y"
    reason = variant_goal.why_not(inst, _computed("keeps", "accepts"), row)
    assert "castxml:" in reason and "[X]" in reason
    assert "clang:" in reason and "[Y]" in reason
