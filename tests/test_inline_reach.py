"""Unit tests for the inline-reach fact (ADR-049's 2026-12-12 amendment):
the clang collector, the model merge, the policy admission and scope note,
and the snapshot round-trip.

The collector is exercised over an exhaustive small domain -- every
reference form the AST can carry, times every kind of body that holds it --
against an oracle stated from the rule itself: an entity is reached exactly
when the referring body is written in a public header for a declaration
outside every internal namespace, or is reached from such a body.
"""

from __future__ import annotations

import gc
import itertools
from typing import Any
from weakref import ref

import pytest

from abicheck.extract.headers.clang.inline_reach import collect_inline_reach
from abicheck.model.inline_reach import (
    NOT_COLLECTED_IN_ONE_UNIT,
    InlineReach,
    family_name,
    merge_inline_reach,
)

PUBLIC = "/inc/lib.hpp"
PRIVATE = "/src/private.hpp"
SYSTEM = "/usr/include/sys.h"


def _is_public(file: str) -> bool:
    return file == PUBLIC


def _is_system(file: str) -> bool:
    return file.startswith("/usr/")


def _body(*refs: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "CompoundStmt",
        "inner": [{"kind": "CallExpr", "inner": list(refs)}],
    }


def _ns(name: str, *inner: dict[str, Any], file: str | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {"kind": "NamespaceDecl", "name": name, "inner": list(inner)}
    if file:
        node["loc"] = {"file": file, "offset": 0}
    return node


def _fn(
    ident: str, name: str, *body: dict[str, Any], file: str | None = None
) -> dict[str, Any]:
    node: dict[str, Any] = {"kind": "FunctionDecl", "id": ident, "name": name}
    if body:
        node["inner"] = list(body)
    if file:
        node["loc"] = {"file": file, "offset": 0}
    return node


def test_collection_releases_indexed_ast_bodies_without_cyclic_gc() -> None:
    class Body(dict[str, Any]):
        pass

    body = Body(_body({"kind": "DeclRefExpr", "referencedDecl": {"id": "callee"}}))
    retained = ref(body)
    ast = _ns("lib", _fn("callee", "call"), _fn("root", "root", body), file=PUBLIC)
    enabled = gc.isenabled()
    gc.disable()
    try:
        result = collect_inline_reach(ast, _is_public, _is_system)
        assert result.reached == {"lib::call": "lib::root"}
        del ast, body
        assert retained() is None
    finally:
        if enabled:
            gc.enable()


#: The declarations every case references: lib::detail::impl (a concrete
#: function), lib::detail::apply (a function template),
#: lib::detail::ops::run (a member of a class template), and
#: lib::detail::helper (a class whose construction reaches its ctor/dtor).
def _targets(file: str) -> dict[str, Any]:
    return _ns(
        "lib",
        _ns(
            "detail",
            _fn("0xI", "impl"),
            {
                "kind": "FunctionTemplateDecl",
                "id": "0xA",
                "name": "apply",
                "inner": [_fn("0xAp", "apply")],
            },
            {
                "kind": "ClassTemplateDecl",
                "id": "0xO",
                "name": "ops",
                "inner": [
                    {
                        "kind": "CXXRecordDecl",
                        "id": "0xOr",
                        "name": "ops",
                        "inner": [
                            {"kind": "CXXMethodDecl", "id": "0xR", "name": "run"}
                        ],
                    }
                ],
            },
            {
                "kind": "CXXRecordDecl",
                "id": "0xH",
                "name": "helper",
                "inner": [
                    {"kind": "CXXConstructorDecl", "id": "0xHc", "name": "helper"},
                    {"kind": "CXXDestructorDecl", "id": "0xHd", "name": "~helper"},
                ],
            },
        ),
        file=file,
    )


_SPELLED = "detail::ops<T>::run"

#: reference form -> (AST node, the family name it reaches)
_FORMS: dict[str, tuple[dict[str, Any], str]] = {
    "decl_ref": (
        {
            "kind": "DeclRefExpr",
            "referencedDecl": {"id": "0xI", "kind": "FunctionDecl"},
        },
        "lib::detail::impl",
    ),
    "unresolved_lookup": (
        {"kind": "UnresolvedLookupExpr", "name": "apply", "lookups": [{"id": "0xA"}]},
        "lib::detail::apply",
    ),
    "member_expr": (
        {"kind": "MemberExpr", "referencedMemberDecl": "0xR"},
        "lib::detail::ops::run",
    ),
    "dependent_spelling": (
        {
            "kind": "DependentScopeDeclRefExpr",
            "range": {
                "begin": {"offset": 0},
                "end": {"offset": len(_SPELLED) - 3, "tokLen": 3},
            },
        },
        "lib::detail::ops::run",
    ),
    "construct": (
        {"kind": "CXXConstructExpr", "type": {"qualType": "lib::detail::helper"}},
        "lib::detail::helper::helper",
    ),
}

#: body kind -> (namespace path of the owner, file, the oracle's answer)
_BODIES: dict[str, tuple[tuple[str, ...], str, bool]] = {
    "public_api": (("lib",), PUBLIC, True),
    "public_internal": (("lib", "detail"), PUBLIC, False),
    "private_api": (("lib",), PRIVATE, False),
}


def _tree(form: str, body_kind: str) -> dict[str, Any]:
    path, file, _ = _BODIES[body_kind]
    ref, _ = _FORMS[form]
    user = _fn("0xU", "user", _body(ref))
    for name in reversed(path):
        user = _ns(name, user)
    user["loc"] = {"file": file, "offset": 0}
    return {"kind": "TranslationUnitDecl", "inner": [_targets(PUBLIC), user]}


def _reader(path: str) -> bytes:
    return _SPELLED.encode() if path in (PUBLIC, PRIVATE) else b""


@pytest.mark.parametrize(
    ("form", "body_kind"), list(itertools.product(sorted(_FORMS), sorted(_BODIES)))
)
def test_collector_reaches_exactly_what_public_api_bodies_reference(
    form: str, body_kind: str
) -> None:
    reach = collect_inline_reach(
        _tree(form, body_kind), _is_public, _is_system, read_source=_reader
    )
    expected = _BODIES[body_kind][2]
    target = _FORMS[form][1]
    assert (target in reach.reached) is expected
    assert reach.complete
    if expected:
        assert reach.reached[target] == "lib::user"


def test_reach_is_followed_through_internal_inline_bodies() -> None:
    bridge = _fn(
        "0xB",
        "bridge",
        _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}}),
    )
    unreached = _fn(
        "0xX",
        "orphan",
        _body({"kind": "MemberExpr", "referencedMemberDecl": "0xR"}),
    )
    api = _fn(
        "0xU", "api", _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xB"}})
    )
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _targets(PUBLIC),
            _ns("lib", _ns("detail", bridge, unreached), api, file=PUBLIC),
        ],
    }
    reach = collect_inline_reach(tree, _is_public, _is_system)
    assert reach.reached == {
        "lib::detail::bridge": "lib::api",
        "lib::detail::impl": "lib::api",
    }


def test_unresolvable_spelling_is_recorded_not_dropped() -> None:
    node = dict(_FORMS["dependent_spelling"][0])
    tree = _tree("decl_ref", "public_api")
    tree["inner"][1]["inner"][0]["inner"][0]["inner"][0]["inner"].append(node)
    reach = collect_inline_reach(
        tree, _is_public, _is_system, read_source=lambda _: b"other::thing<T>::go"
    )
    assert reach.unresolved == ("other::thing<T>::go",)
    assert not reach.complete
    assert "lib::detail::impl" in reach.reached


def test_member_of_a_template_parameter_object_is_not_a_reference() -> None:
    text = b"value.size"
    node = {
        "kind": "CXXDependentScopeMemberExpr",
        "member": "size",
        "range": {"begin": {"offset": 0}, "end": {"offset": 6, "tokLen": 4}},
        "inner": [{"kind": "DeclRefExpr", "type": {"qualType": "T"}}],
    }
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [_ns("lib", _fn("0xU", "api", _body(node)), file=PUBLIC)],
    }
    reach = collect_inline_reach(
        tree, _is_public, _is_system, read_source=lambda _: text
    )
    assert reach == InlineReach({}, ())


def test_unreadable_source_is_recorded_as_unresolved() -> None:
    def missing(_: str) -> bytes:
        raise OSError("gone")

    reach = collect_inline_reach(
        _tree("dependent_spelling", "public_api"),
        _is_public,
        _is_system,
        read_source=missing,
    )
    assert reach.reached == {}
    assert reach.unresolved == ("<source unavailable>",)


def test_system_header_targets_are_not_recorded() -> None:
    tree = _tree("decl_ref", "public_api")
    tree["inner"][0] = _ns("lib", _ns("detail", _fn("0xI", "impl")), file=SYSTEM)
    reach = collect_inline_reach(tree, _is_public, _is_system)
    assert reach.reached == {}


def test_out_of_line_definition_takes_its_declaring_scope() -> None:
    out_of_line = _fn(
        "0xD",
        "impl",
        _body({"kind": "MemberExpr", "referencedMemberDecl": "0xR"}),
        file=PUBLIC,
    )
    out_of_line["parentDeclContextId"] = "0xDetail"
    out_of_line["previousDecl"] = "0xI"  # the definition of the declaration
    detail = _ns("detail", _fn("0xI", "impl"))
    detail["id"] = "0xDetail"
    api = _fn(
        "0xU", "api", _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}})
    )
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _targets(PUBLIC),
            _ns("lib", detail, api, file=PUBLIC),
            out_of_line,
        ],
    }
    reach = collect_inline_reach(tree, _is_public, _is_system)
    assert reach.reached == {
        "lib::detail::impl": "lib::api",
        "lib::detail::ops::run": "lib::api",
    }


@pytest.mark.parametrize(
    ("components", "expected"),
    [
        (("lib", "detail", "ops", "apply"), "lib::detail::ops::apply"),
        (("lib", "helper", "{ctor}"), "lib::helper::helper"),
        (("lib", "helper", "{dtor}"), "lib::helper::~helper"),
        (("lib", "detail", "{op:pl}"), "lib::detail::operator+"),
        (("lib", "box", "{op:ix}"), "lib::box::operator[]"),
        (("lib", "{op:nw}"), "lib::operator new"),
        (("lib", "box", "{op:cv}"), None),
        (("{subst}", "f"), None),
        (("{ctor}",), None),
    ],
)
def test_family_name(components: tuple[str, ...], expected: str | None) -> None:
    assert family_name(components) == expected


def test_merge_distinguishes_not_collected_from_partial() -> None:
    a = InlineReach({"x::f": "x::g"}, ())
    b = InlineReach({"x::h": "x::k"}, ("y::z",))
    assert merge_inline_reach([None, None]) is None
    assert merge_inline_reach([]) is None
    merged = merge_inline_reach([a, b])
    assert merged == InlineReach({"x::f": "x::g", "x::h": "x::k"}, ("y::z",))
    exact = merge_inline_reach(
        [InlineReach(symbols={"_Z1fv": "a"}), InlineReach(symbols={"_Z1gv": "b"})]
    )
    assert exact == InlineReach(symbols={"_Z1fv": "a", "_Z1gv": "b"})
    partial = merge_inline_reach([a, None])
    assert partial is not None and not partial.complete
    assert partial.unresolved == (NOT_COLLECTED_IN_ONE_UNIT,)


def test_json_round_trip_and_rejects_malformed() -> None:
    reach = InlineReach({"b::f": "b::g", "a::f": "a::g"}, ("z", "y", "z"))
    assert InlineReach.from_json(reach.to_json()) == InlineReach(
        {"a::f": "a::g", "b::f": "b::g"}, ("y", "z")
    )
    exact = InlineReach({}, (), {"_ZN3lib1fEi": "lib::g"})
    assert InlineReach.from_json(exact.to_json()) == exact
    empty = {"reached": {}, "symbols": {}, "unresolved": []}
    assert InlineReach.from_json(empty) == InlineReach()
    for bad in (
        [],
        {},  # a truncated payload is not a complete, empty collection
        {"reached": {}, "unresolved": []},  # no symbols
        {"reached": {}, "symbols": {}},
        {"symbols": {}, "unresolved": []},
        {**empty, "reached": {"": "x"}},
        {**empty, "unresolved": [1]},
        {**empty, "reached": ["lib::f"]},
        {**empty, "symbols": {"_ZN3lib1fEi": 1}},
        {**empty, "extra": {}},
    ):
        with pytest.raises(TypeError):
            InlineReach.from_json(bad)


def _ctor_with_initializer(init: dict[str, Any]) -> dict[str, Any]:
    ctor = {
        "kind": "CXXConstructorDecl",
        "id": "0xC",
        "name": "Widget",
        "inner": [
            {"kind": "CXXCtorInitializer", "inner": [init]},
            {"kind": "CompoundStmt", "inner": []},
        ],
    }
    widget = {"kind": "CXXRecordDecl", "id": "0xW", "name": "Widget", "inner": [ctor]}
    return {
        "kind": "TranslationUnitDecl",
        "inner": [_targets(PUBLIC), _ns("lib", widget, file=PUBLIC)],
    }


def test_constructor_member_initializers_are_part_of_the_body() -> None:
    init = {"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}}
    reach = collect_inline_reach(_ctor_with_initializer(init), _is_public, _is_system)
    assert reach.reached == {"lib::detail::impl": "lib::Widget::Widget"}


@pytest.mark.parametrize(
    "node",
    [
        # a declaration the language does not odr-use
        {
            "kind": "DeclRefExpr",
            "referencedDecl": {"id": "0xI"},
            "nonOdrUseReason": "unevaluated",
        },
        # the unevaluated operand of sizeof
        {
            "kind": "UnaryExprOrTypeTraitExpr",
            "name": "sizeof",
            "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}}],
        },
        {
            "kind": "CXXNoexceptExpr",
            "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}}],
        },
    ],
    ids=["non_odr_use", "sizeof", "noexcept"],
)
def test_unevaluated_references_create_no_reach(node: dict[str, Any]) -> None:
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _targets(PUBLIC),
            _ns("lib", _fn("0xU", "api", _body(node)), file=PUBLIC),
        ],
    }
    assert collect_inline_reach(tree, _is_public, _is_system).reached == {}


def test_a_public_overload_does_not_pull_in_a_private_overload() -> None:
    """Two overloads share a family name; only the one defined in the public
    header is a root, so the private overload's call stays unreached."""
    public = _fn("0xPub", "api", _body(), file=PUBLIC)
    private = _fn(
        "0xPriv",
        "api",
        _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}}),
        file=PRIVATE,
    )
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [_targets(PUBLIC), _ns("lib", public), _ns("lib", private)],
    }
    assert collect_inline_reach(tree, _is_public, _is_system).reached == {}


def test_redeclarations_share_the_definition_body() -> None:
    """A public inline body calls a declaration whose definition (with its
    own body) is a later redeclaration; the definition's references count."""
    decl = _fn("0xD1", "bridge")
    definition = _fn(
        "0xD2",
        "bridge",
        _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}}),
    )
    definition["previousDecl"] = "0xD1"
    api = _fn(
        "0xU", "api", _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xD1"}})
    )
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _targets(PUBLIC),
            _ns("lib", _ns("detail", decl, definition), api, file=PUBLIC),
        ],
    }
    reach = collect_inline_reach(tree, _is_public, _is_system)
    assert set(reach.reached) == {"lib::detail::bridge", "lib::detail::impl"}


@pytest.mark.parametrize(
    ("receiver_type", "expected"),
    [
        # a known library record: resolved through the object's type
        ("const detail::ops<T> &", ({"lib::detail::ops::run"}, ())),
        # a template parameter: the consumer picks the type
        ("T &", (set(), ())),
        ("<dependent type>", (set(), ())),
        # a qualified record the tree does not declare: kept visible
        ("other::thing<T>", (set(), ("o.template run<int>",))),
    ],
)
def test_member_call_through_an_object_is_judged_by_its_type(
    receiver_type: str, expected: tuple[set[str], tuple[str, ...]]
) -> None:
    text = b"o.template run<int>"
    node = {
        "kind": "CXXDependentScopeMemberExpr",
        "member": "run",
        "range": {
            "begin": {"offset": 0},
            "end": {"offset": len(text) - 1, "tokLen": 1},
        },
        "inner": [{"kind": "DeclRefExpr", "type": {"qualType": receiver_type}}],
    }
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _targets(PUBLIC),
            _ns("lib", _fn("0xU", "api", _body(node)), file=PUBLIC),
        ],
    }
    reach = collect_inline_reach(
        tree, _is_public, _is_system, read_source=lambda _: text
    )
    assert (set(reach.reached), reach.unresolved) == expected


def test_library_headers_under_a_system_prefix_are_not_dependencies() -> None:
    """``-H /usr/include/lib/api.h``: a sibling ``detail.h`` there is the
    library's own header, a real toolchain header is not."""
    from types import SimpleNamespace

    from abicheck.extract.declaration_provenance import build_public_set
    from abicheck.extract.header_ast_fields import _inline_reach

    api = "/usr/include/lib/api.h"
    headers, dirs, have = build_public_set([api], [])
    for target_file, expected in (
        ("/usr/include/lib/detail.h", {"lib::detail::impl": "lib::api"}),
        ("/usr/include/c++/13/bits/x.h", {}),
    ):
        tree = {
            "kind": "TranslationUnitDecl",
            "inner": [
                _ns("lib", _ns("detail", _fn("0xI", "impl")), file=target_file),
                _ns(
                    "lib",
                    _fn(
                        "0xU",
                        "api",
                        _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}}),
                    ),
                    file=api,
                ),
            ],
        }
        parser = SimpleNamespace(
            _root=tree,
            _is_cxx=True,
            _have_public_set=have,
            _pub_header_segs=headers,
            _pub_dir_segs=dirs,
        )
        reach = _inline_reach(parser, "clang")
        assert reach is not None and reach.reached == expected
    assert _inline_reach(parser, "castxml") is None


def test_a_chain_starting_at_an_unindexed_declaration_keeps_its_name() -> None:
    """A redeclaration chain can start at a friend or block-scope declaration
    the index does not hold (libstdc++'s ``make_exception_ptr``); the chain
    still resolves through its indexed members instead of failing."""
    friend = {
        "kind": "FriendDecl",
        "inner": [{"kind": "FunctionDecl", "id": "0xF", "name": "impl"}],
    }
    impl = _fn(
        "0xI2", "impl", _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xI"}})
    )
    impl["previousDecl"] = "0xF"
    record = {"kind": "CXXRecordDecl", "id": "0xR", "name": "R", "inner": [friend]}
    api = _fn(
        "0xU", "api", _body({"kind": "DeclRefExpr", "referencedDecl": {"id": "0xF"}})
    )
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _targets(PUBLIC),
            _ns("lib", record, _ns("detail", impl), api, file=PUBLIC),
        ],
    }
    reach = collect_inline_reach(tree, _is_public, _is_system)
    assert set(reach.reached) == {"lib::detail::impl"}


def test_a_failed_collection_is_an_explicit_partial_fact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    import abicheck.extract.header_ast_fields as fields

    def broken(*_: object, **__: object) -> InlineReach:
        raise KeyError("0xdead")

    monkeypatch.setattr(fields, "collect_inline_reach", broken)
    parser = SimpleNamespace(
        _root={"kind": "TranslationUnitDecl"},
        _is_cxx=True,
        _have_public_set=True,
        _pub_header_segs=[("inc", "api.h")],
        _pub_dir_segs=[],
    )
    reach = fields._inline_reach(parser, "clang")
    assert reach is not None and reach.reached == {}
    assert not reach.complete
    assert reach.unresolved[0].startswith("<inline-reach collection failed")


def test_header_observation_cache_rejects_a_malformed_inline_reach() -> None:
    from abicheck.storage.header_observation_cache import _decode, _encode

    reach = InlineReach({"lib::f": "lib::g"}, ("x",))
    assert _decode(_encode(reach)) == reach
    malformed = _encode(reach)
    malformed["record"][1][0] = {"tuple": ["lib::f"]}
    with pytest.raises(TypeError):
        _decode(malformed)


# -- Declaration identity, lookup and provenance -------------------------------


def _ref(ident: str) -> dict[str, Any]:
    return {"kind": "DeclRefExpr", "referencedDecl": {"id": ident}}


def _mangled(node: dict[str, Any], mangled: str) -> dict[str, Any]:
    return {**node, "mangledName": mangled}


_F_INT, _F_DOUBLE = "_ZN3lib6detail1fEi", "_ZN3lib6detail1fEd"


@pytest.mark.parametrize(
    ("called", "expected"), [("0xFi", _F_INT), ("0xFd", _F_DOUBLE)]
)
def test_a_resolved_overload_is_recorded_by_its_linkage_name(
    called: str, expected: str
) -> None:
    """Only the overload the compiler selected is reached; its uncalled
    sibling of the same name stays out."""
    overloads = _ns(
        "detail",
        _mangled(_fn("0xFi", "f"), _F_INT),
        _mangled(_fn("0xFd", "f"), _F_DOUBLE),
    )
    api = _fn("0xU", "api", _body(_ref(called)))
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [_ns("lib", overloads, api, file=PUBLIC)],
    }
    reach = collect_inline_reach(tree, _is_public, _is_system)
    assert (reach.symbols, reach.reached) == ({expected: "lib::api"}, {})


def _adl_tree(call: dict[str, Any]) -> dict[str, Any]:
    detail = _ns(
        "detail",
        {"kind": "CXXRecordDecl", "id": "0xT", "name": "Tag"},
        {"kind": "CXXRecordDecl", "id": "0xX", "name": "X", "inner": [
            {"kind": "CXXMethodDecl", "id": "0xXp", "name": "operator+"}]},
        _fn("0xD", "dispatch"),
        _fn("0xOp", "operator+"),
    )  # fmt: skip
    return {
        "kind": "TranslationUnitDecl",
        "inner": [
            _ns("lib", detail, _fn("0xG", "dispatch"), _fn("0xU", "api", {
                "kind": "CompoundStmt", "inner": [call]}), file=PUBLIC),
        ],
    }  # fmt: skip


_TAG = {"kind": "CXXTemporaryObjectExpr", "type": {"qualType": "detail::Tag"}}
_DEPENDENT = {"kind": "DeclRefExpr", "type": {"qualType": "T"}}


@pytest.mark.parametrize(
    ("uses_adl", "lookups", "expected"),
    [
        # ordinary lookup found ::lib::dispatch; ADL adds the Tag's namespace
        (True, [{"id": "0xG"}], {"lib::dispatch", "lib::detail::dispatch"}),
        # no candidate recorded: the enclosing scopes are searched too
        (True, [], {"lib::dispatch", "lib::detail::dispatch"}),
        # a qualified call does no ADL
        (False, [{"id": "0xG"}], {"lib::dispatch"}),
    ],
)
def test_argument_dependent_lookup_runs_beside_ordinary_candidates(
    uses_adl: bool, lookups: list[dict[str, str]], expected: set[str]
) -> None:
    callee = {"kind": "UnresolvedLookupExpr", "name": "dispatch",
              "usesADL": uses_adl, "lookups": lookups}  # fmt: skip
    call = {"kind": "CallExpr", "inner": [callee, _TAG, _DEPENDENT]}
    reach = collect_inline_reach(_adl_tree(call), _is_public, _is_system)
    assert set(reach.reached) == expected


@pytest.mark.parametrize(
    ("operands", "expected"),
    [
        # ``v + detail::X{}``: X is the right operand, never the receiver
        ([_DEPENDENT, {**_TAG, "type": {"qualType": "detail::X"}}],
         {"lib::detail::operator+"}),
        # ``detail::X{} + v``: X's member operator is a candidate
        ([{**_TAG, "type": {"qualType": "detail::X"}}, _DEPENDENT],
         {"lib::detail::operator+", "lib::detail::X::operator+"}),
    ],
)  # fmt: skip
def test_a_dependent_operator_takes_members_of_its_left_operand_only(
    operands: list[dict[str, Any]], expected: set[str]
) -> None:
    op = {"kind": "BinaryOperator", "opcode": "+",
          "type": {"qualType": "<dependent type>"}, "inner": operands}  # fmt: skip
    reach = collect_inline_reach(_adl_tree(op), _is_public, _is_system)
    assert set(reach.reached) == expected


def test_a_variable_template_specialization_is_a_reached_declaration() -> None:
    var = {
        "kind": "VarTemplateDecl",
        "id": "0xV",
        "name": "var",
        "inner": [
            {"kind": "VarDecl", "id": "0xVp", "name": "var"},
            {"kind": "VarTemplateSpecializationDecl", "id": "0xVs", "name": "var",
             "mangledName": "_ZN3lib6detail3varIiEE"},
        ],
    }  # fmt: skip
    api = _fn("0xU", "api", _body(_ref("0xVs")))
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [_ns("lib", _ns("detail", var), api, file=PUBLIC)],
    }
    reach = collect_inline_reach(tree, _is_public, _is_system)
    assert reach.symbols == {"_ZN3lib6detail3varIiEE": "lib::api"}


@pytest.mark.parametrize(
    ("called", "expected"),
    [("0xP", {"lib::detail::f"}), ("0xS", set())],
)
def test_the_dependency_check_reads_the_referenced_declarations_own_header(
    called: str, expected: set[str]
) -> None:
    """A dependency header declares one ``f`` first; the library's own
    overload of the same name is still the library's."""
    system = _ns("lib", _ns("detail", _fn("0xS", "f")), file=SYSTEM)
    project = _ns("lib", _ns("detail", _fn("0xP", "f")), file=PRIVATE)
    api = _ns("lib", _fn("0xU", "api", _body(_ref(called))), file=PUBLIC)
    tree = {"kind": "TranslationUnitDecl", "inner": [system, project, api]}
    assert set(collect_inline_reach(tree, _is_public, _is_system).reached) == expected


@pytest.mark.parametrize(
    ("api", "target_file", "recorded"),
    [
        # flat in a bare system directory: its siblings are not the library's
        ("/usr/include/api.h", "/usr/include/other/detail.h", False),
        ("/usr/include/api.h", "/usr/include/detail.h", False),
        # under the library's own subdirectory there: they are
        ("/usr/include/mylib/api.h", "/usr/include/mylib/detail.h", True),
    ],
)
def test_a_bare_system_directory_is_not_the_librarys_tree(
    api: str, target_file: str, recorded: bool
) -> None:
    from types import SimpleNamespace

    from abicheck.extract.declaration_provenance import build_public_set
    from abicheck.extract.header_ast_fields import _inline_reach

    headers, dirs, have = build_public_set([api], [])
    tree = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _ns("lib", _ns("detail", _fn("0xI", "impl")), file=target_file),
            _ns("lib", _fn("0xU", "api", _body(_ref("0xI"))), file=api),
        ],
    }
    parser = SimpleNamespace(_root=tree, _is_cxx=True, _have_public_set=have,
                             _pub_header_segs=headers, _pub_dir_segs=dirs)  # fmt: skip
    reach = _inline_reach(parser, "clang")
    assert reach is not None
    assert ("lib::detail::impl" in reach.reached) is recorded


@pytest.mark.parametrize(
    ("symbol", "components"),
    [
        ("_ZN6detail1XplB2v2Ei", ("detail", "X", "{op:pl}")),
        ("_ZN6detail1XplB2v2B3abcEi", ("detail", "X", "{op:pl}")),
        ("_ZN6detail1XplEi", ("detail", "X", "{op:pl}")),
        ("_ZN6detail1XplBxEi", None),  # a malformed tag is still rejected
        ("_ZN6detail1XplB9v2Ei", None),  # a tag longer than the name
    ],
)
def test_an_abi_tag_after_an_operator_name_is_parsed(
    symbol: str, components: tuple[str, ...] | None
) -> None:
    from abicheck.model.export_entity_name import entity_name_components

    parsed = entity_name_components(symbol)
    assert (parsed.components if parsed else None) == components


# -- Policy: admission and the coverage note ----------------------------------

_OPS_APPLY = "_ZN3lib6detail3opsIiE5applyEii"  # lib::detail::ops<int>::apply(int, int)
_OPS_APPLY_D = "_ZN3lib6detail3opsIdE5applyEdi"  # the double instantiation
_HELPER_CTOR = "_ZN3lib6detail6helperC1Ei"  # lib::detail::helper::helper(int)
_UNREACHED = "_ZN3lib6detail5otherIiE3getEv"  # lib::detail::other<int>::get()
_PLAIN = "lib_init"


def _snapshot(reach: InlineReach | None, *exports: str) -> Any:
    from abicheck.elf_metadata import ElfMetadata, ElfSymbol
    from abicheck.model import AbiSnapshot

    return AbiSnapshot(
        library="lib",
        version="1",
        elf=ElfMetadata(
            soname="",
            needed=[],
            symbols=[ElfSymbol(name=n, is_default=True) for n in exports],
            imports=[],
        ),
        cxx_inline_reach=reach,
    )


_REACH = InlineReach(
    {
        "lib::detail::ops::apply": "lib::box::run",
        "lib::detail::helper::helper": "lib::f",
    }
)


def test_every_exported_instantiation_of_a_reached_family_is_admitted() -> None:
    from abicheck.policy.inline_reach_exports import inline_reached_exports

    exports = (_OPS_APPLY, _OPS_APPLY_D, _HELPER_CTOR, _UNREACHED, _PLAIN)
    assert inline_reached_exports(_snapshot(_REACH, *exports)) == {
        _OPS_APPLY: "lib::box::run",
        _OPS_APPLY_D: "lib::box::run",
        _HELPER_CTOR: "lib::f",
    }
    # Not collected or empty: nothing is admitted.
    assert inline_reached_exports(_snapshot(None, *exports)) == {}
    assert inline_reached_exports(_snapshot(InlineReach(), *exports)) == {}


@pytest.mark.parametrize(
    "recorded",
    [
        _F_INT,
        # Clang spells a Mach-O linkage name with the platform's extra
        # leading underscore, which the export names have dropped.
        "_" + _F_INT,
    ],
)
def test_a_recorded_linkage_name_admits_only_that_export(recorded: str) -> None:
    from abicheck.policy.inline_reach_exports import inline_reached_exports

    reach = InlineReach(symbols={recorded: "lib::api"})
    exports = (_F_INT, _F_DOUBLE, _PLAIN)
    assert inline_reached_exports(_snapshot(reach, *exports)) == {_F_INT: "lib::api"}


def test_a_reached_operator_family_admits_its_abi_tagged_export() -> None:
    from abicheck.policy.inline_reach_exports import inline_reached_exports

    tagged = "_ZN3lib6detail1XplB2v2Ei"  # lib::detail::X::operator+[abi:v2](int)
    reach = InlineReach({"lib::detail::X::operator+": "lib::add"})
    assert inline_reached_exports(_snapshot(reach, tagged)) == {tagged: "lib::add"}


def test_reached_exports_join_the_public_surface_only_with_header_provenance() -> None:
    from abicheck.policy.public_surface_index import PublicSurface
    from abicheck.policy.public_template_instantiations import (
        admit_public_template_instantiations,
    )

    snap = _snapshot(_REACH, _OPS_APPLY, _UNREACHED)
    for resolvable, admitted in ((True, {_OPS_APPLY}), (False, set())):
        surface = PublicSurface(public_symbols={_PLAIN}, resolvable=resolvable)
        got = admit_public_template_instantiations(snap, surface).public_symbols
        assert got == {_PLAIN} | admitted


@pytest.mark.parametrize(
    ("reach", "outside", "note"),
    [
        # castxml: nothing collected, an internal template export is outside.
        (None, _UNREACHED, "inline-reach-not-collected"),
        # clang with an unresolved reference: partial.
        (InlineReach({}, ("x<T>::y",)), _UNREACHED, "inline-reach-partial"),
        # complete clang evidence: the outside export is a proven exclusion.
        (InlineReach({}, ()), _UNREACHED, None),
        # nothing the rule could admit is outside the surface.
        (None, _PLAIN, None),
    ],
)
def test_scope_note_names_missing_evidence_only_where_it_matters(
    reach: InlineReach | None, outside: str, note: str | None
) -> None:
    from abicheck.policy.inline_reach_exports import inline_reach_scope_note
    from abicheck.policy.public_surface_index import PublicSurface
    from abicheck.policy.scope_notes import scope_note_coverage_warnings

    snap = _snapshot(reach, outside)
    surface = PublicSurface(public_symbols=set(), resolvable=True, has_provenance=True)
    assert inline_reach_scope_note(snap, surface) == note
    unprovenanced = PublicSurface(public_symbols=set(), resolvable=True)
    assert inline_reach_scope_note(snap, unprovenanced) is None
    warnings = scope_note_coverage_warnings([note] if note else [])
    assert len(warnings) == (1 if note else 0)
    assert all(note in w for w in warnings)


def test_snapshot_round_trip_keeps_not_collected_apart_from_empty(
    tmp_path: Any,
) -> None:
    from abicheck.serialization import load_snapshot
    from abicheck.storage.snapshot_codec import save_snapshot

    for reach in (None, InlineReach(), _REACH, InlineReach({}, ("a<T>::b",))):
        path = tmp_path / "snap.json"
        save_snapshot(_snapshot(reach, _OPS_APPLY), path)
        assert load_snapshot(path).cxx_inline_reach == reach


@pytest.mark.parametrize(
    ("reach", "reachable"), [(_REACH, True), (InlineReach(), False), (None, False)]
)
def test_an_admitted_export_is_tagged_public_reachable(
    reach: InlineReach | None, reachable: bool
) -> None:
    """A finding on an export a public inline body reaches is public itself,
    so a broad suppression rule cannot hide it without ``allow_public_break``;
    without the fact (or with nothing reached) the tag is not invented."""
    from abicheck.model.change import Change
    from abicheck.model.change_catalog.kinds import ChangeKind
    from abicheck.policy.finding_disposition import PipelineContext
    from abicheck.policy.suppression.rules import Suppression, SuppressionList
    from abicheck.post_processing_reachability import MarkReachability

    old, new = _snapshot(reach, _OPS_APPLY), _snapshot(reach)
    change = Change(
        kind=ChangeKind.FUNC_REMOVED, symbol=_OPS_APPLY, description="removed"
    )
    # A broad namespace rule: the step runs only when a rule needs the evidence.
    rules = SuppressionList(
        suppressions=[Suppression(namespace="lib::detail::**", reason="internal")]
    )
    MarkReachability().run(
        [change], PipelineContext(old=old, new=new, suppression=rules)
    )
    assert change.public_reachable is reachable
    if reachable:
        assert change.reachability_kind == "direct_public_symbol"
        assert change.reachability_proof_path == "lib::box::run (public inline body)"


def test_private_access_survives_storage_and_a_merge_only_narrows_it() -> None:
    """A member is closed only when every unit that declares it says so."""
    closed = InlineReach(private_access={"_Zg": (), "_Zh": ("_Zpeek",)})
    other = InlineReach(private_access={"_Zg": None, "_Zh": ("class ns::F",)})
    assert InlineReach.from_json(closed.to_json()) == closed
    assert InlineReach.from_json(other.to_json()) == other
    merged = merge_inline_reach([closed, other])
    assert merged is not None
    assert merged.private_access == {"_Zg": None, "_Zh": ("_Zpeek", "class ns::F")}
    # A document from before the field closes no member.
    old = InlineReach.from_json({"reached": {}, "symbols": {}, "unresolved": []})
    assert old.private_access == {}
    assert "private_access" not in old.to_json()
    # A unit without the fact leaves the union partial, which closes no member.
    partial = merge_inline_reach([closed, None])
    assert partial is not None
    assert any(text.startswith("<") for text in partial.unresolved)


@pytest.mark.parametrize("bad", [[], {"_Zg": "x"}, {"_Zg": [1]}, "_Zg"])
def test_malformed_private_access_is_rejected(bad: object) -> None:
    document = {**InlineReach().to_json(), "private_access": bad}
    with pytest.raises(TypeError):
        InlineReach.from_json(document)
