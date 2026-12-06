"""The overload-set key keeps a class-template specialization's arguments
(each specialization is its own scope) and drops only the function's own,
and two tools' spellings of one specialization give one key.

The oracle is a hand-written table of what a C++ reader calls one scope; the
spelling property runs over every ordering and padding of the integer
keywords the demangler and the header backends emit.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.compare.overload_set_key import overload_set_key
from abicheck.model.specialization_spelling import (
    canonical_specialization_spelling,
    split_top_level,
)

# (spelling a, spelling b, same overload set?)
_PAIRS = [
    ("C<int>::f", "C<int>::f(double)", True),
    ("C<int>::f(int)", "C<long>::f(int)", False),
    ("C<long>::f(int)", "C<long int>::f(double)", True),
    ("C<unsigned long>::f()", "C<long unsigned int>::f() const", True),
    ("C<short>::f()", "C<short int>::f()", True),
    ("C<long long>::f()", "C<long long int>::f()", True),
    ("C<long long>::f()", "C<long>::f()", False),
    ("C<char>::f()", "C<signed char>::f()", False),
    ("C<int *>::f()", "C<int*>::f()", True),
    ("ns::Box<ns::A>::get()", "ns::Box<ns::B>::get()", False),
    ("int ns::twice<int>(int, int)", "long ns::twice<long>(long)", True),
    ("ns::X::operator()(int)", "ns::X::operator()(double)", True),
    ("ns::f(int)", "ns::g(int)", False),
]


@pytest.mark.parametrize(("a", "b", "same"), _PAIRS)
def test_one_scope_one_key(a: str, b: str, same: bool) -> None:
    assert (overload_set_key(a) == overload_set_key(b)) is same


_INTEGER_SPELLINGS = {
    "unsigned long": [
        " ".join(p) for p in itertools.permutations(("unsigned", "long", "int"))
    ]
    + ["unsigned long", "long unsigned"],
    "long long": ["long long", "long long int", "long int long", "int long long"],
    "short": ["short", "short int", "int short"],
    "unsigned": ["unsigned", "unsigned int", "int unsigned"],
}


@pytest.mark.parametrize(
    ("canonical", "spelling"),
    [(c, s) for c, spellings in _INTEGER_SPELLINGS.items() for s in spellings],
)
def test_integer_spellings_collapse(canonical: str, spelling: str) -> None:
    for wrap in ("{}", "C<{}>", "C<{} *, {} >", "std::map<{}, X<{}>>"):
        text = wrap.format(spelling, spelling)
        expect = wrap.format(canonical, canonical).replace(" *", "*").replace(" >", ">")
        expect = canonical_specialization_spelling(expect)
        got = canonical_specialization_spelling(text)
        assert got == expect
        assert canonical_specialization_spelling(got) == got  # idempotent


@pytest.mark.parametrize(
    ("qname", "key"),
    [
        # a qualifier-like identifier suffix is part of the name
        ("ns::get_const()", "ns::get_const"),
        ("C::make_const", "C::make_const"),
        ("ns::C<int>::f() const &", "ns::C<int>::f"),
        # a pointer-returning function: its own parameter list is the inner one
        ("void (*ns::f<int>(double))()", "ns::f"),
        # an operator name with a space keeps its owner
        ("ns::C<int>::operator int()", "ns::C<int>::operator int"),
        ("int ns::C<int>::operator<<(int)", "ns::C<int>::operator<<"),
        # an identifier that merely starts with "operator" is an ordinary name
        ("ns::operator_factory<int>(int)", "ns::operator_factory"),
        # a template's return type is not part of the key
        ("int ns::f<int>(int)", "ns::f"),
        ("long ns::f<long>(long)", "ns::f"),
    ],
)
def test_key_is_the_function_declarator(qname: str, key: str) -> None:
    assert overload_set_key(qname) == key


@pytest.mark.parametrize(
    ("name", "canonical", "pieces"),
    [
        # a literal's whitespace and integer words are its content, not a type
        (
            'C<"a  b long int", long int>',
            'C<"a  b long int",long>',
            ['C<"a  b long int",long>'],
        ),
        # delimiters inside a literal neither nest nor separate
        ('ns::C<"x::y>">::f', 'ns::C<"x::y>">::f', ["ns", 'C<"x::y>">', "f"]),
        ("ns::C<'<'>::f", "ns::C<'<'>::f", ["ns", "C<'<'>", "f"]),
        (r'C<"q\"::">::g', r'C<"q\"::">::g', [r'C<"q\"::">', "g"]),
        # a nested type's separator is still seen
        ("lib::Box<lib::W>::h", "lib::Box<lib::W>::h", ["lib", "Box<lib::W>", "h"]),
    ],
)
def test_quoted_literals_are_opaque(
    name: str, canonical: str, pieces: list[str]
) -> None:
    got = canonical_specialization_spelling(name)
    assert got == canonical
    assert canonical_specialization_spelling(got) == got
    assert split_top_level(got, "::") == pieces


@pytest.mark.parametrize(
    ("qname", "key"),
    [
        # a pointer/reference return is separated before canonicalizing
        ("int* ns::f<int>(int*)", "ns::f"),
        ("long* ns::f<long>(long*)", "ns::f"),
        ("int const& ns::f<int>(int)", "ns::f"),
        ("int ns::f<int>(int)", "ns::f"),
        # an operator template's own arguments are dropped
        ("int C::operator()<int>(int)", "C::operator()"),
        ("long C::operator()<long>(long)", "C::operator()"),
        ("bool C::operator<<int>(int)", "C::operator<"),
        ("bool C::operator<<<int>(int)", "C::operator<<"),
        ("bool C::operator<=><int>(int)", "C::operator<=>"),
        # operator tokens ending in '>' and conversion targets stay
        ("C<int>::operator->()", "C<int>::operator->"),
        ("auto x<int>::operator<=>(x const&)", "x<int>::operator<=>"),
        ("C<long int>::operator Box<int>() const", "C<long>::operator Box<int>"),
    ],
)
def test_declarator_and_operator_arguments(qname: str, key: str) -> None:
    assert overload_set_key(qname) == key
