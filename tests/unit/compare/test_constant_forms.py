# SPDX-License-Identifier: Apache-2.0
"""Which constants are one constant in another form.

What a caller can write with each form is C17 6.4.5, 6.6 and C++17
[expr.const]; the compiled clients are in
``tests/test_class_member_client_oracle_integration.py``.
"""

from __future__ import annotations

import pytest

from abicheck.compare.constant_forms import _joins, join_constant_forms
from abicheck.model import AbiSnapshot, Fact, Variable, Visibility
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.macro_definitions import encode
from abicheck.model.public_macro_values import (
    FORMAT_KEY,
    FORMAT_VERSION,
    HEADER_KEY,
    PRODUCER_KEY,
    is_constant_string_type,
)

#: Two runs of one reader over the same header.
_CONTEXT = {FORMAT_KEY: FORMAT_VERSION, PRODUCER_KEY: "cc", HEADER_KEY: "api.h"}


@pytest.mark.parametrize(
    ("old", "new", "c", "cxx"),
    [
        (("constant", "5"), ("macro", "5"), True, True),
        (("macro", "5"), ("constant", "5"), False, True),
        (("constant", "0.5"), ("macro", "0.5"), True, True),
        (("constant", "0.5"), ("macro", "0.25"), True, True),
        (("constant", '"ab"'), ("macro", '"ab"'), True, True),
        (("constant", '"ab"'), ("macro", '"cd"'), True, True),
        # ``"x" NAME`` and ``case``-like uses end with the macro.
        (("macro", '"ab"'), ("constant", '"ab"'), False, False),
        (("macro", "0.5"), ("constant", "0.5"), False, False),
        # ``K / 2`` is another number.
        (("constant", "3.0"), ("macro", "3"), False, False),
        (("constant", '"3"'), ("macro", "3"), False, False),
        (("constant", '"3"'), ("macro", "3.0"), False, False),
        # One string or two: the spellings do not say.
        (("constant", r'"\\x41"'), ("macro", '"A"'), False, False),
        (("macro", "5"), ("macro", "6"), False, False),
    ],
)
def test_a_form_is_joined_when_the_new_one_serves_every_use(old, new, c, cxx) -> None:
    assert _joins(old, new, c=True) is c
    assert _joins(old, new, c=False) is cxx


@pytest.mark.parametrize(
    ("spelled", "constant"),
    [
        ("const char[3]", True),
        ("const char [3]", True),
        ("const char *const", True),
        ("const char*const", True),
        ("const char *", False),
        ("char[3]", False),
        ("const char *const[2]", False),
    ],
)
def test_a_pointer_that_can_move_is_no_constant(spelled, constant) -> None:
    assert is_constant_string_type(spelled) is constant


@pytest.mark.parametrize(
    ("spelled", "macro", "kind"),
    [
        ("const char[3]", '"ab"', ChangeKind.PUBLIC_CONSTANT_FORM_CHANGED),
        ("const char[3]", '"cd"', ChangeKind.CONSTANT_CHANGED),
        ("const char *", '"ab"', ChangeKind.CONSTANT_REMOVED),
    ],
)
def test_a_character_array_becomes_a_macro(spelled, macro, kind) -> None:
    variable = Variable(
        name="kName",
        mangled="kName",
        type=spelled,
        visibility=Visibility.HIDDEN,
        is_const=True,
        value='"ab"',
        declared_in_headers_fact=Fact.present(True),
        binary_exported_fact=Fact.present(False),
    )
    old = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        variables=[variable],
        constants={"kName": '"ab"'},
        public_macro_constants=dict(_CONTEXT),
    )
    new = AbiSnapshot(
        library="l",
        version="2",
        from_headers=True,
        public_macro_constants={**_CONTEXT, "kName": encode(f" {macro}")},
    )
    removed = Change(
        kind=ChangeKind.CONSTANT_REMOVED, symbol="kName", description="gone"
    )
    (change,) = join_constant_forms([removed], old, new)
    assert change.kind is kind
