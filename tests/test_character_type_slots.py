"""``char8_t``, ``char16_t`` and ``char32_t`` in slots no symbol holds.

[basic.fundamental]/9: each is a type of its own with the representation of an
unsigned integer type. A member or a result that moves between the two keeps
every compiled client, and a pointer to it does not convert. The compiler
states both facts here.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_source_names_integration import build, report

PAIRS = {
    "char8_t": "unsigned char",
    "char16_t": "unsigned short",
    "char32_t": "unsigned int",
}
SLOTS = {
    "member": (
        "struct R {{ {t} m; int k; }}; int f(const R *r);",
        "int f(const R *r) {{ return r->k; }}",
        "R r; {t} x = r.m; (void)x;",
    ),
    "result": ("{t} f(int k);", "{t} f(int k) {{ return {t}(k); }}", "{t} x = f(1);"),
}


def _accepted(where: Path, body: str) -> bool:
    (where / "client.cpp").write_text(f'#include "api.h"\nvoid use() {{ {body} }}\n')
    done = subprocess.run(
        ["g++", "-std=c++20", "-w", "-fsyntax-only", str(where / "client.cpp")],
        capture_output=True,
    )
    return done.returncode == 0


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("pointer", ["", " *"], ids=["value", "pointer"])
@pytest.mark.parametrize("slot", SLOTS)
@pytest.mark.parametrize("character", PAIRS)
def test_a_character_type_becomes_the_integer_it_is_laid_out_as(
    tmp_path: Path, character: str, slot: str, pointer: str, frontend: str
) -> None:
    header, source, client = SLOTS[slot]
    old = f"using T = {character}{pointer};"
    names = []
    for side, base in (("old", character), ("new", PAIRS[character])):
        where = tmp_path / side
        where.mkdir()
        named = f"{base}{pointer}"
        # A functional cast needs a type of one word.
        (where / "api.h").write_text(
            f"#pragma once\nstatic_assert(sizeof({character}) == sizeof({base}));\n"
            f"{header.format(t=named)}\n"
        )
        body = source.format(t="T")
        build(where, f"using T = {named}; {body}", "-std=c++20", "-fpermissive")
        names.append(_accepted(where, f"{old} {client.format(t='T')}"))
    assert names == [True, not pointer]

    found = report(tmp_path, frontend=frontend, std="c++20")
    kinds = {c["kind"] for c in found["changes"]}
    if pointer:
        # Behind the pointer lies another type: no weaker than a source break.
        assert found["verdict"] in ("API_BREAK", "BREAKING"), kinds
    else:
        assert found["verdict"] == "COMPATIBLE_WITH_RISK", kinds
        assert "abi_equivalent_type_changed" in kinds
