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
from abicheck.model.specialization_spelling import canonical_specialization_spelling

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
