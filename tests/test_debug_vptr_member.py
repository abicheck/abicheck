# SPDX-License-Identifier: Apache-2.0
"""The compiler's vptr member is not a data member a class can lose."""

from __future__ import annotations

import itertools
import shutil
import subprocess
import sys

import pytest

from abicheck.service import CompareRequest, InputSpec, run_compare_request

SHAPES = {
    "own": "struct C : P { double m; virtual int f(); };",
    "base": "struct C : V { double m; virtual int f(); };",
    "virtual_base": "struct C : virtual V { double m; virtual int f(); };",
    "none": "struct C : P { double m; int f(); };",
}
COMMON = "struct P { int p; }; struct V { virtual int g(); };"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="needs Linux ELF"),
]


@pytest.mark.parametrize("driver", ["g++", "clang++"])
@pytest.mark.parametrize("old,new", list(itertools.permutations(SHAPES, 2)))
def test_no_report_calls_the_vptr_a_removed_field(tmp_path, driver, old, new):
    if shutil.which(driver) is None:
        pytest.skip(f"needs {driver}")
    sides = []
    for side, shape in (("old", old), ("new", new)):
        source = tmp_path / f"{side}.cpp"
        source.write_text(
            f"{COMMON} {SHAPES[shape]}\nint C::f() {{ return 0; }}\n"
            "int V::g() { return 1; }\nint use(C *p) { return p->m > 0; }\n"
        )
        library = tmp_path / side / "liba.so"
        library.parent.mkdir()
        subprocess.run(
            [driver, "-g", "-shared", "-fPIC", str(source), "-o", str(library)],
            check=True,
        )
        sides.append(InputSpec(path=library))
    result = run_compare_request(CompareRequest(*sides)).diff
    # Every pair moves a base or the dispatch of f, so each is a break.
    assert result.verdict.name == "BREAKING"
    rows = [(c.kind.value, c.symbol) for c in result.changes]
    assert not [row for row in rows if "_vptr" in str(row[1])], rows
    assert {k for k, _ in rows} & {"type_base_changed", "type_vtable_changed"}
