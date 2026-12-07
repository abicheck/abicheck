# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""MSVC template-instantiation reading matches the Itanium reading.

Oracle: each row pairs an MSVC decoration with the C++ entity it names,
written by hand from the Microsoft decoration rules, and the policy
admission of the MSVC form equals the admission of the Itanium form of the
same entity.
"""

from __future__ import annotations

import pytest

from abicheck.model.msvc_template_name import msvc_template_entity
from abicheck.policy.public_template_instantiations import (
    public_template_instantiation,
)

ROWS = [
    ("??$sum@H@mylib@@YAHHH@Z", ("mylib", "sum"), (("int",),)),
    ("??$f@_N@n@@YAXXZ", ("n", "f"), (("bool",),)),
    ("??$f@HN@n@@YAXXZ", ("n", "f"), (("int", "double"),)),
    (
        "?get@?$Box@VWidget@api@@@api@@QEAAHXZ",
        ("api", "Box", "get"),
        (("api::Widget",),),
    ),
    ("??0?$Box@H@api@@QEAA@XZ", ("api", "Box", "{ctor}"), (("int",),)),
    ("??1?$Box@UPod@@@api@@QEAA@XZ", ("api", "Box", "{dtor}"), (("Pod",),)),
]
UNMODELLED = [
    "?f@outer@@YAHH@Z",  # not a template
    "??$sum@PEAH@mylib@@YAXZ",  # pointer argument
    "??$f@$0A@@n@@YAXXZ",  # non-type argument
    "??$f@V1@@n@@YAXXZ",  # back-reference
    "_ZN5mylib3sumIiEET_S1_S1_",  # Itanium
    "?",
    "??$@H@n@@YAXXZ",
]


@pytest.mark.parametrize(("sym", "comps", "args"), ROWS)
def test_reads_modelled_forms(sym, comps, args):
    e = msvc_template_entity(sym)
    assert e is not None and e.components == comps and e.arguments == args


@pytest.mark.parametrize("sym", UNMODELLED)
def test_unmodelled_forms_are_none(sym):
    assert msvc_template_entity(sym) is None


PAIRS = [
    # (msvc, itanium, templates, public types)
    ("??$sum@H@mylib@@YAHHH@Z", "_ZN5mylib3sumIiEET_S1_S1_", {("mylib", "sum")}, set()),
    ("??$sum@H@mylib@@YAHHH@Z", "_ZN5mylib3sumIiEET_S1_S1_", set(), set()),
    (
        "?get@?$Box@VW@api@@@api@@QEAAHXZ",
        "_ZN3api3BoxINS_1WEE3getEv",
        {("api", "Box")},
        {"api::W"},
    ),
    (
        "?get@?$Box@VW@api@@@api@@QEAAHXZ",
        "_ZN3api3BoxINS_1WEE3getEv",
        {("api", "Box")},
        set(),
    ),
    ("??0?$Box@H@api@@QEAA@XZ", "_ZN3api3BoxIiEC2Ev", {("api", "Box")}, set()),
    ("??$f@H@detail@@YAXXZ", "_ZN6detail1fIiEEvv", {("detail", "f")}, set()),
]


@pytest.mark.parametrize(("msvc", "itanium", "tmpl", "pub"), PAIRS)
def test_msvc_admission_equals_itanium(msvc, itanium, tmpl, pub):
    t, p = frozenset(tmpl), frozenset(pub)
    assert public_template_instantiation(msvc, t, p) == public_template_instantiation(
        itanium, t, p
    )
    assert public_template_instantiation(
        "_" + itanium, t, p
    ) == public_template_instantiation(itanium, t, p)
