# SPDX-License-Identifier: Apache-2.0
"""A header that uses an implicit default constructor does not take it away.

Clang writes an implicit constructor down once the header calls it, and stops
saying that the class still needs one. Read as "the class declares its own",
that reported ``P::P()`` as removed.

Oracle: g++ says whether ``P p;`` compiles with each header.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.dumper import dump
from abicheck.model.change_catalog.kinds import ChangeKind

#: case -> what the new header holds beside ``get``
_USES = {
    "argument": ("struct P { int x; };", "int set(P p = P());"),
    "braces": ("struct P { int x; };", "int set(P p = P{});"),
    "reference": ("struct P { int x; };", "int set(const P &p = P());"),
    "body": ("struct P { int x; };", "inline int one() { P p; p.x = 1; return p.x; }"),
    "member": ("struct P { int x; };", "struct H { P p; H(P q = P()) : p(q) {} };"),
    "initializer": ("struct P { int x = 3; };", "int set(P p = P());"),
    "replaced": ("struct P { int x; P(int x) : x(x) {} };", "int set(P p = P(1));"),
    "deleted": ("struct P { int x; P() = delete; };", "int set(P *p);"),
}


@pytest.mark.integration
@pytest.mark.parametrize("case", sorted(_USES))
def test_a_used_default_constructor_is_still_there(tmp_path: Path, case: str) -> None:
    if not shutil.which("clang"):
        pytest.skip("clang not found")
    record, use = _USES[case]
    first = "struct P { int x = 3; };" if case == "initializer" else _USES["body"][0]
    sides, made = [], []
    for side, text in (("old", first), ("new", f"{record}\n{use}")):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.h"
        header.write_text(f"{text}\nint get(const P *p);\n")
        (root / "api.cpp").write_text(
            '#include "api.h"\nint get(const P *p) { return p->x; }\n'
        )
        library = ["g++", "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
        subprocess.run(library, cwd=root, check=True)
        (root / "app.cpp").write_text('#include "api.h"\nvoid f() { P p; (void)p; }\n')
        client = ["g++", "-fsyntax-only", "app.cpp"]
        built = subprocess.run(client, cwd=root, capture_output=True)
        made.append(built.returncode == 0)
        sides.append(
            dump(
                root / "liba.so",
                headers=[header],
                public_headers=[header],
                version=side,
                header_backend="clang",
            )
        )
    assert made[0]
    lost = [
        change.symbol
        for change in compare(*sides).changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED
        and change.symbol == "P::P()"
    ]
    assert bool(lost) is not made[1]
