"""Check exact compiler types for parameters selecting pointer-valued data members."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.extract.headers.clang.callable_alias_types import record_alias_target_id
from abicheck.extract.headers.clang.lexical_declarations import LexicalDeclarationIndex
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import CHECKER, REFUSED
from abiforge.run.member_pointer_base_adjustment import observe_client
from abiforge.run.pointer_valued_member_fields import (
    CLASS_CALLBACK_LOOKUPS,
    EXPORT,
    CallbackLookup,
    Release,
    Spelling,
    Variation,
    build,
    parameter_type,
    replay,
)
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_modern_clang

QUALIFIED_REPLAYS = [
    pytest.param(Variation.OWNER, "", id="owner-value"),
    pytest.param(Variation.OWNER, "&", id="owner-lvalue"),
    pytest.param(Variation.DEPTH, "", id="depth-value"),
    pytest.param(Variation.DEPTH, "&", id="depth-lvalue"),
    pytest.param(Variation.QUALIFICATION, "", id="qualification-value"),
    pytest.param(Variation.QUALIFICATION, "&", id="qualification-lvalue"),
    pytest.param(Variation.QUALIFICATION, "const &", id="qualification-const-lvalue"),
    pytest.param(Variation.CALLBACK, "", id="callback-value"),
    pytest.param(Variation.CALLBACK, "&", id="callback-lvalue"),
    pytest.param(Variation.NAMESPACED_CALLBACK, "", id="namespaced-callback-value"),
    pytest.param(Variation.NAMESPACED_CALLBACK, "&", id="namespaced-callback-lvalue"),
]
REPLAYS = [
    pytest.param(*case.values, CallbackLookup.QUALIFIED, id=case.id)
    for case in QUALIFIED_REPLAYS
] + [
    pytest.param(
        Variation.NAMESPACED_CALLBACK,
        indirection,
        lookup,
        id=f"{lookup.value}-{transport}",
    )
    for lookup in CallbackLookup
    if lookup is not CallbackLookup.QUALIFIED
    for transport, indirection in (("value", ""), ("lvalue", "&"))
]


def test_ranked_lookup_requires_a_unique_prefix_with_a_valid_tail() -> None:
    before = {"kind": "FunctionDecl", "name": "before"}
    after = {"kind": "FunctionDecl", "name": "after"}

    def namespace(name, *children, identity=None):
        return {
            "kind": "NamespaceDecl",
            "name": name,
            "id": identity,
            "inner": list(children),
        }

    def nominate(identity):
        return {"kind": "UsingDirectiveDecl", "nominatedNamespace": {"id": identity}}

    item = {"kind": "CXXRecordDecl", "name": "Item"}
    distant = namespace("distant", namespace("selected", item), identity="distant")
    shared = namespace(
        "shared",
        namespace("relay", nominate("distant"), identity="relay"),
        nominate("distant"),
        nominate("relay"),
    )
    unresolved = namespace("unresolved", nominate("distant"), nominate("not-indexed"))
    parent = namespace(
        "parent",
        namespace("near", namespace("selected"), identity="near"),
        namespace("rival", namespace("selected", dict(item)), identity="rival"),
        nominate("distant"),
        nominate("near"),
        before,
        nominate("rival"),
        after,
    )
    index = LexicalDeclarationIndex(
        {"kind": "TranslationUnitDecl", "inner": [distant, shared, unresolved, parent]}
    )
    assert index.visible_name_path("selected", ("parent",), before) == (
        "parent",
        "near",
        "selected",
    )
    assert index.visible_name_path("selected::Item", ("parent",), before) is None
    assert index.visible_name_path("selected", ("parent",), after) is None
    assert index.visible_name_path("::parent::selected", (), before) is None
    assert index.visible_name_path("::shared::selected::Item", (), before) == (
        "distant",
        "selected",
        "Item",
    )
    assert index.visible_name_path("::unresolved::selected::Item", (), before) is None


def test_qualified_class_member_respects_definition_point() -> None:
    before = {"kind": "FunctionDecl", "name": "before"}
    after = {"kind": "FunctionDecl", "name": "after"}
    forward = {"kind": "CXXRecordDecl", "name": "Selected", "id": "forward"}
    alias = {
        "kind": "TypeAliasDecl",
        "name": "Alias",
        "id": "alias",
        "inner": [{"kind": "RecordType", "decl": {"id": "forward"}}],
    }
    nested = {
        "kind": "CXXRecordDecl",
        "name": "Nested",
        "completeDefinition": True,
        "inner": [{"kind": "TypeAliasDecl", "name": "Item"}],
    }
    definition = {
        **forward,
        "id": "definition",
        "completeDefinition": True,
        "inner": [nested],
    }
    index = LexicalDeclarationIndex(
        {
            "kind": "TranslationUnitDecl",
            "inner": [forward, alias, before, definition, after],
        }
    )
    for qualifier in ("Selected", "Alias"):
        name = f"::{qualifier}::Nested::Item"
        assert index.visible_name_path(name, (), before) is None
        assert index.visible_name_path(name, (), after) == (
            "Selected",
            "Nested",
            "Item",
        )
    assert index.visible_name_path("::Alias", (), after) == ("Alias",)


def test_class_alias_lookup_uses_visible_base_and_explicit_using_target() -> None:
    def record(name, *members, bases=(), virtual_bases=()):
        return {
            "kind": "CXXRecordDecl",
            "name": name,
            "completeDefinition": True,
            "bases": [
                {"type": {"qualType": base}, "isVirtual": base in virtual_bases}
                for base in bases
            ],
            "inner": list(members),
        }

    early_item = {"kind": "TypeAliasDecl", "id": "early", "name": "Item"}
    late_item = {"kind": "TypeAliasDecl", "id": "late", "name": "Item"}
    local_item = {"kind": "TypeAliasDecl", "id": "local", "name": "Item"}
    overriding_item = {"kind": "TypeAliasDecl", "id": "override", "name": "Item"}
    nested_override = {"kind": "TypeAliasDecl", "id": "nested-override", "name": "Item"}
    imported_item = {
        "kind": "UsingShadowDecl",
        "isImplicit": True,
        "target": {"id": "early", "name": "Item"},
    }
    before = {"kind": "FunctionDecl", "name": "before"}
    after = {"kind": "FunctionDecl", "name": "after"}
    forward = {"kind": "CXXRecordDecl", "name": "Relay"}
    published = {
        "kind": "NamespaceDecl",
        "name": "published",
        "inner": [
            forward,
            before,
            record("Relay", bases=("Base",)),
            record("Base", late_item),
            record("Inherited", bases=("Relay",)),
            record("Hidden", local_item, bases=("Relay",)),
            record("Blocked", {"kind": "FieldDecl", "name": "Item"}, bases=("Relay",)),
            record("Ambiguous", bases=("Base", "Relay")),
            record("Imported", imported_item, bases=("Base", "Relay")),
            record("Peer"),
            record("OneCandidate", bases=("Peer", "Relay")),
            record("Reversed", bases=("Relay", "Peer")),
            record("OtherRelay", bases=("::Base",)),
            record("Diamond", bases=("Relay", "OtherRelay")),
            {"kind": "TypeAliasDecl", "name": "BaseAlias"},
            record("Opaque", bases=("BaseAlias",)),
            record("Incomplete", bases=("Relay", "Opaque")),
            record("BlockedBranch", bases=("Relay", "Blocked")),
            record("VirtualRelay", bases=("::Base",), virtual_bases=("::Base",)),
            record("Dominating", overriding_item, bases=("VirtualRelay",)),
            record("VirtualWinner", bases=("VirtualRelay", "Dominating")),
            record("ReversedWinner", bases=("Dominating", "VirtualRelay")),
            record("SeparateBase", bases=("OtherRelay", "Dominating")),
            record("MixedBases", bases=("OtherRelay", "VirtualRelay", "Dominating")),
            record("Shared", bases=("::Base",)),
            record("SharedPeer", bases=("Shared",), virtual_bases=("Shared",)),
            record(
                "SharedWinner",
                nested_override,
                bases=("Shared",),
                virtual_bases=("Shared",),
            ),
            record("Contained", bases=("SharedWinner", "SharedPeer")),
            record(
                "ContainedAndSeparate",
                bases=("SharedWinner", "SharedPeer", "OtherRelay"),
            ),
            after,
        ],
    }
    index = LexicalDeclarationIndex(
        {
            "kind": "TranslationUnitDecl",
            "inner": [record("Base", early_item), published],
        }
    )
    assert index.visible_name_path("Relay::Item", ("published",), before) is None
    expected = {
        "Inherited": ("Base", "Item"),
        "Hidden": ("published", "Hidden", "Item"),
        "Blocked": None,
        "Ambiguous": None,
        "Imported": ("Base", "Item"),
        "OneCandidate": ("Base", "Item"),
        "Reversed": ("Base", "Item"),
        "Diamond": ("Base", "Item"),
        "Incomplete": None,
        "BlockedBranch": None,
        "VirtualWinner": ("published", "Dominating", "Item"),
        "ReversedWinner": ("published", "Dominating", "Item"),
        "SeparateBase": None,
        "MixedBases": None,
        "Contained": ("published", "SharedWinner", "Item"),
        "ContainedAndSeparate": None,
    }
    for owner, path in expected.items():
        assert index.visible_name_path(f"{owner}::Item", ("published",), after) == path


def test_unqualified_record_alias_evidence_retains_the_cv_boundary() -> None:
    record = {"kind": "RecordType", "decl": {"id": "record"}}
    direct = {"kind": "TypeAliasDecl", "inner": [record]}
    qualified = {
        "kind": "TypeAliasDecl",
        "inner": [{"kind": "QualType", "qualifiers": "const", "inner": [record]}],
    }
    assert record_alias_target_id(direct, cv_unqualified=True) == "record"
    assert record_alias_target_id(qualified, cv_unqualified=True) is None


def test_instantiated_record_alias_uses_the_substituted_type() -> None:
    argument = {"kind": "RecordType", "decl": {"id": "argument"}}
    result = {"kind": "RecordType", "decl": {"id": "result"}}
    substitution = {"kind": "SubstTemplateTypeParmType", "inner": [result]}
    alias = {"kind": "TemplateSpecializationType", "isAlias": True}
    template_argument = {"kind": "TemplateArgument", "inner": [argument]}

    def alias_target(template, *children, cv_unqualified=False):
        return record_alias_target_id(
            {"kind": "TypeAliasDecl", "inner": [{**template, "inner": list(children)}]},
            cv_unqualified=cv_unqualified,
        )

    assert alias_target(alias, template_argument, substitution) == "result"
    assert alias_target(alias, template_argument) is None
    assert (
        alias_target({**alias, "isDependent": True}, template_argument, result) is None
    )
    assert alias_target({**alias, "isAlias": False}, template_argument, result) is None
    qualified = {"kind": "QualType", "qualifiers": "const", "inner": [substitution]}
    assert alias_target(alias, template_argument, qualified) == "result"
    assert (
        alias_target(alias, template_argument, qualified, cv_unqualified=True) is None
    )


def test_specialization_member_lookup_uses_the_definition_after_a_forward_declaration() -> (
    None
):
    def specialization(
        identity: str, *, previous: str | None = None, member: str | None = None
    ) -> dict:
        node = {
            "kind": "ClassTemplateSpecializationDecl",
            "id": identity,
            "name": "Box",
        }
        if previous is not None:
            node["previousDecl"] = previous
        if member is not None:
            node["completeDefinition"] = True
            node["inner"] = [
                {
                    "kind": "TypeAliasDecl",
                    "name": "Item",
                    "inner": [{"kind": "RecordType", "decl": {"id": member}}],
                }
            ]
        return node

    alias = {
        "kind": "TypeAliasDecl",
        "name": "Selected",
        "id": "alias",
        "inner": [
            {
                "kind": "TemplateSpecializationType",
                "inner": [
                    {"kind": "TemplateArgument", "value": 0},
                    {
                        "kind": "RecordType",
                        "decl": {
                            "kind": "ClassTemplateSpecializationDecl",
                            "id": "first",
                        },
                    },
                ],
            }
        ],
    }
    before = {"kind": "FunctionDecl", "name": "before"}
    after = {"kind": "FunctionDecl", "name": "after"}
    index = LexicalDeclarationIndex(
        {
            "kind": "TranslationUnitDecl",
            "inner": [
                specialization("other", member="right"),
                specialization("first"),
                specialization("redeclared", previous="first"),
                alias,
                before,
                specialization("definition", previous="redeclared", member="left"),
                after,
            ],
        }
    )

    assert index.specialization_member_record_id("Selected::Item", (), before) is None
    assert index.specialization_member_record_id("Selected::Item", (), after) == "left"
    assert index.specialization_member_record_id("Selected::Absent", (), after) is None


@pytest.mark.parametrize(
    ("base_types", "members", "expected"),
    [
        ([{"qualType": "::Base"}], [], "value"),
        ([{"qualType": "Base"}], [], None),
        ([{"qualType": "::Base"}, {"qualType": "::Unknown"}], [], None),
        ([{"qualType": "::Base"}, {"qualType": "::Other"}], [], None),
        ([{"qualType": "::Qualified"}], [], None),
        (
            [{"qualType": "TemplateBase", "typeAliasDeclId": "template-base"}],
            [],
            "specialized-value",
        ),
        ([{"qualType": "::BaseTemplate<0>"}], [], None),
        (
            [
                {"qualType": "TemplateBase", "typeAliasDeclId": "template-base"},
                {"qualType": "::Base"},
            ],
            [],
            None,
        ),
        ([{"qualType": "::Base"}], [{"kind": "FieldDecl", "name": "Item"}], None),
        (
            [{"qualType": "::Base"}],
            [{"kind": "UsingDecl", "name": "Base::Item"}],
            None,
        ),
    ],
)
def test_specialization_inherited_lookup_requires_complete_unambiguous_type_evidence(
    base_types: list[dict], members: list[dict], expected: str | None
) -> None:
    def base(name: str, payload: dict) -> dict:
        return {
            "kind": "CXXRecordDecl",
            "name": name,
            "id": name,
            "completeDefinition": True,
            "inner": [
                {
                    "kind": "TypeAliasDecl",
                    "id": f"{name}-item",
                    "name": "Item",
                    "inner": [payload],
                }
            ],
        }

    record = {"kind": "RecordType", "decl": {"id": "value"}}
    base_specialization = {
        **base(
            "BaseTemplate", {"kind": "RecordType", "decl": {"id": "specialized-value"}}
        ),
        "kind": "ClassTemplateSpecializationDecl",
        "id": "base-specialization",
    }
    aliased_base = {
        "kind": "TypeAliasDecl",
        "id": "template-base",
        "name": "TemplateBase",
        "inner": [{"kind": "RecordType", "decl": {"id": "base-specialization"}}],
    }
    specialization = {
        "kind": "ClassTemplateSpecializationDecl",
        "name": "Box",
        "id": "specialization",
        "completeDefinition": True,
        "bases": [{"type": info} for info in base_types],
        "inner": members,
    }
    selected = {
        "kind": "TypeAliasDecl",
        "id": "selected",
        "name": "Selected",
        "inner": [{"kind": "RecordType", "decl": {"id": "specialization"}}],
    }
    function = {"kind": "FunctionDecl", "name": "read"}
    index = LexicalDeclarationIndex(
        {
            "kind": "TranslationUnitDecl",
            "inner": [
                base("Base", record),
                base("Other", {"kind": "RecordType", "decl": {"id": "other"}}),
                base("Qualified", {"kind": "QualType", "inner": [record]}),
                base_specialization,
                aliased_base,
                specialization,
                selected,
                function,
            ],
        }
    )
    assert (
        index.specialization_member_record_id("Selected::Item", (), function)
        == expected
    )


@pytest.mark.parametrize(
    ("node_id", "qualified", "expected"),
    [("chosen", False, "value"), ("other", False, None), ("chosen", True, None)],
)
def test_imported_specialization_member_requires_the_selected_unqualified_type(
    node_id: str, qualified: bool, expected: str | None
) -> None:
    record = {"kind": "RecordType", "decl": {"id": "value"}}
    target_type = {"kind": "QualType", "inner": [record]} if qualified else record
    specialization = {
        "kind": "ClassTemplateSpecializationDecl",
        "name": "Box",
        "id": "specialization",
        "completeDefinition": True,
        "inner": [
            {"kind": "UsingDecl", "name": "Base<T>::Item"},
            {
                "kind": "UsingShadowDecl",
                "isImplicit": True,
                "target": {"kind": "TypeAliasDecl", "name": "Item", "id": "chosen"},
                "inner": [
                    {"kind": "TypeAliasDecl", "id": node_id, "inner": [target_type]}
                ],
            },
        ],
    }
    alias = {
        "kind": "TypeAliasDecl",
        "name": "Selected",
        "id": "alias",
        "inner": [{"kind": "RecordType", "decl": {"id": "specialization"}}],
    }
    function = {"kind": "FunctionDecl", "name": "read"}
    index = LexicalDeclarationIndex(
        {"kind": "TranslationUnitDecl", "inner": [specialization, alias, function]}
    )
    assert (
        index.specialization_member_record_id("Selected::Item", (), function)
        == expected
    )


@pytest.mark.parametrize("malformed", ["not-a-dict", {"type": "not-a-type"}, {}])
def test_aliased_base_uses_record_identity_from_an_earlier_declaration(
    malformed,
) -> None:
    def derived(name: str, alias_id: str) -> dict:
        return {
            "kind": "CXXRecordDecl",
            "name": name,
            "completeDefinition": True,
            "bases": [
                {
                    "type": {
                        "qualType": "Base",
                        "desugaredQualType": "Base",
                        "typeAliasDeclId": alias_id,
                    }
                }
            ],
        }

    forward = {"kind": "CXXRecordDecl", "name": "Base", "id": "forward"}
    record = {"kind": "RecordType", "decl": {"id": "forward"}}
    alias = {"kind": "TypedefDecl", "name": "Alias", "id": "alias", "inner": [record]}
    complete = {
        **forward,
        "id": "definition",
        "completeDefinition": True,
        "inner": [{"kind": "TypeAliasDecl", "name": "Item"}],
    }
    route = {
        "kind": "NamespaceDecl",
        "name": "route",
        "inner": [forward, alias, complete],
    }
    damaged = derived("Damaged", "alias")
    damaged["bases"].append(malformed)
    published = {
        "kind": "NamespaceDecl",
        "name": "published",
        "inner": [
            {**complete, "id": "namesake"},
            derived("Resolved", "alias"),
            derived("Unresolved", "not-indexed"),
            damaged,
        ],
    }
    function = {"kind": "FunctionDecl", "name": "read"}
    index = LexicalDeclarationIndex(
        {"kind": "TranslationUnitDecl", "inner": [route, published, function]}
    )
    assert index.visible_name_path("::published::Resolved::Item", (), function) == (
        "route",
        "Base",
        "Item",
    )
    assert (
        index.visible_name_path("::published::Unresolved::Item", (), function) is None
    )
    assert index.direct_base_links(damaged) is None
    assert index.visible_name_path("::published::Damaged::Item", (), function) is None


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("variation", "indirection", "lookup"), REPLAYS)
def test_pointer_valued_member_field_schedule(
    tmp_path: Path,
    backend: str,
    indirection: str,
    variation: Variation,
    lookup: CallbackLookup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    reduced = tmp_path / "compact"
    reduced.mkdir()
    full = replay(
        tmp_path,
        "clang++",
        "c++20",
        backend,
        indirection,
        variation=variation,
        lookup=lookup,
    )
    compact = replay(
        reduced,
        "clang++",
        "c++20",
        backend,
        indirection,
        reduced=True,
        variation=variation,
        lookup=lookup,
    )
    assert (full["compiled_releases"], full["executed_scenarios"]) == (12, 144)
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (4, 16)
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_class_callback_lookup_route_change(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    using = CallbackLookup.CLASS_USING_ALIAS
    typedef = CallbackLookup.CLASS_TYPEDEF
    nested = CallbackLookup.NESTED_CLASS_ALIAS
    paths = {lookup: tmp_path / lookup.value for lookup in (using, typedef, nested)}
    snapshots = {
        lookup: build(
            path,
            "clang++",
            "c++20",
            backend,
            Release(False, True, Spelling.DIRECT),
            "&",
            variation=Variation.NAMESPACED_CALLBACK,
            lookup=lookup,
        )
        for lookup, path in paths.items()
    }
    for old, new in ((using, typedef), (typedef, using)):
        result = CHECKER.judge(snapshots[old], snapshots[new])
        assert (result.verdict, result.findings) == ("NO_CHANGE", ())
        assert observe_client(paths[old], paths[new]) == (23,)
    for old, new in ((using, nested), (nested, using)):
        result = CHECKER.judge(snapshots[old], snapshots[new])
        assert result.verdict == "API_BREAK"
        assert ("TYPEDEF_REMOVED", "Item") in {
            (finding.kind, finding.symbol) for finding in result.findings
        }
        assert all(finding.symbol != EXPORT for finding in result.findings)
        assert observe_client(paths[old], paths[new]) == (23,)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["clang++", "g++"])
def test_virtual_dominance_requires_the_same_base_subobject(
    tmp_path: Path, compiler: str
) -> None:
    if not shutil.which(compiler):
        pytest.skip(f"{compiler} is required")
    declarations, alias = CallbackLookup.VIRTUAL_BASE_DOMINANCE.declarations(
        "published::first"
    )
    header = Variation.NAMESPACED_CALLBACK.value.removeprefix("#pragma once\n")
    check = f"static_assert(__is_same(published::{alias}, published::first::Item));"
    command = [
        compiler,
        "-std=c++20",
        "-pedantic-errors",
        "-x",
        "c++",
        "-fsyntax-only",
        "-",
    ]
    with_virtual = header + f"namespace published {{\n{declarations}\n}}\n" + check
    run(command, tmp_path, with_virtual)
    run(
        command,
        tmp_path,
        with_virtual.replace(
            "struct Selected : Left, Right", "struct Selected : Right, Left"
        ),
    )
    separate = with_virtual.replace(
        "struct Right : virtual Base", "struct Right : Base"
    )
    rejected = run(command, tmp_path, separate, check=False)
    assert rejected.returncode == 1
    assert "Item" in rejected.stderr


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["clang++", "g++"])
@pytest.mark.parametrize(
    ("lookup", "before", "after"),
    [
        (
            CallbackLookup.IMPORTED_SPECIALIZATION_MEMBER,
            "using typename T::Item;",
            "",
        ),
        (
            CallbackLookup.IMPORT_FROM_TEMPLATE_BASE,
            "using typename Base<T>::Item;",
            "",
        ),
        (
            CallbackLookup.VIRTUAL_SPECIALIZATION_MEMBER,
            "struct Left : virtual Root",
            "struct Left : Root",
        ),
    ],
)
def test_specialization_member_lookup_rejects_competing_declarations(
    tmp_path: Path, compiler: str, lookup: CallbackLookup, before: str, after: str
) -> None:
    if not shutil.which(compiler):
        pytest.skip(f"{compiler} is required")
    declarations, _ = lookup.declarations("published::first")
    header = Variation.NAMESPACED_CALLBACK.value.removeprefix("#pragma once\n")
    source = header + f"namespace published {{\n{declarations}\n}}\n"
    command = [
        compiler,
        "-std=c++20",
        "-pedantic-errors",
        "-x",
        "c++",
        "-fsyntax-only",
        "-",
    ]
    run(command, tmp_path, source)
    assert before in declarations
    rejected = run(command, tmp_path, source.replace(before, after), check=False)
    assert rejected.returncode == 1
    assert "Item" in rejected.stderr


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_diamond_virtuality_preserves_callback_parameter(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    nonvirtual = CallbackLookup.NONVIRTUAL_CLASS_DIAMOND
    virtual = CallbackLookup.VIRTUAL_CLASS_DIAMOND
    paths = {lookup: tmp_path / lookup.value for lookup in (nonvirtual, virtual)}
    snapshots = {
        lookup: build(
            path,
            "clang++",
            "c++20",
            backend,
            Release(False, True, Spelling.DIRECT),
            "&",
            variation=Variation.NAMESPACED_CALLBACK,
            lookup=lookup,
        )
        for lookup, path in paths.items()
    }
    for old, new in ((nonvirtual, virtual), (virtual, nonvirtual)):
        result = CHECKER.judge(snapshots[old], snapshots[new])
        assert result.verdict == "BREAKING"
        assert {"Left", "Right"} <= {
            finding.symbol
            for finding in result.findings
            if finding.kind == "BASE_CLASS_VIRTUAL_CHANGED"
        }
        assert all(finding.symbol != EXPORT for finding in result.findings)
        assert observe_client(paths[old], paths[new]) == (23,)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    ("lookup", "qualified_alias", "typedef_name"),
    [
        (
            CallbackLookup.CHAINED_CLASS_BASE_ALIAS,
            "typedef const route::Chain",
            "SelectedBase",
        ),
        (CallbackLookup.CLASS_ALIAS_QUALIFIER, "using Selected = const ", "Selected"),
    ],
)
def test_cv_class_alias_preserves_callback_parameter(
    tmp_path: Path,
    backend: str,
    lookup: CallbackLookup,
    qualified_alias: str,
    typedef_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")

    release = Release(False, True, Spelling.DIRECT)
    unqualified, qualified = tmp_path / "unqualified", tmp_path / "qualified"
    declarations = CallbackLookup.declarations

    def without_cv(self: CallbackLookup, namespace: str) -> tuple[str, str | None]:
        source, argument = declarations(self, namespace)
        assert qualified_alias in source
        return source.replace(
            qualified_alias, qualified_alias.replace("const ", "")
        ), argument

    with monkeypatch.context() as fixture:
        fixture.setattr(CallbackLookup, "declarations", without_cv)
        old = build(
            unqualified,
            "clang++",
            "c++20",
            backend,
            release,
            "&",
            variation=Variation.NAMESPACED_CALLBACK,
            lookup=lookup,
        )
    new = build(
        qualified,
        "clang++",
        "c++20",
        backend,
        release,
        "&",
        variation=Variation.NAMESPACED_CALLBACK,
        lookup=lookup,
    )

    for before, after, left, right in (
        (old, new, unqualified, qualified),
        (new, old, qualified, unqualified),
    ):
        result = CHECKER.judge(before, after)
        findings = {(finding.kind, finding.symbol) for finding in result.findings}
        assert ("TYPEDEF_BASE_CHANGED", typedef_name) in findings
        assert ("TYPE_BASE_CHANGED", "Selected") not in findings
        assert all(finding.symbol != EXPORT for finding in result.findings)
        assert observe_client(left, right) == (23,)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    ("lookup", "other_item", "first_spelling", "second_spelling"),
    [
        (
            CallbackLookup.ALIAS_TEMPLATE_QUALIFIER,
            True,
            "Pick<OldOwner>",
            "Pick<NewOwner>",
        ),
        (
            CallbackLookup.FORWARD_SPECIALIZATION_QUALIFIER,
            False,
            "Selected = Left;",
            "Selected = Box<false>;",
        ),
        (
            CallbackLookup.INHERITED_SPECIALIZATION_MEMBER,
            True,
            "Box<false> : Base",
            "Box<false> : ::published::detail::Right",
        ),
        (
            CallbackLookup.IMPORTED_SPECIALIZATION_MEMBER,
            True,
            "using typename T::Item;",
            "using Right::Item;",
        ),
        (
            CallbackLookup.IMPORT_FROM_TEMPLATE_BASE,
            True,
            "using typename Base<T>::Item;",
            "using Base<::published::first::Item>::Item;",
        ),
        (
            CallbackLookup.INHERIT_FROM_ALIASED_TEMPLATE_BASE,
            True,
            "template<bool> struct Box : ChosenBase",
            "using Relay = ChosenBase;\ntemplate<bool> struct Box : Relay",
        ),
        pytest.param(
            CallbackLookup.INHERIT_FROM_ALIASED_TEMPLATE_BASE,
            True,
            "using ChosenBase = Base<::published::first::Item>;",
            "template<> struct Base<::published::first::Item>;\n"
            "using ChosenBase = Base<::published::first::Item>;\n"
            "template<> struct Base<::published::first::Item> {\n"
            "  using Item = ::published::first::Item;\n"
            "};",
            id="forward-declared-template-base",
        ),
    ],
)
def test_qualified_class_spellings_can_share_the_callback_type(
    tmp_path: Path,
    backend: str,
    lookup: CallbackLookup,
    other_item: bool,
    first_spelling: str,
    second_spelling: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")

    def build_release(path: Path):
        return build(
            path,
            "clang++",
            "c++20",
            backend,
            Release(False, other_item, Spelling.DIRECT),
            "&",
            variation=Variation.NAMESPACED_CALLBACK,
            lookup=lookup,
        )

    first, second = tmp_path / "first", tmp_path / "second"
    before = build_release(first)
    declarations = CallbackLookup.declarations

    def other_qualifier(self: CallbackLookup, namespace: str) -> tuple[str, str | None]:
        source, argument = declarations(self, namespace)
        assert first_spelling in source
        return source.replace(first_spelling, second_spelling), argument

    with monkeypatch.context() as fixture:
        fixture.setattr(CallbackLookup, "declarations", other_qualifier)
        after = build_release(second)
    for old, new, left, right in (
        (before, after, first, second),
        (after, before, second, first),
    ):
        result = CHECKER.judge(old, new)
        assert result.verdict != REFUSED
        assert all(finding.symbol != EXPORT for finding in result.findings)
        assert observe_client(left, right) == (23,)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("variation", "indirection", "lookup"), REPLAYS)
def test_pointer_valued_member_fields_live_and_saved(
    tmp_path: Path,
    backend: str,
    indirection: str,
    variation: Variation,
    lookup: CallbackLookup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    before = Release(False, False, Spelling.DIRECT)
    after = Release(
        variation is not Variation.OWNER,
        variation is not Variation.DEPTH,
        Spelling.DIRECT,
    )
    old, new = tmp_path / "old", tmp_path / "new"
    for root, release in ((old, before), (new, after)):
        snapshot = build(
            root,
            "clang++",
            "c++20",
            backend,
            release,
            indirection,
            variation=variation,
            lookup=lookup,
        )
        save_snapshot(snapshot, root / "snapshot.json")
    for left, right, a, b in ((old, new, before, after), (new, old, after, before)):
        widens = a == before and indirection != "&"
        if variation is Variation.QUALIFICATION:
            verdict, exit_code = (
                ("COMPATIBLE_WITH_RISK", 0) if widens else ("API_BREAK", 2)
            )
        else:
            verdict, exit_code = "BREAKING", 4
        live = [
            left / "libprobe.so",
            right / "libprobe.so",
            "-H",
            f"old={left / 'api.hpp'}",
            "-H",
            f"new={right / 'api.hpp'}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            "compile.std=c++20",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]
        saved = [left / "snapshot.json", right / "snapshot.json"]
        for route, inputs in (("live", live), ("saved", saved)):
            output = left / f"{route}.json"
            proc = subprocess.run(
                abicheck_command("compare", *inputs, "-o", f"json={output}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert proc.returncode == exit_code, proc.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert report["verdict"] == verdict
            (change,) = [
                change
                for change in report["changes"]
                if lookup not in CLASS_CALLBACK_LOOKUPS or change["symbol"] == EXPORT
            ]
            if variation is not Variation.QUALIFICATION:
                assert change["kind"] == "func_params_changed"
            elif widens:
                assert change["kind"] == "param_pointee_qualifier_added"
            else:
                assert change["kind"] == "param_pointee_qualifier_changed"
            assert (change["symbol"], change["old_value"], change["new_value"]) == (
                EXPORT,
                parameter_type(a, indirection, variation=variation),
                parameter_type(b, indirection, variation=variation),
            )


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_namespaced_callback_respects_lexical_bindings(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    header = tmp_path / "api.hpp"
    header.write_text(
        """\
namespace types { struct Item { int marker; }; }
namespace api { struct D {}; }
namespace published {
namespace imported { namespace types { struct Item { int marker; }; } }
using namespace imported;
extern "C" int unrooted(int (*::api::D::*)(types::Item) noexcept);
extern "C" int rooted(int (*::api::D::*)(::types::Item) noexcept);
}
namespace later {
extern "C" int earlier(int (*::api::D::*)(types::Item) noexcept);
using namespace published::imported;
namespace types { struct Item { int marker; }; }
}
namespace relay { using namespace ::types; }
namespace transitive {
using namespace relay;
extern "C" int via_relay(int (*::api::D::*)(Item) noexcept);
}
namespace cycle_a {}
namespace cycle_b { using namespace cycle_a; using namespace ::types; }
namespace cycle_a { using namespace cycle_b; using namespace ::types; }
namespace cyclic {
using namespace cycle_a;
using namespace cycle_b;
extern "C" int via_cycle(int (*::api::D::*)(Item) noexcept);
}
namespace late_relay {}
namespace before_import {
using namespace late_relay;
using namespace ::types;
extern "C" int before_nomination(int (*::api::D::*)(Item) noexcept);
}
namespace late_relay { using namespace published::imported::types; }
namespace qualified {
namespace relay { using namespace ::qualified; using namespace ::types; }
using namespace ::types;
using namespace relay;
}
extern "C" int qualified_shared(int (*::api::D::*)(::qualified::Item) noexcept);
namespace qualified { using namespace published::imported::types; }
namespace distant { namespace selected { struct Other {}; } }
namespace competing {
namespace near { namespace selected { struct Item {}; } }
using namespace distant;
using namespace near;
extern "C" int ranked(int (*::api::D::*)(selected::Item) noexcept);
}
namespace implicit { inline namespace nested { struct Other {}; } }
namespace opaque {
using namespace ::types;
using namespace implicit;
extern "C" int from_opaque(int (*::api::D::*)(Item) noexcept);
}
""",
        encoding="utf-8",
    )
    library = tmp_path / "libprobe.so"
    run(
        [
            "clang++",
            "-std=c++20",
            "-pedantic-errors",
            "-shared",
            "-fPIC",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        tmp_path,
        """\
#include "api.hpp"
static_assert(__is_same(decltype(&published::unrooted),
  int (*)(int (*api::D::*)(published::imported::types::Item) noexcept)));
static_assert(__is_same(decltype(&published::rooted),
  int (*)(int (*api::D::*)(types::Item) noexcept)));
static_assert(__is_same(decltype(&later::earlier),
  int (*)(int (*api::D::*)(types::Item) noexcept)));
static_assert(__is_same(decltype(&transitive::via_relay),
  int (*)(int (*api::D::*)(types::Item) noexcept)));
static_assert(__is_same(decltype(&cyclic::via_cycle),
  int (*)(int (*api::D::*)(types::Item) noexcept)));
static_assert(__is_same(decltype(&before_import::before_nomination),
  int (*)(int (*api::D::*)(types::Item) noexcept)));
static_assert(__is_same(decltype(&qualified_shared),
  int (*)(int (*api::D::*)(types::Item) noexcept)));
static_assert(__is_same(decltype(&competing::ranked),
  int (*)(int (*api::D::*)(competing::near::selected::Item) noexcept)));
static_assert(__is_same(decltype(&opaque::from_opaque),
  int (*)(int (*api::D::*)(types::Item) noexcept)));
namespace published {
int unrooted(int (*::api::D::*)(types::Item) noexcept) { return 23; }
int rooted(int (*::api::D::*)(::types::Item) noexcept) { return 23; }
}
namespace later {
int earlier(int (*::api::D::*)(::types::Item) noexcept) { return 23; }
}
namespace transitive {
int via_relay(int (*::api::D::*)(::types::Item) noexcept) { return 23; }
}
namespace cyclic {
int via_cycle(int (*::api::D::*)(::types::Item) noexcept) { return 23; }
}
namespace before_import {
int before_nomination(int (*::api::D::*)(::types::Item) noexcept) { return 23; }
}
extern "C" int qualified_shared(int (*::api::D::*)(::types::Item) noexcept) { return 23; }
namespace competing {
int ranked(int (*::api::D::*)(near::selected::Item) noexcept) { return 23; }
}
namespace opaque {
int from_opaque(int (*::api::D::*)(::types::Item) noexcept) { return 23; }
}
""",
    )
    snapshot = inspect(
        library,
        header,
        backend,
        ["-std=c++20"],
        castxml_compiler="clang++",
        clang_compiler="clang++",
    )
    assert (
        snapshot.function_map["from_opaque"].params[0].resolved_member_pointer_type
        is None
    )
    for name, argument in {
        "unrooted": "published::imported::types::Item",
        "ranked": "competing::near::selected::Item",
    }.items():
        assert snapshot.function_map[name].params[0].resolved_member_pointer_type == (
            f"int (*api::D::*)({argument}) noexcept"
        ), name
    for name in (
        "rooted",
        "earlier",
        "via_relay",
        "via_cycle",
        "before_nomination",
        "qualified_shared",
    ):
        assert snapshot.function_map[name].params[0].resolved_member_pointer_type == (
            "int (*api::D::*)(types::Item) noexcept"
        ), name
