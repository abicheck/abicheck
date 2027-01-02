# SPDX-License-Identifier: Apache-2.0
"""A nested union with an explicitly typed enum member."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from abiforge.model.api_variants.core import Pair
from abiforge.run.api_variants import build, driver, judge, outcomes
from abiforge.run.c_abi_l2 import native_glibc_version


def _header(member: str) -> str:
    return f"""
enum Tiny : unsigned char {{ last = 7 }};
template<class T> struct Host {{
    union Entry {{ int a; {member} m; }};
}};
Host<int>::Entry* items();
Host<int>::Entry first();
int revision();
"""


def _source(revision: int) -> str:
    return f"""
static Host<int>::Entry values[2] = {{{{.m = last}}, {{.m = last}}}};
Host<int>::Entry* items() {{ return values; }}
Host<int>::Entry first() {{ return values[0]; }}
int revision() {{ return {revision}; }}
"""


@pytest.mark.integration
@pytest.mark.parametrize("backend,family", [("castxml", "gcc"), ("clang", "clang")])
def test_enum_in_a_lazily_instantiated_union(
    tmp_path: Path, backend: str, family: str
) -> None:
    std = "c++14"
    cc = driver(family, std)
    if not native_glibc_version() or not cc or not shutil.which(backend):
        pytest.skip("needs Linux AMD64, header reader and compiler")
    # The old client uses a four-byte stride. On LP64 the wide alternative
    # places zero (the high byte at offset 4 of the first 7) at its second
    # read. This does not depend on the contents of a padding byte.
    for member, wide in [("unsigned char", False), ("unsigned long", True)]:
        pair = Pair(
            header=(_header("enum Tiny"), _header(member)),
            source=(_source(1), _source(2)),
            client="Tiny t = items()[1].m; r = t + first().m;",
        )
        root = tmp_path / ("wide" if wide else "byte")
        sides = [build(pair, i, root / str(i), cc, std) for i in (0, 1)]
        assert sides[0].so.read_bytes() != sides[1].so.read_bytes()
        assert outcomes(pair, sides, root, family, cc, std) == (
            "breaks" if wide else "keeps",
            "rejects",
        )
        verdict, kinds = judge(sides, backend, None, std)
        if wide:
            assert verdict == "BREAKING" and "UNION_FIELD_TYPE_CHANGED" in kinds
        else:
            assert verdict == "API_BREAK" and kinds == {"ABI_EQUIVALENT_TYPE_CHANGED"}
