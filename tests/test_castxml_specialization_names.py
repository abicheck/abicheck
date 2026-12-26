"""castxml record names are spelled the way the clang backend spells them.

The oracle is a hand-written table of clang's own spelling for each
declaration (checked against real ``clang -ast-dump=json`` output in
``tests/test_family_f8_catalog_backend_parity.py``): every defaulted argument
spelled, except a trailing default clang compares as text (a bare earlier
parameter, a builtin, a literal); inline namespaces kept. Also the layout
matcher's elided-default fallback, which must never capture another record.
"""

from __future__ import annotations

from types import SimpleNamespace
from xml.etree.ElementTree import Element

import pytest

from abicheck.extract.headers.castxml.specialization_names import (
    _template_tables,
    clang_record_spelling,
    complete_specialization_leaf,
    inline_namespace_segments,
)
from abicheck.extract.headers.clang.record_layout_dump import (
    default_elided_names,
    proven_default_elisions,
)

_DEFAULTS = (
    ("class lib::descriptor", (None, "lib::minkowski<type-param-0>")),
    ("class lib::dist", (None,)),
    ("class lib::minkowski", (None,)),
    ("class lib::knn", ("task::classification",)),
    ("class lib::same", (None, "type-param-0")),
    ("class lib::sized", (None, "8")),
    ("class lib::builtin", (None, "int")),
    ("class lib::opaque", (None, None)),
    ("class lib::outer_dep", (None, "type-param-1-0")),
    ("class lib::unknown", (None, "lib::nowhere<type-param-0>")),
)


def _ctx() -> SimpleNamespace:
    """A castxml context whose join table holds _DEFAULTS and whose own
    records include ``lib::task::classification``."""
    ctx = SimpleNamespace(
        clang_semantics=SimpleNamespace(
            template_defaults=[(k, row, "h.hpp") for k, row in _DEFAULTS]
        ),
        id_map={},
    )
    defaults, names = _template_tables(ctx)
    assert defaults["lib::descriptor"] == _DEFAULTS[0][1]
    ctx._specialization_name_tables = (defaults, names | {"lib::task::classification"})
    return ctx


@pytest.mark.parametrize(
    ("leaf", "expected"),
    [
        # defaulted argument naming a template: spelled, scope-qualified
        ("descriptor<double>", "descriptor<double, lib::minkowski<double>>"),
        ("descriptor<float>", "descriptor<float, lib::minkowski<float>>"),
        # an argument given explicitly is kept as written
        (
            "descriptor<double, lib::dist<double>>",
            "descriptor<double, lib::dist<double>>",
        ),
        # unqualified default resolved innermost scope first
        ("knn<>", "knn<lib::task::classification>"),
        # defaults clang compares as text are collapsed, as clang does
        ("same<int>", "same<int>"),
        ("sized<int>", "sized<int>"),
        ("builtin<long>", "builtin<long>"),
        # unreadable: unspelled default, enclosing-template parameter, unresolved name
        ("opaque<int>", "opaque<int>"),
        ("outer_dep<int>", "outer_dep<int>"),
        ("unknown<int>", "unknown<int>"),
        # not a specialization, or a template the table does not know
        ("Widget", "Widget"),
        ("other<int>", "other<int>"),
    ],
)
def test_completed_leaf_matches_clang_spelling(leaf: str, expected: str) -> None:
    assert complete_specialization_leaf(_ctx(), ["lib"], leaf) == expected


def _record(*member_manglings: str) -> tuple[SimpleNamespace, Element]:
    members = {
        f"m{i}": Element("Method", mangled=m) for i, m in enumerate(member_manglings)
    }
    el = Element("Class", members=" ".join(members))
    return SimpleNamespace(resolve=members.get), el


@pytest.mark.parametrize(
    ("mangled", "segments", "expected"),
    [
        # crypto::v1::Context, castxml drops inline v1
        ("_ZN6crypto2v17ContextaSERKS1_", ["crypto"], ["crypto", "v1"]),
        # two inline levels, and one under a nested namespace
        ("_ZN1a2v12v21X1fEv", ["a"], ["a", "v1", "v2"]),
        ("_ZN1a1b2v11X1fEv", ["a", "b"], ["a", "b", "v1"]),
        # nothing to insert
        ("_ZN6crypto7Context1fEv", ["crypto"], ["crypto"]),
        # enclosing class template: component compared by bare name
        ("_ZN2ns3BoxIiE5Inner1fEv", ["ns", "Box<int>"], ["ns", "Box<int>"]),
        # a mangled scope that disagrees with castxml makes no claim
        ("_ZN5other2v17Context1fEv", ["crypto"], ["crypto"]),
    ],
)
def test_inline_namespaces_from_member_mangling(
    mangled: str, segments: list[str], expected: list[str]
) -> None:
    ctx, el = _record(mangled)
    assert inline_namespace_segments(ctx, el, segments) == expected


#: Clang 18's mangling of libc++'s ``std::vector<int>::assign``. Its template
#: arguments hold an ``enable_if`` expression over a dependent name.
_ASSIGN = (
    "_ZNSt3__16vectorIiNS_9allocatorIiEEE6assignIPiTnNS_9enable_ifIXaasr31__has_"
    "forward_iterator_categoryIT_EE5valuesr16is_constructibleIiNS_15iterator_"
    "traitsIS7_E9referenceEEE5valueEiE4typeELi0EEEvS7_S7_"
)
_VECTOR_OWN = "_ZNSt3__16vectorIiNS_9allocatorIiEEE5clearB8ne180100Ev"


@pytest.mark.parametrize(
    ("members", "name", "segments", "expected"),
    [
        ((_ASSIGN,), "vector<int>", ["std"], ["std"]),
        ((_ASSIGN, _VECTOR_OWN), "vector<int>", ["std"], ["std", "__1"]),
        ((_VECTOR_OWN, _ASSIGN), "vector<int>", ["std"], ["std", "__1"]),
        # a member of another record, one level deeper or beside it
        (("_ZN1a2v11X1Y1fEv",), "X", ["a"], ["a"]),
        (("_ZN1a2v11Y1fEv", "_ZN1a2v11X1fEv"), "X", ["a"], ["a", "v1"]),
        # an ABI tag is not part of the name castxml writes
        (("_ZN1a2v11XB3tag1fEv",), "X", ["a"], ["a", "v1"]),
        (("_ZN1a2v11XB3tagIiE1fEv",), "X<int>", ["a"], ["a", "v1"]),
    ],
)
def test_only_a_member_of_the_record_itself_gives_its_scope(
    members: tuple[str, ...], name: str, segments: list[str], expected: list[str]
) -> None:
    ctx, el = _record(*members)
    el.set("name", name)
    assert inline_namespace_segments(ctx, el, segments) == expected


def test_no_mangled_member_keeps_castxml_scope() -> None:
    ctx, el = _record()
    assert inline_namespace_segments(ctx, el, ["crypto"]) == ["crypto"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "lib::descriptor<double, lib::minkowski<double>>",
            ["lib::descriptor<double>", "lib::descriptor<>"],
        ),
        ("A<int>::B<x, y<z, w>>", ["A<int>::B<x>", "A<int>::B<>"]),
        ("F<void (int, long)>", ["F<>"]),
        ("lib::Widget", []),
        ("struct lib::X<int>", ["lib::X<>"]),
    ],
)
def test_default_elided_names(name: str, expected: list[str]) -> None:
    assert default_elided_names(name) == expected


def test_template_table_keeps_class_defaults_and_drops_conflicts() -> None:
    rows = [
        ("class lib::A", (None, "int"), "a.hpp"),
        ("class lib::A", (None, "long"), "b.hpp"),  # two rows: ambiguous
        ("class lib::B", (None, "lib::A<type-param-0>"), "a.hpp"),
        ("function lib::f(type-param-0 (type-param-0))", (None,), "a.hpp"),
        ("other key", (None,), "a.hpp"),
    ]
    ctx = SimpleNamespace(
        clang_semantics=SimpleNamespace(template_defaults=rows), id_map={}
    )
    defaults, names = _template_tables(ctx)
    assert defaults == {"lib::A": None, "lib::B": (None, "lib::A<type-param-0>")}
    assert names == {"lib::A", "lib::B", "lib::f"}
    assert _template_tables(ctx) is ctx._specialization_name_tables  # cached


def test_full_record_spelling_completes_scopes_and_inserts_inline_namespace() -> None:
    ctx = _ctx()
    member = Element("Method", mangled="_ZN3lib2v17Context1fEv")
    ctx.resolve = {"m0": member}.get
    el = Element("Class", members="m0")
    # castxml: lib::Context, enclosing scopes innermost first
    got = clang_record_spelling(ctx, el, ["lib"], set(), "Context")
    assert got == "lib::v1::Context"
    # an enclosing class-template specialization is completed too
    enum = Element("Enumeration")
    got = clang_record_spelling(ctx, enum, ["descriptor<double>", "lib"], {0}, "Kind")
    assert got == "lib::descriptor<double, lib::minkowski<double>>::Kind"


_BOX_DEFAULTS = {
    "class lib::Box": (None, "long"),
    "class lib::descriptor": (None, "lib::minkowski<type-param-0>"),
    "class lib::opaque": (None, None),
}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # dropped argument equals the declared default: the elision is proven
        ("lib::Box<double, long>", ["lib::Box<double>"]),
        ("lib::descriptor<float, lib::minkowski<float>>", ["lib::descriptor<float>"]),
        # another specialization's elision: Box<double> is Box<double, long>
        ("lib::Box<double, int>", []),
        ("lib::descriptor<float, lib::minkowski<double>>", []),
        # unknown default, or a template without a table row
        ("lib::opaque<int, int>", []),
        ("lib::Other<int, long>", []),
        ("lib::Widget", []),
    ],
)
def test_layout_fallback_accepts_only_proven_default_elisions(
    name: str, expected: list[str]
) -> None:
    assert proven_default_elisions(name, _BOX_DEFAULTS) == expected


def test_global_scope_specialization_is_completed_too() -> None:
    from abicheck.extract.headers.castxml.type_resolution import record_spelling

    ctx = _ctx()
    ctx._specialization_name_tables = (
        {"descriptor": (None, "minkowski<type-param-0>")},
        {"descriptor", "minkowski"},
    )
    el = Element("Class", name="descriptor<double>")  # no context: global scope
    assert record_spelling(ctx, el, "descriptor<double>") == (
        "descriptor<double, minkowski<double>>"
    )


def test_default_spelled_relative_to_the_template_scope() -> None:
    # clang writes the default as written inside ``namespace mylib``
    table = {"class mylib::descriptor": (None, "minkowski_distance<type-param-0>")}
    name = "mylib::descriptor<double, mylib::minkowski_distance<double>>"
    assert proven_default_elisions(name, table) == ["mylib::descriptor<double>"]
    other = "mylib::descriptor<double, other::minkowski_distance<double>>"
    assert proven_default_elisions(other, table) == []


@pytest.mark.parametrize(
    ("name", "proven"),
    [
        # a substituted argument is never scope-prefixed: a::Tag and
        # lib::a::Tag may be different types
        ("lib::Box<a::Tag, lib::a::Tag>", []),
        ("lib::Box<a::Tag, a::Tag>", ["lib::Box<a::Tag>"]),
        ("lib::Box<lib::a::Tag, lib::a::Tag>", ["lib::Box<lib::a::Tag>"]),
    ],
)
def test_substituted_default_is_compared_verbatim(name: str, proven: list[str]) -> None:
    from abicheck.extract.headers.clang.record_layout_dump import (
        proven_default_elisions,
    )

    defaults = {"class lib::Box": [None, "type-param-0"]}
    assert proven_default_elisions(name, defaults) == proven
