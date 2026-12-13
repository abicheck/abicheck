# SPDX-License-Identifier: Apache-2.0
"""Check which stored complex-element array aliases prove C type equivalence."""

from dataclasses import replace

import pytest

from abicheck.compare.c_fixed_array_spelling import equivalent_c_complex_arrays
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.fact import Fact
from abicheck.model.snapshot import AbiSnapshot

_SAMPLE = AbiFundamental(
    encoding=FundamentalEncoding.COMPLEX_BINARY64, size=16, align=8
)


@pytest.mark.parametrize(
    ("new_spelling", "target", "fact", "equivalent"),
    (
        ("Sample[2][3]", "_Complex double", Fact.present(_SAMPLE), True),
        ("Sample[3][2]", "_Complex double", Fact.present(_SAMPLE), False),
        ("Sample[2][3]", "_Atomic(_Complex double)", Fact.present(_SAMPLE), False),
        (
            "Sample[2][3]",
            "_Complex double",
            Fact.present(replace(_SAMPLE, align=16)),
            False,
        ),
        ("Sample[2][3]", "_Complex double", None, False),
        ("Sample[2][3]", "Sample", Fact.present(_SAMPLE), False),
    ),
)
def test_fixed_complex_array_aliases(
    new_spelling: str, target: str, fact: Fact[AbiFundamental] | None, equivalent: bool
) -> None:
    old = AbiSnapshot(library="libsample.so", version="old")
    new = AbiSnapshot(library="libsample.so", version="new")
    new.declarations.typedefs["Sample"] = target
    if fact is not None:
        new.typedef_abi_facts = {"Sample": fact}
    assert (
        equivalent_c_complex_arrays("_Complex double[2][3]", new_spelling, old, new)
        is equivalent
    )
