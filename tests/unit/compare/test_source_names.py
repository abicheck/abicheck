# SPDX-License-Identifier: Apache-2.0
"""``compare/source_names`` over hand-written name tables.

``tests/test_source_names_integration.py`` judges the same rules against a
compiler. Here each row states a table a header would give and the finding a
C++ caller needs, so every rule and its quiet twin run without a toolchain.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from abicheck.compare.source_names import diff_source_names
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import (
    AbiSnapshot,
    Function,
    RecordType,
    TypeField,
    Variable,
    Visibility,
    source_name_table as keys,
)
from abicheck.model.castxml_source_contract import SPECIALIZATION_PATTERN


def fn(name: str, mangled: str, **extra: Any) -> Function:
    return Function(
        name=name,
        mangled=mangled,
        return_type="int",
        visibility=Visibility.PUBLIC,
        **extra,
    )


def snap(table: dict[str, Any] | None, **extra: Any) -> AbiSnapshot:
    rows = table and {
        k: v if isinstance(v, str) else json.dumps(v) for k, v in table.items()
    }
    return AbiSnapshot(library="lib.so", version="1", cxx_source_names=rows, **extra)


def found(old: AbiSnapshot, new: AbiSnapshot) -> list[tuple[str, str]]:
    return sorted((c.kind.value, c.symbol) for c in diff_source_names(old, new))


def member(
    owner: str,
    name: str,
    params: str = "(int)",
    symbol: str = "",
    access: str = "public",
) -> list[str]:
    return ["function", owner, name, params, symbol, access]


B, D = (
    RecordType(name="B", kind="struct"),
    RecordType(name="D", kind="struct", bases=["B"]),
)
BG = fn("B::g", "_ZN1B1gEi")
G = member("B", "g", symbol="_ZN1B1gEi")
CLASSES = {"types": [B, D], "functions": [BG]}
USING_G = {"using D::g": [G]}
REMOVED = "using_declaration_removed"
MARK = {keys.TEMPLATES_MODELLED: ""}


def sig(result: str, *params: str, quals: str = "") -> list[Any]:
    return [result, list(params), quals]


def test_an_unmodelled_side_proves_nothing() -> None:
    table = {"namespace-alias a": "x"}
    assert found(snap(None), snap({"other": ""})) == []
    assert found(snap(table), snap(None)) == []
    assert found(snap(table), snap(table)) == []


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        # Lookup stops at the class's own overload.
        ({"hidden D::g": [G]}, [(REMOVED, "D::g")]),
        # Plain public inheritance still finds the member.
        ({}, []),
        # The class now declares the same signature itself.
        ({"hidden D::g": [G], "own D::g": ["(int)"]}, []),
        # The base stopped being public.
        ({"nonpublic-bases D": ["B"]}, [(REMOVED, "D::g")]),
        # Another using-declaration names the same function.
        ({"using D::g": [[*G[:4], "other", "public"]], "x": ""}, []),
    ],
)
def test_a_class_using_declaration(
    after: dict[str, Any], expected: list[tuple[str, str]]
) -> None:
    assert found(snap(USING_G, **CLASSES), snap(after, **CLASSES)) == expected


def test_a_base_member_that_is_gone_is_not_a_lost_using() -> None:
    new = snap({"hidden D::g": [G]}, types=[B, D])
    assert found(snap(USING_G, **CLASSES), new) == []


def test_the_class_itself_is_gone() -> None:
    assert found(snap(USING_G, **CLASSES), snap({}, types=[B], functions=[BG])) == []


def test_a_protected_member_and_an_inherited_constructor() -> None:
    protected = {"using D::g": [[*G[:5], "protected"]]}
    assert found(snap(protected, **CLASSES), snap({}, **CLASSES)) == [(REMOVED, "D::g")]
    ctor = {"using D::{ctor}": [member("B", "{ctor}")]}
    (change,) = diff_source_names(snap(ctor, **CLASSES), snap({}, **CLASSES))
    assert (change.symbol, change.old_value) == ("D::D", "B::B(int)")


def test_a_nonpublic_base_reached_through_another_class() -> None:
    mid = RecordType(name="n::M", qualified_name="n::M", kind="struct", bases=["B"])
    types = [B, mid, RecordType(name="D", kind="struct", bases=["n::M"])]
    after = {"nonpublic-bases D": ["n::M"]}
    pair = (
        snap(USING_G, types=types, functions=[BG]),
        snap(after, types=types, functions=[BG]),
    )
    assert found(*pair) == [(REMOVED, "D::g")]


@pytest.mark.parametrize(
    ("old", "new", "old_extra", "new_extra", "expected"),
    [
        ({"using n::S": [["type", "a", "S", "", "", ""]]}, {}, {}, {}, ["n::S"]),
        # The namespace declares the name itself now.
        (
            {"using n::S": [["type", "a", "S", "", "", ""]]},
            {},
            {},
            {"typedefs_qualified": {"n::S": "int"}},
            [],
        ),
        # Both spellings name the same entity.
        (
            {"using n::f": [member("a", "f", symbol="x")]},
            {"using n::f": [member("a", "f", symbol="y")]},
            {},
            {},
            [],
        ),
        # ``std_reexport_removed`` owns a re-exported standard name.
        (
            {"using abs": [member("", "abs")]},
            {},
            {"std_reexports": {"abs": "std::abs"}},
            {"std_reexports": {}},
            [],
        ),
        ({"using n::v": [["type", "std", "vector", "", "", ""]]}, {}, {}, {}, []),
        ({"using-directive api impl": ""}, {}, {}, {}, ["api"]),
    ],
)
def test_a_namespace_using_declaration(
    old: Any, new: Any, old_extra: Any, new_extra: Any, expected: list[str]
) -> None:
    def make(table: Any, extra: Any) -> AbiSnapshot:
        extra = dict(extra)
        typedefs = extra.pop("typedefs_qualified", None)
        made = snap({**table, "x": str(id(table))}, **extra)
        if typedefs:
            made.declarations.typedefs_qualified.update(typedefs)
        return made

    assert found(make(old, old_extra), make(new, new_extra)) == [
        (REMOVED, name) for name in expected
    ]


@pytest.mark.parametrize(
    ("after", "types", "expected"),
    [
        ({}, [], 1),
        ({"namespace-alias cur": "v2"}, [], 1),
        ({"namespace-alias cur": "v1", "x": ""}, [], 0),
        ({}, [RecordType(name="cur::S", kind="struct")], 0),
    ],
)
def test_a_namespace_alias(after: Any, types: Any, expected: int) -> None:
    changes = found(snap({"namespace-alias cur": "v1"}), snap(after, types=types))
    assert changes == [("namespace_alias_changed", "cur")] * expected


def test_a_member_that_starts_hiding_a_base_overload() -> None:
    hides = {"hidden D::g": [G]}
    kind = ("base_member_hidden", "D::g")
    assert found(snap({}, **CLASSES), snap(hides, **CLASSES)) == [kind]
    # It was hidden, declared or inaccessible before.
    for before in ({**hides, "x": ""}, {"own D::g": ["(int)"]}):
        assert found(snap(before, **CLASSES), snap(hides, **CLASSES)) == []
    assert found(snap({}, types=[B]), snap(hides, **CLASSES)) == []
    # A removed using-declaration is reported once, as itself.
    assert found(snap(USING_G, **CLASSES), snap(hides, **CLASSES)) == [
        (REMOVED, "D::g")
    ]


def test_a_deleted_overload_joins_a_set() -> None:
    deleted = {"deleted f(int)": "f\n_Z1fi"}
    double = fn("f", "_Z1fd")
    kind = ("deleted_overload_added", "f(int)")
    assert found(snap({}, functions=[double]), snap(deleted)) == [kind]
    assert found(snap({}), snap(deleted)) == []
    assert found(snap({}, functions=[double, fn("f", "_Z1fi")]), snap(deleted)) == []


@pytest.mark.parametrize("symbol", ["_Z1t", "t"])
def test_a_thread_local_that_needs_a_dynamic_initializer(symbol: str) -> None:
    before, after = {f"constinit-tls {symbol}": ""}, {f"plain-tls {symbol}": ""}
    elf = ElfMetadata(symbols=[ElfSymbol(name="_ZTH1t")])
    assert found(snap(before), snap(after, elf=elf)) == [
        ("tls_constant_initialization_lost", symbol)
    ]
    assert found(snap(before), snap(after)) == []


def test_contract_attributes() -> None:
    table = [
        {"attributes _Z1f": "pure"},
        {"attributes _Z1f": "noreturn,warn_unused_result"},
    ]
    functions = [fn("f", "_Z1f", contract_attributes=["noreturn"])]
    assert found(*(snap(t, functions=functions) for t in table)) == [
        ("func_contract_attribute_added", "_Z1f"),
        ("func_contract_attribute_removed", "_Z1f"),
    ]
    assert found(*(snap(t) for t in table)) == []


ADDED = "overload_added"


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ([sig("T0", "T0")], None, "inline_function_removed"),
        ([sig("T0", "T0")], [sig("T0", "T0*")], "header_only_function_params_changed"),
        ([sig("T0", "T0")], [sig("int", "T0")], "func_return_changed"),
        ([sig("T0", "T0")], [sig("int", "T0"), sig("T0")], "func_return_changed"),
        ([sig("T0", "T0")], [sig("int", "T0*")], "header_only_function_params_changed"),
        # int (*)(int) can no longer be initialized with it.
        (
            [sig("T0", "T0")],
            [sig("T0", "T0", "int=")],
            "header_only_function_params_changed",
        ),
        ([sig("T0", "T0")], [sig("T0", "T0=")], "param_default_value_added"),
        ([sig("T0", "T0")], [sig("T0", "T0", "int="), sig("T0", "T0")], ADDED),
        (
            [sig("T0", "T0")],
            [sig("T0", "T0", "int")],
            "header_only_function_params_changed",
        ),
        ([sig("T0", "T0=")], [sig("T0", "T0")], "header_only_function_params_changed"),
        (
            [sig("T0", "T0")],
            [sig("T0", "T0="), sig("T0")],
            [ADDED, "param_default_value_added"],
        ),
        *(
            (
                [sig("T0")],
                [sig("T0", quals=quals)],
                "header_only_function_params_changed",
            )
            for quals in ("const", "&", "const &&")
        ),
        (
            [sig("T0", quals="const")],
            [sig("T0")],
            "header_only_function_params_changed",
        ),
    ],
)
@pytest.mark.parametrize("name", ["n::f", "n::Box::{ctor}"])
def test_a_template_function(
    name: str, before: Any, after: Any, expected: str | list[str]
) -> None:
    row = keys.TEMPLATE_FUNCTION + name
    old = snap({**MARK, row: before})
    new = snap({**MARK, **({} if after is None else {row: after}), "x": ""})
    display = name.replace("{ctor}", "Box")
    kinds = [expected] if isinstance(expected, str) else expected
    if display != name:  # a constructor has no address to become ambiguous
        kinds = ["func_added" if kind == ADDED else kind for kind in kinds]
    assert found(old, new) == [(kind, display) for kind in kinds]
    # Without the marker the families were never collected.
    assert found(snap({row: before}), new) == []


def test_a_template_member_that_moved_or_went_with_its_owner() -> None:
    box = keys.TEMPLATE_CLASS + "n::Box"
    old = {
        **MARK,
        box: [[], []],
        "template-function n::Box::f": [sig("int")],
        "template-alias n::Box::type": "T0",
    }
    base = {**MARK, box: [["Base<T0>"], []], keys.TEMPLATE_CLASS + "n::Base": [[], []]}
    moved = {
        **base,
        "template-function n::Base::f": [sig("int")],
        "template-alias n::Base::type": "T0",
    }
    assert found(snap(old), snap(moved)) == [("type_base_changed", "n::Box")]
    assert found(snap(old), snap(base)) == [
        ("inline_function_removed", "n::Box::f"),
        ("type_base_changed", "n::Box"),
        ("typedef_removed", "n::Box::type"),
    ]
    assert found(snap(old), snap(MARK)) == [("type_removed", "n::Box")]


@pytest.mark.parametrize(
    "bases",
    [
        {"Box": ["Box<Ts...>"]},
        {"Box": ["Mid<T0>"], "Mid": ["Box<Ts...>"]},
        {"Box": ["Mid<T0>"], "Mid": ["n::Low<T0>"], "Low": ["Mid<Ts...>", "Box<>"]},
    ],
)
@pytest.mark.parametrize("keeper", [None, "Box", "Mid", "Low", "Base"])
def test_a_base_chain_that_leads_back_to_its_template(
    bases: dict[str, list[str]], keeper: str | None
) -> None:
    """``Pack<T, Ts...> : Pack<Ts...>`` is one template name, so a base chain can
    be a cycle. The member stays inherited only from a class on that chain."""
    pattern = {
        keys.TEMPLATE_CLASS + f"n::{name}": [[*above, "Base<T0>"], []]
        for name, above in bases.items()
    }
    table = {**MARK, **pattern, keys.TEMPLATE_CLASS + "n::Base": [[], []]}
    member_of = "template-function n::{}::f"
    kept = {} if keeper is None else {member_of.format(keeper): [sig("int")]}
    removed = ("inline_function_removed", "n::Box::f")
    result = found(
        snap({**table, member_of.format("Box"): [sig("int")]}),
        snap({**table, **kept, "x": ""}),
    )
    assert (removed not in result) == (keeper in {*bases, "Base"})


def test_a_template_alias_target() -> None:
    row = "template-alias Ptr"
    assert found(snap({**MARK, row: "T0*"}), snap({**MARK, row: "T0&"})) == [
        ("typedef_base_changed", "Ptr")
    ]


def test_a_closure_that_is_gone_belongs_to_its_variable() -> None:
    old = snap(
        {**MARK, "template-function cb::operator()": [sig("int")]},
        variables=[Variable(name="cb", mangled="cb", type="lambda")],
    )
    assert found(old, snap(MARK)) == []


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ([["a", "T0"]], "type_field_removed"),
        ([["a", "T0"], ["b", "int"], ["c", "int"]], "type_field_added"),
        ([["a", "T0"], ["b", "long"]], "type_field_type_changed"),
        ([["b", "int"], ["a", "T0"]], "type_field_offset_changed"),
    ],
)
def test_a_template_layout_no_record_shows(fields: Any, expected: str) -> None:
    row = keys.TEMPLATE_CLASS + "Box"
    old = {**MARK, row: [[], [["a", "T0"], ["b", "int"]]]}
    new = {**MARK, row: [[], fields]}
    assert found(snap(old), snap(new)) == [(expected, "Box")]
    # A recorded instantiation has its own layout finding.
    members = [TypeField(name="a", type="int")]
    shown = [RecordType(name="Box<int>", kind="struct", fields=members)]
    assert found(snap(old, types=shown), snap(new, types=shown)) == []
    # One that lists no member shows none of the change.
    empty = [RecordType(name="Box<int>", kind="struct")]
    assert found(snap(old, types=empty), snap(new, types=empty)) == [(expected, "Box")]


def test_a_variable_template_specialization() -> None:
    row = keys.TEMPLATE_VARIABLE + "v"
    old, new = {**MARK, row: {"int": "1", "T0*": "2"}}, {**MARK, row: {"int": "3"}}
    declared = {"variables": [Variable(name="v", mangled="v", type="int")]}
    kind = "variable_template_pattern_changed"
    assert found(snap(old, **declared), snap(new, **declared)) == [
        (kind, "v<T0*>"),
        (kind, "v<int>"),
    ]
    assert found(snap(old), snap(new)) == []
    # CastXML's own pattern record already reports a changed selection.
    pair = [
        snap(
            table,
            castxml_source_contracts={f"{SPECIALIZATION_PATTERN}v<int>": pattern},
            **declared,
        )
        for table, pattern in ((old, "a"), (new, "b"))
    ]
    assert found(*pair) == []


def test_a_lost_implicit_special_member() -> None:
    row = keys.SPECIAL_MEMBERS + "n::S"
    everything = dict.fromkeys(("default", "copy", "move", "destroy"), "implicit")
    old = {row: everything}

    def lost(**after: str) -> list[str]:
        return [name for _, name in found(snap(old), snap({row: after}))]

    assert lost(default="implicit", destroy="implicit") == ["n::S::S(const S&)"]
    assert lost(copy="declared", move="implicit", default="unknown") == ["n::S::~S()"]
    # CastXML records the same loss as a function.
    generated = fn("S", "__abicheck_ctor__S()", is_compiler_generated=True)
    assert found(snap(old, functions=[generated]), snap({row: {}})) == []


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        ("-m", [("module_export_removed", "n::S")]),
        ("+other", [("module_export_removed", "n::S")]),
        ("+m", []),
        (None, []),
    ],
)
def test_a_module_export(after: Any, expected: list[tuple[str, str]]) -> None:
    row = keys.MODULE_EXPORT + "n::S"
    new = {"x": "", **({} if after is None else {row: after})}
    assert found(snap({row: "+m"}), snap(new)) == expected
    assert found(snap({row: "-m"}), snap(new)) == []
