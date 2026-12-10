"""ADR-096: scope-aware name keys. The oracle is the C++ grammar of a
qualified name, written out by hand for each spelling."""

from __future__ import annotations

import pytest

from abicheck.compare.surface_names import key_matches, name_key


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
