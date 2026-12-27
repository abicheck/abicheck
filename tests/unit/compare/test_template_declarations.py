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
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    RecordType,
    TypeField,
    Variable,
    source_name_table as keys,
)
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


def test_only_a_constant_type_known_to_hold_every_value_is_a_risk() -> None:
    """An enumeration takes no integer, and a name that is no integer type is
    one: the extractor writes what an alias stands for."""
    row = f"{keys.TEMPLATE_PARAMETERS}X"
    (wider,) = diff_source_names(snap({row: ["int"]}), snap({row: ["long"]}))
    assert wider.effective_verdict is Verdict.COMPATIBLE_WITH_RISK
    for old, new in (("int", "Color"), ("Color", "int"), ("int", "type")):
        (change,) = diff_source_names(snap({row: [old]}), snap({row: [new]}))
        assert change.effective_verdict is None


#: ``long`` has 32 bits on Windows, and a header does not say where it is used.
_WINDOWS = {"long": (-(2**31), 2**31 - 1), "unsigned long": (0, 2**32 - 1)}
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
    excluded = False
    for limits in (_LIMITS, {**_LIMITS, **_WINDOWS}):
        (low, high), (least, most) = limits[old], limits[new]
        excluded |= low < least or high > most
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
        rows[f"{keys.TEMPLATE_LAYOUT}{name}"] = {"": "primary", **specs}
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


_POINTERS = "type-param-0 *"


def _body(*members: tuple[str, str, str]) -> str:
    return json.dumps(members)


@pytest.mark.parametrize(
    ("old", "new", "grade"),
    [
        # Another order, type, count or base moves what an object holds.
        ("a int,b int", "b int,a int", Verdict.BREAKING),
        ("a int,b int", "a int", Verdict.BREAKING),
        ("a int", "a int,b int", Verdict.BREAKING),
        ("a int", "a long", Verdict.BREAKING),
        ("*A,a int", "*B,a int", Verdict.BREAKING),
        # Another name moves nothing, yet a use of the old one is rejected.
        ("a int,b int", "c int,b int", Verdict.API_BREAK),
        ("a int", "a const int", None),
    ],
)
@pytest.mark.parametrize("hidden", ["", keys.HIDDEN_MEMBER])
def test_a_specialization_that_moves_its_members(
    old: str, new: str, grade: Verdict | None, hidden: str
) -> None:
    def side(text: str) -> dict[str, Any]:
        members = [m.split(" ", 1) for m in text.split(",")]
        body = _body(
            *(
                ("base", m[0][1:], "public")
                if m[0].startswith("*")
                else (f"{hidden}field", m[0], m[1])
                for m in members
            )
        )
        names = {
            "": ["z"],
            _POINTERS: [m[0] for m in members if not m[0].startswith("*")],
        }
        return _class("X", True, {_POINTERS: body}) | {
            f"{keys.TEMPLATE_MEMBERS}X": names
        }

    (change,) = diff_source_names(snap(side(old)), snap(side(new)))
    assert change.kind.value == _CHANGED
    assert change.effective_verdict is grade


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
_PARAMS = "header_only_function_params_changed"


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
        # The function's address has another type, whatever its calls accept.
        ([_T], [["int", ["type-param-0", "int="], ""]], [_PARAMS]),
        ([_T], [["int", ["type-param-0..."], ""]], [_PARAMS]),
        ([_P], [["int", ["type-param-0 *..."], ""]], [_PARAMS]),
        # Beside the old one it is an addition, not its replacement.
        ([_T], [_T, ["int", ["type-param-0", "int="], ""]], ["overload_added"]),
        ([_T], [_T, ["int", ["type-param-0..."], ""]], ["overload_added"]),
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


def _defaults(signature: list[Any], *defaults: str | None) -> dict[str, Any]:
    result, parameters, _ = signature
    return {f"function f({result} ({', '.join(parameters)}))": defaults}


def _head(signature: list[Any], *parameters: str, flags: Any = ()) -> dict[str, Any]:
    _, types, qualifiers = signature
    spelled = " ".join(filter(None, (f"({', '.join(types)})", qualifiers)))
    return {keys.TEMPLATE_HEAD + "f": {spelled: [[list(parameters), list(flags)]]}}


_AB = ["int", ["type-param-0", "type-param-1"], ""]


@pytest.mark.parametrize(
    ("old", "old_defaults", "new", "safe"),
    [
        (_T, (None,), ["int", ["type-param-0..."], ""], True),
        (_AB, (None, None), ["int", ["type-param-0..."], ""], True),
        (_AB, (None, None), ["int", ["type-param-0", "type-param-1..."], ""], True),
        # f(1, {}) used the default.
        (_AB, (None, "int"), ["int", ["type-param-0", "type-param-1..."], ""], False),
        # f<int, char>(1) wrote an argument no parameter names.
        (_T, (None, None), ["int", ["type-param-0..."], ""], False),
        # One T for both arguments: f(1L, {}) deduced it from the first.
        (
            ["int", ["type-param-0", "type-param-0"], ""],
            (None,),
            ["int", ["type-param-0..."], ""],
            False,
        ),
        # f<int, char>(...) names them in the other order.
        (
            ["int", ["type-param-1", "type-param-0"], ""],
            (None, None),
            ["int", ["type-param-0..."], ""],
            False,
        ),
        # Nothing states the old parameter list.
        (_T, None, ["int", ["type-param-0..."], ""], False),
    ],
)
def test_a_pack_is_a_risk_only_when_it_takes_every_use(
    old: Any, old_defaults: Any, new: Any, safe: bool
) -> None:
    pack = int(new[1][-1].split("-")[2].split(".")[0])
    heads = [
        _head(old, *["type"] * len(old_defaults or ())),
        _head(new, *["type"] * pack, "type..."),
    ]
    before, after = snap({_F: [old]} | heads[0]), snap({_F: [new]} | heads[1])
    if old_defaults is not None:
        before.cxx_template_defaults = _defaults(old, *old_defaults)
    after.cxx_template_defaults = _defaults(new, *(None,) * (pack + 1))
    (change,) = diff_source_names(before, after)
    assert change.kind.value == _PARAMS
    assert (change.effective_verdict is Verdict.COMPATIBLE_WITH_RISK) is safe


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
        # A new partial specialization can be the instance's origin now.
        (
            _class("n::X", True, {"char": _FIELD, "type-param-0 *": _FIELD}),
            False,
        ),
        # The instance may have come from the specialization that is gone.
        (_class("n::X", True, {}), False),
        (_class("n::X", False, {"char": _FIELD}), False),
        ({}, False),
        # The layout changed, or nothing states it.
        (
            _class("n::X", True, {"char": _FIELD})
            | {f"{keys.TEMPLATE_LAYOUT}n::X": {"": "other", "char": _FIELD}},
            False,
        ),
        (
            _class("n::X", True, {"char": _FIELD})
            | {f"{keys.TEMPLATE_LAYOUT}n::X": {"char": _FIELD}},
            False,
        ),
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
        snapshot.from_headers = True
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


def _function(symbol: str, result: str, *params: str, c: bool = False) -> Function:
    return Function(
        name="f",
        mangled=symbol,
        return_type=result,
        params=[Param(name="", type=p) for p in params],
        is_extern_c=c,
    )


@pytest.mark.parametrize(
    ("uses", "resolved"),
    [
        ({}, True),
        # The symbol names what a C++ parameter resolves to.
        ({"functions": [_function("_Z1fPi", "int", "P<int>")]}, True),
        ({"functions": [_function("f", "int", "P<int>", c=True)]}, False),
        ({"functions": [_function("_Z1fv", "P<int>")]}, False),
        ({"functions": [_function("_Z1fv", "Pod<int>")]}, True),
        ({"variables": [Variable(name="v", mangled="v", type="P<int>")]}, False),
        (
            {
                "types": [
                    RecordType(
                        name="S",
                        kind="struct",
                        fields=[TypeField(name="m", type="n::P<int>")],
                    )
                ]
            },
            False,
        ),
        # Another alias of it carries the use on.
        (
            {
                "typedefs": {"W": "P<int>"},
                "functions": [_function("_Z1fv", "const W *")],
            },
            False,
        ),
        ({"typedefs": {"W": "P<int>"}}, True),
        ({"table": {f"{keys.TEMPLATE_CLASS}X": [[], [["a", "P<int>"]]]}}, False),
        ({"table": {_F: [["P<type-param-0>", ["type-param-0"], ""]]}}, True),
        (
            {
                "table": {_F: [["P<type-param-0>", ["type-param-0"], ""]]},
                "functions": [_function("_Z1fIiEPT_S0_", "int *", "int")],
            },
            False,
        ),
    ],
)
def test_a_use_of_the_alias_that_no_record_resolves(uses: Any, resolved: bool) -> None:
    """A library that hands out ``P<int>`` breaks a built client; a finding may
    drop to a source break only when no declaration does."""
    row = f"{keys.TEMPLATE_ALIAS}P"
    old = snap({row: "type-param-0 *", **uses.get("table", {})}, *uses.get("types", ()))
    old.declarations.functions.extend(uses.get("functions", ()))
    old.declarations.variables.extend(uses.get("variables", ()))
    old.declarations.typedefs_qualified.update(uses.get("typedefs", {}))
    new = snap({row: "type-param-0", **uses.get("table", {})})
    change = next(c for c in diff_source_names(old, new) if c.symbol == "P")
    assert (change.effective_verdict is Verdict.API_BREAK) is resolved
