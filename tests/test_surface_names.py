"""ADR-096: scope-aware name keys. The oracle is the C++ grammar of a
qualified name, written out by hand for each spelling."""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st

from abicheck.compare.surface_names import key_matches, name_key, strip_return_type


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Widget", ("Widget",)),
        ("a::b::Widget", ("a", "b", "Widget")),
        ("ns::f(int, char)", ("ns", "f")),
        ("ns::d<a::b, c<d::e> >::size", ("ns", "d<a::b,c<d::e>>", "size")),
        ("ns::d<a::b,c<d::e>>::size", ("ns", "d<a::b,c<d::e>>", "size")),
        ("ns::d< unsigned  int >", ("ns", "d<unsigned int>")),
        ("ns::operator<<(std::ostream&, X)", ("ns", "operator<<")),
        ("ns::T::operator<", ("ns", "T", "operator<")),
        ("ns::T::operator()(int)", ("ns", "T", "operator()")),
        ("ns::(anonymous namespace)::S", ("ns", "(anonymous namespace)", "S")),
        ("operators::Foo", ("operators", "Foo")),
        ("ns::C::operator void (*)(int)()", ("ns", "C", "operator void(*)(int)")),
        ("ns::C::operator void (*)(char)()", ("ns", "C", "operator void(*)(char)")),
        ("ns::C::operator==(X const&) const", ("ns", "C", "operator==")),
        ("A::operator new[](unsigned long)", ("A", "operator new[]")),
        ("operator_x::y", ("operator_x", "y")),
        ("", ()),
    ],
)
def test_name_key_splits_top_level_scopes(name: str, key: tuple[str, ...]) -> None:
    assert name_key(name) == key


def _matches(entity: str, *findings: str) -> bool:
    return key_matches(name_key(entity), frozenset(name_key(f) for f in findings))


@pytest.mark.parametrize("finding", ["Widget", "b::Widget", "a::b::Widget"])
def test_any_scope_suffix_matches(finding: str) -> None:
    assert _matches("a::b::Widget", finding)


@pytest.mark.parametrize(
    "finding", ["c::Widget", "a::Widget", "x::a::b::Widget", "b", "Widget::b"]
)
def test_a_different_or_longer_scope_never_matches(finding: str) -> None:
    assert not _matches("a::b::Widget", finding)


_IDENT = st.from_regex(r"[A-Za-z_][A-Za-z0-9_]{0,6}", fullmatch=True)
_TEMPLATE = st.builds(
    lambda head, args: f"{head}<{','.join(args)}>",
    _IDENT,
    st.lists(_IDENT, min_size=1, max_size=3),
)
_COMPONENT = st.one_of(_IDENT, _TEMPLATE)
_SCOPES = st.lists(_COMPONENT, min_size=1, max_size=5)


class TestNameKeyMatchingContract:
    """Invariants of ``name_key``/``key_matches``, against a generated
    component list as the oracle (independent of the parser)."""

    @given(_SCOPES)
    def test_key_is_the_component_list(self, parts: list[str]) -> None:
        assert name_key("::".join(parts)) == tuple(parts)

    @given(_SCOPES, st.data())
    def test_every_scope_suffix_matches(
        self, parts: list[str], data: st.DataObject
    ) -> None:
        cut = data.draw(st.integers(0, len(parts) - 1))
        assert _matches("::".join(parts), "::".join(parts[cut:]))

    @given(_SCOPES, _IDENT)
    def test_a_sibling_scope_never_matches(self, parts: list[str], other: str) -> None:
        if len(parts) < 2 or other == parts[-2]:
            return
        sibling = [*parts[:-2], other, parts[-1]]
        assert not _matches("::".join(parts), "::".join(sibling))

    @given(_SCOPES, _IDENT)
    def test_a_longer_name_never_matches(self, parts: list[str], extra: str) -> None:
        assert not _matches("::".join(parts), "::".join([extra, *parts]))


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("void ns::C::f<int>(int)", "ns::C::f<int>(int)"),
        (
            "std::basic_string<char, std::char_traits<char> > ns::g<int>(int)",
            "ns::g<int>(int)",
        ),
        ("ns::C::operator new(unsigned long)", "ns::C::operator new(unsigned long)"),
        ("ns::C::operator int<int>()", "ns::C::operator int<int>()"),
        ("(anonymous namespace)::S::f()", "(anonymous namespace)::S::f()"),
        ("ns::f(int)", "ns::f(int)"),
    ],
)
def test_strip_return_type(text: str, name: str) -> None:
    assert strip_return_type(text) == name


_RETURN = st.one_of(
    _IDENT,
    st.builds(lambda c: f"{c} const*", _IDENT),
    st.builds(lambda a, b: f"{a}::{b}", _IDENT, _IDENT),
    st.builds(lambda h, a: f"{h}<{a}, {a}>", _IDENT, _IDENT),
)
_PARAMS = st.lists(_IDENT, max_size=3).map(lambda ps: f"({', '.join(ps)})")


class TestStripReturnTypeContract:
    """Invariants of ``strip_return_type`` against a generated declared name
    (scopes, template arguments, parameters) as the oracle. Operator
    spellings are covered by the fixed examples above, not generated."""

    @given(_SCOPES, _PARAMS)
    def test_a_name_without_a_return_type_is_unchanged(
        self, parts: list[str], params: str
    ) -> None:
        name = "::".join(parts) + params
        assert strip_return_type(name) == name

    @given(_RETURN, _SCOPES, _PARAMS)
    def test_a_return_type_prefix_is_removed(
        self, ret: str, parts: list[str], params: str
    ) -> None:
        name = "::".join(parts) + params
        assert strip_return_type(f"{ret} {name}") == name

    @given(_RETURN, _SCOPES, _PARAMS)
    def test_the_key_keeps_scopes_and_template_arguments(
        self, ret: str, parts: list[str], params: str
    ) -> None:
        stripped = strip_return_type(f"{ret} {'::'.join(parts)}{params}")
        assert name_key(stripped) == tuple(parts)
