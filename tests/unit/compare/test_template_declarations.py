# SPDX-License-Identifier: Apache-2.0
"""``compare/template_declarations`` over hand-written rows.

``tests/test_template_declarations_integration.py`` judges the same rules
against a compiler. The parameter-list rule is checked here on every pair of
short lists, against an enumeration of the argument lists each one takes.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import pytest

from abicheck.checker import compare
from abicheck.compare.source_names import diff_source_names
from abicheck.compare.template_instance_absence import TemplateInstanceAbsence
from abicheck.model import AbiSnapshot, RecordType, source_name_table as keys
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.fact import Fact
from abicheck.model.identity import entity_id_for_typedef
from abicheck.model.occurrence import OccurrenceId
from abicheck.model.semantic_ir import CanonicalEntity, SemanticIR

MARK = {keys.TEMPLATES_MODELLED: "", keys.SPECIALIZATIONS_MODELLED: ""}


def snap(table: dict[str, Any], *types: RecordType) -> AbiSnapshot:
    rows = {k: v if isinstance(v, str) else json.dumps(v) for k, v in table.items()}
    snapshot = AbiSnapshot(library="lib.so", version="1", cxx_source_names=MARK | rows)
    snapshot.declarations.types.extend(types)
    return snapshot


def found(old: dict[str, Any], new: dict[str, Any]) -> list[tuple[str, str]]:
    changes = diff_source_names(snap(old), snap(new))
    return sorted((c.kind.value, c.symbol) for c in changes)


# -- parameter lists

_KINDS = ("type", "template", "int")


def _lists() -> list[tuple[str, ...]]:
    """Every well-formed list of up to two parameters over three kinds."""
    out: list[tuple[str, ...]] = [()]
    for size in (1, 2):
        for kinds in itertools.product(_KINDS, repeat=size):
            for ends in itertools.product(("", "=", "..."), repeat=size):
                # A default is followed by defaults, a pack ends the list.
                if "..." in ends[:-1] or ("=" in ends[:-1] and ends[-1] == ""):
                    continue
                out.append(tuple(k + e for k, e in zip(kinds, ends, strict=True)))
    return out


def _takes(parameters: tuple[str, ...], arguments: tuple[str, ...]) -> bool:
    """[temp.arg]: whether a use may write *arguments*, one kind per argument."""
    for index, parameter in enumerate(parameters):
        if parameter.endswith("..."):
            return all(a == parameter[:-3] for a in arguments[index:])
        if index >= len(arguments):
            return parameter.endswith("=")
        if arguments[index] != parameter.removesuffix("="):
            return False
    return len(arguments) <= len(parameters)


_USES = [u for n in range(4) for u in itertools.product(_KINDS, repeat=n)]


def _lost(old: tuple[str, ...], new: tuple[str, ...]) -> set[tuple[str, ...]]:
    return {u for u in _USES if _takes(old, u) and not _takes(new, u)}


@pytest.mark.parametrize("old", _lists(), ids=",".join)
def test_a_parameter_list_finding_means_a_use_is_lost(old: tuple[str, ...]) -> None:
    row = f"{keys.TEMPLATE_PARAMETERS}n::X"
    for new in _lists():
        reported = {k for k, _ in found({row: list(old)}, {row: list(new)})}
        lost = _lost(old, new)
        # A use that new only finds too short is the arity rule's.
        unfit = {
            use
            for use in lost
            if not any(
                longer[: len(use)] == use for longer in _USES if _takes(new, longer)
            )
        }
        assert bool(reported) is bool(unfit), (old, new, lost)


def test_another_constant_type_is_a_risk_only() -> None:
    row = f"{keys.TEMPLATE_PARAMETERS}X"
    for old, new in (("int", "long"), ("int", "Color"), ("size_t", "int")):
        (change,) = diff_source_names(snap({row: [old]}), snap({row: [new]}))
        assert change.effective_verdict is Verdict.COMPATIBLE_WITH_RISK
    (other,) = diff_source_names(snap({row: ["int"]}), snap({row: ["type"]}))
    assert other.effective_verdict is None


_LIMITS = {
    "bool": (0, 1),
    "signed char": (-128, 127),
    "unsigned char": (0, 255),
    "short": (-32768, 32767),
    "unsigned short": (0, 65535),
    "int": (-(2**31), 2**31 - 1),
    "unsigned int": (0, 2**32 - 1),
    "long": (-(2**63), 2**63 - 1),
    "unsigned long": (0, 2**64 - 1),
}


@pytest.mark.parametrize(
    ("old", "new"), list(itertools.permutations(sorted(_LIMITS), 2))
)
def test_an_integer_parameter_that_excludes_an_old_argument(old: str, new: str) -> None:
    """[expr.const]: an argument that narrows is ill-formed."""
    row = f"{keys.TEMPLATE_PARAMETERS}X"
    (change,) = diff_source_names(snap({row: [old]}), snap({row: [new]}))
    (low, high), (least, most) = _LIMITS[old], _LIMITS[new]
    excluded = low < least or high > most
    assert (change.effective_verdict is None) is excluded


def test_an_old_snapshot_without_the_rows_proves_nothing() -> None:
    row = f"{keys.TEMPLATE_PARAMETERS}X"
    old = AbiSnapshot(
        library="l", version="1", cxx_source_names={keys.TEMPLATES_MODELLED: ""}
    )
    new = snap({row: ["type"], f"{keys.TEMPLATE_SPECIALIZATIONS}X": {"int": "[]"}})
    assert diff_source_names(old, new) == diff_source_names(new, old) == []


def test_the_members_of_unrelated_definitions_are_not_compared() -> None:
    params, layout = (
        f"{family}X" for family in (keys.TEMPLATE_PARAMETERS, keys.TEMPLATE_CLASS)
    )
    old = {params: ["int"], layout: [[], [["a", "int"]]]}
    assert found(old, {params: ["type"], layout: [[], [["a", "long"]]]}) == [
        ("template_parameter_list_changed", "X")
    ]
    assert found(old, {params: ["int"], layout: [[], [["a", "long"]]]}) == [
        ("type_field_type_changed", "X")
    ]
    # X<3> is on both sides of a narrowed constant.
    assert found(old, {params: ["short"], layout: [[], [["a", "long"]]]}) == [
        ("template_parameter_list_changed", "X"),
        ("type_field_type_changed", "X"),
    ]


# -- specializations

_CHANGED = "class_template_specialization_changed"
_VALUE = json.dumps([["enumerator", "k", "1"]])
_OTHER = json.dumps([["enumerator", "k", "2"]])
_FIELD = json.dumps([["field", "a", "int"]])


def _class(name: str, defined: bool, specs: dict[str, str]) -> dict[str, Any]:
    rows: dict[str, Any] = {f"{keys.TEMPLATE_PARAMETERS}{name}": ["type"]}
    if defined:
        rows[f"{keys.TEMPLATE_CLASS}{name}"] = [[], []]
    if specs:
        rows[f"{keys.TEMPLATE_SPECIALIZATIONS}{name}"] = specs
    return rows


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ((True, {}), (True, {"int": _VALUE}), [_CHANGED]),
        ((True, {"int": _VALUE}), (True, {}), [_CHANGED]),
        ((True, {"int": _VALUE}), (True, {"int": _OTHER}), [_CHANGED]),
        ((True, {"int": _VALUE}), (True, {"int": _VALUE}), []),
        # Nothing else defines X<int> any more.
        ((False, {"int": _FIELD}), (False, {}), ["type_removed"]),
        ((False, {"int": _FIELD}), (True, {}), [_CHANGED]),
        ((False, {}), (False, {"int": _FIELD}), [_CHANGED]),
    ],
)
def test_a_written_specialization(old: Any, new: Any, expected: list[str]) -> None:
    changes = found(_class("n::X", *old), _class("n::X", *new))
    assert changes == [(kind, "n::X<int>") for kind in expected]


def _members(primary: str, **written: str) -> dict[str, Any]:
    """One class template: the member names of each definition, ``*`` standing
    for a base and ``P`` for the arguments of a partial specialization."""
    spelled = {"P": "type-param-0 *"}
    names = {"": primary} | {spelled.get(k, k): v for k, v in written.items()}
    rows = {
        k: sorted(set(v.replace("*", ""))) + [""] * ("*" in v) for k, v in names.items()
    }
    row = {f"{keys.TEMPLATE_MEMBERS}X": rows}
    bodies = {
        k: json.dumps([["constant", v, "int = 1"]]) for k, v in names.items() if k
    }
    return _class("X", True, bodies) | row


@pytest.mark.parametrize(
    ("old", "new", "rejects"),
    [
        (_members("ab"), _members("ab", int="a"), {"int": True}),
        (_members("ab"), _members("ab", P="b"), {"P": True}),
        (_members("a", int="ab"), _members("a"), {"int": True}),
        (_members("a", int="ab"), _members("a", int="ac"), {"int": True}),
        (_members("a"), _members("a", int="ab"), {"int": False}),
        # A base may bring what the definition itself does not name.
        (_members("ab"), _members("ab", int="a*"), {"int": False}),
        (_members("ab*"), _members("ab", int="a"), {"int": True}),
        # The arguments may have selected, or select, the partial definition.
        (_members("ab", P="a"), _members("ab", P="a", int="a"), {"int": False}),
        (_members("a", int="ab"), _members("a", P="b"), {"int": False, "P": True}),
    ],
)
def test_members_the_selected_definition_lacks(
    old: Any, new: Any, rejects: dict[str, bool]
) -> None:
    graded = {
        "int" if c.symbol == "X<int>" else "P": c.effective_verdict is Verdict.API_BREAK
        for c in diff_source_names(snap(old), snap(new))
        if c.kind.value == _CHANGED
    }
    assert graded == rejects


@pytest.mark.parametrize("nested", ["Tag", "n::Tag *", "Box<Tag>"])
def test_a_type_only_one_side_has_selects_nothing(nested: str) -> None:
    plain, written = _class("X", True, {}), _class("X", True, {nested: _VALUE})
    without, with_type = snap(plain), snap(written, _record("n::Tag"))
    assert diff_source_names(without, with_type) == []
    assert diff_source_names(with_type, without) == []
    # A type both sides declare selected the primary before.
    changes = diff_source_names(snap(plain, _record("n::Tag")), with_type)
    assert [c.kind.value for c in changes] == [_CHANGED]


def test_a_new_template_brings_its_specializations() -> None:
    assert _CHANGED not in dict(found({}, _class("X", True, {"int": _VALUE})))


# -- bodies, overloads and additions

_F = f"{keys.TEMPLATE_FUNCTION}f"
_T, _P = ["int", ["type-param-0"], ""], ["int", ["type-param-0 *"], ""]


@pytest.mark.parametrize(
    ("name", "symbol"), [("n::f", "n::f"), ("n::X::{ctor}", "n::X::X")]
)
def test_a_body_is_compared_under_its_own_signature(name: str, symbol: str) -> None:
    row = keys.TEMPLATE_BODIES + name
    old = {row: {"(int)": "a", "(long)": "b"}}
    assert found(old, {row: {"(int)": "a", "(long)": "c"}}) == [
        ("template_body_changed", symbol)
    ]
    # An overload that is gone or new is a change of the signature rows.
    assert found(old, {row: {"(int)": "a", "(char)": "c"}}) == []
    assert found(old, {}) == []


@pytest.mark.parametrize(
    ("old", "new", "kinds"),
    [
        ([_T], [_T, _P], ["overload_added"]),
        ([_T, _P], [_T, _P, ["int", ["int"], ""]], ["func_added"]),
        # One more defaulted parameter still is the old function.
        ([_T], [["int", ["type-param-0", "int="], ""]], []),
        # A pack of the same form takes the old argument.
        ([_T], [["int", ["type-param-0..."], ""]], []),
        ([_P], [["int", ["type-param-0 *..."], ""]], []),
        (
            [_T],
            [["int", ["type-param-0 *..."], ""]],
            ["header_only_function_params_changed"],
        ),
        (
            [["int", ["int"], ""]],
            [["int", ["type-param-0 &&..."], ""]],
            ["header_only_function_params_changed"],
        ),
    ],
)
def test_an_overload_set_of_templates(old: Any, new: Any, kinds: list[str]) -> None:
    assert [k for k, _ in found({_F: old}, {_F: new})] == kinds


def test_additions_are_not_repeated_for_a_new_class() -> None:
    added = {
        f"{keys.TEMPLATE_CLASS}X": [[], []],
        f"{keys.TEMPLATE_FUNCTION}X::get": [_T],
        f"{keys.TEMPLATE_FUNCTION}g": [_T],
        f"{keys.TEMPLATE_ALIAS}A": "type-param-0 *",
    }
    assert found({}, added) == [("func_added", "g"), ("typedef_added", "A")]


# -- explicit instantiations


def _record(name: str) -> RecordType:
    return RecordType(name=name, kind="struct", qualified_name=name)


@pytest.mark.parametrize(
    ("after", "vanished"),
    [
        (_class("n::X", True, {"char": _FIELD}), True),
        (_class("n::X", True, {"char": _FIELD, "long": _FIELD}), True),
        # The instance may have come from the specialization that is gone.
        (_class("n::X", True, {}), False),
        (_class("n::X", False, {"char": _FIELD}), False),
        ({}, False),
    ],
)
def test_an_instance_goes_with_its_template(after: Any, vanished: bool) -> None:
    record = _record("n::X<int>")
    old = snap(_class("n::X", True, {"char": _FIELD}), record)
    absence = TemplateInstanceAbsence(snap(after), old)
    assert absence.specialization_vanished(record) is vanished


def test_a_defaulted_parameter_is_never_mandatory() -> None:
    """CastXML names each instance's arguments, defaults included."""

    def side(parameters: list[str], instance: str) -> AbiSnapshot:
        snapshot = snap({f"{keys.TEMPLATE_PARAMETERS}X": parameters}, _record(instance))
        return snapshot

    def kinds(new: list[str], instance: str) -> set[str]:
        result = compare(side(["type"], "X<char>"), side(new, instance))
        return {c.kind.value for c in result.changes}

    mandatory = "mandatory_template_param_added"
    assert mandatory not in kinds(["type", "type="], "X<char, int>")
    assert mandatory not in kinds(["type", "type..."], "X<char>")
    assert mandatory in kinds(["type", "type"], "X<char, int>")


@pytest.mark.parametrize("target", ["const type-param-0 *", "type-param-0 **", "int *"])
def test_a_retargeted_alias_template_is_a_source_break(target: str) -> None:
    """A signature or a member that uses it is compared by its own finding."""
    row = f"{keys.TEMPLATE_ALIAS}P"
    old, new = snap({row: "type-param-0 *"}), snap({row: target})
    for side, spelled in ((old, "T *"), (new, target.replace("type-param-0", "T"))):
        eid = entity_id_for_typedef((), "P")
        side.declarations.typedefs["P"] = spelled
        side.declarations.typedefs_qualified["P"] = spelled
        side.declarations.typedef_entity_ids["P"] = eid
        entity = CanonicalEntity(canonical_spelling=Fact.present(spelled))
        side.semantic_ir = SemanticIR(occurrences={OccurrenceId(eid): entity})
    result = compare(old, new)
    assert result.verdict is Verdict.API_BREAK
    assert {c.kind.value for c in result.changes} == {"typedef_base_changed"}
