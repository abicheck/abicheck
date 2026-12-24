"""The class a synthesized constructor key belongs to."""

from __future__ import annotations

import pytest

from abicheck.compare.overload_set_key import (
    function_overload_set_key,
    overload_set_key,
)
from abicheck.model import Function
from abicheck.model.synthetic_key import SYNTHETIC_CTOR_KEY_PREFIX, synthetic_ctor_owner


@pytest.mark.parametrize("params", ["", "int", "int (*)(long)", "ns::B<int (int)>"])
@pytest.mark.parametrize(
    "owner",
    ["C", "ns::C", "ns::C<int>", "ns::C<int (int)>", "ns::C<ns::B<void ()>, 2>"],
)
def test_a_bare_constructor_name_takes_its_class_from_the_key(
    owner: str, params: str
) -> None:
    key = f"{SYNTHETIC_CTOR_KEY_PREFIX}{owner}({params})"
    assert synthetic_ctor_owner(key) == owner
    constructor = Function(name="C", mangled=key, return_type="void")
    assert function_overload_set_key(constructor, "C") == overload_set_key(
        f"{owner}::C"
    )


def test_other_functions_keep_their_name() -> None:
    plain = Function(name="f", mangled="f", return_type="void")
    assert function_overload_set_key(plain, "f") == "f"
