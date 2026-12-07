# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Itanium template arguments read without the host's demangler.

Oracle: each row's expected spelling is written by hand from the Itanium
C++ ABI mangling rules (substitution order, ``Tk`` constraints, literals),
not produced by the reader or a demangler. Bug class: admission of a public
template instantiation varied with the host demangler; clang's C++20
``Tk`` constraint encoding is one GNU c++filt 2.42 does not read, so a
Mach-O export stayed unadmitted while its g++ ELF twin was admitted.
"""

from __future__ import annotations

import pytest

from abicheck.model.itanium_template_arguments import (
    itanium_template_argument_lists,
)
from abicheck.policy.public_template_instantiations import (
    public_template_instantiation,
)

ROWS = [
    ("_ZN5mylib3sumIiEET_S1_S1_", [("int",)]),
    ("_ZN5mylib3sumITkNS_7AddableEiEET_S1_S1_", [("int",)]),
    ("_ZN3api3BoxINS_1WEE3getEv", [("api::W",)]),
    ("_ZN3api3MapINS_1KES1_E1fEv", [("api::K", "api::K")]),
    ("_ZN3api3MapINS_1KENS_1VEE1fEv", [("api::K", "api::V")]),
    ("_ZN3BoxIN6detail1HEE1fEv", [("detail::H",)]),
    ("_ZN3BoxI1WEC2Ev", [("W",)]),
    ("_ZNK3api3BoxIiE1fEv", [("int",)]),
    ("_ZN3BoxIPK1WE1fEv", [("W",)]),
    ("_Z1fISt6vectorIiSaIiEEEvv", [("std::vector",)]),
    ("_ZN3api3BoxISsE1fEv", [("std::string",)]),
    ("_ZN1AILb1EE1fEv", [()]),
    ("_ZN1AILin3EE1fEv", [()]),
    ("_ZN3api1AILNS_6HiddenE7EEE1fEv", [("api::Hidden",)]),
    ("_ZN3api3BoxIiEplERKS1_", [("int",)]),
    ("_ZN2ns5OuterIiE5InnerIdE1fEv", [("int",), ("double",)]),
    ("_Z3foov", []),
]
UNMODELLED = [
    "_ZN1AILi3XEE1fEv",  # malformed literal
    "_ZN1AIT_E1fEv",  # template-parameter reference
    "_ZN3api3BoxIS2_E1fEv",  # substitution beyond the table
    "?f@@YAXXZ",  # not Itanium
    "_ZN3api3BoxIXadL_Z1fvEEE1gEv",  # expression argument
]


@pytest.mark.parametrize(("sym", "expected"), ROWS)
def test_reads_modelled_forms(sym, expected):
    assert itanium_template_argument_lists(sym) == expected


@pytest.mark.parametrize("sym", UNMODELLED)
def test_unmodelled_forms_are_none(sym):
    assert itanium_template_argument_lists(sym) is None


@pytest.mark.parametrize(
    ("constrained", "plain"),
    [
        ("_ZN5mylib3sumITkNS_7AddableEiEET_S1_S1_", "_ZN5mylib3sumIiEET_S1_S1_"),
        ("__ZN5mylib3sumITkNS_7AddableEiEET_S1_S1_", "_ZN5mylib3sumIiEET_S1_S1_"),
    ],
)
def test_constrained_spelling_is_admitted_like_its_plain_twin(constrained, plain):
    templates = frozenset({("mylib", "sum")})
    got = public_template_instantiation(constrained, templates, frozenset())
    assert got == public_template_instantiation(plain, templates, frozenset())
    assert got == "mylib::sum"
