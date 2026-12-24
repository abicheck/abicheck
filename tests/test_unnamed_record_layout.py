# SPDX-License-Identifier: Apache-2.0
"""A member whose type has no name still has a layout to compare."""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.service import CompareRequest, InputSpec, run_compare_request
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (
            sys.platform == "linux" and shutil.which("gcc") and shutil.which("castxml")
        ),
        reason="needs Linux, gcc and castxml",
    ),
]

MEMBERS = ("char a;", "int b;", "short c;")
#: Where the unnamed record sits, and how a consumer reaches its members.
SHAPES = {
    "named": ("struct {{ {body} }} s;", "s."),
    "const": ("const struct {{ {body} }} s;", "s."),
    "array": ("struct {{ {body} }} s[2];", "s[1]."),
    "in_union": ("union {{ struct {{ {body} }} s; int z; }} u;", "u.s."),
    "in_struct": ("struct {{ char q; struct {{ {body} }} s; }} t;", "t.s."),
    "in_array": ("struct {{ struct {{ {body} }} s[2]; }} t[2];", "t[1].s[1]."),
    "injected": ("struct {{ {body} }};", ""),
    "union": ("union {{ {body} }} s;", "s."),
}
CASES = [
    (shape, order)
    for shape in SHAPES
    for order in itertools.permutations(MEMBERS)
]  # fmt: skip


def _source(bodies: list[tuple[str, str]]) -> str:
    return "\n".join(
        f"struct R{i} {{ int head; {text.format(body=body)} int tail; }};"
        f" int use{i}(struct R{i} *);"
        for i, (text, body) in enumerate(bodies)
    )


def _build(folder: Path, bodies: list[tuple[str, str]], headers: bool) -> InputSpec:
    folder.mkdir()
    header = folder / "api.h"
    header.write_text(_source(bodies) + "\n")
    code = "".join(
        f"int use{i}(struct R{i} *r) {{ return r != 0; }}\n" for i in range(len(bodies))
    )
    source = folder / "api.c"
    source.write_text(f'#include "api.h"\n{code}')
    library = folder / "libapi.so"
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", str(source), "-o", str(library)], check=True
    )
    if headers:
        subprocess.run(["strip", "--strip-unneeded", str(library)], check=True)
    return InputSpec(path=library, headers=(header,) if headers else ())


def _offsets(folder: Path) -> list[tuple[int, ...]]:
    """Every member's offset, by the consumer's own compiler."""
    lines = [
        f'printf("%zu %zu %zu\\n", {", ".join(f"offsetof(struct R{i}, {SHAPES[shape][1]}{m})" for m in "abc")});'
        for i, (shape, _) in enumerate(CASES)
    ]
    program = folder / "probe"
    subprocess.run(
        ["gcc", "-xc", "-", f"-I{folder}", "-o", str(program)],
        input='#include <stddef.h>\n#include <stdio.h>\n#include "api.h"\n'
        f"int main(void) {{ {' '.join(lines)} }}\n",
        text=True, check=True,
    )  # fmt: skip
    out = subprocess.run([program], capture_output=True, text=True, check=True).stdout
    return [tuple(map(int, line.split())) for line in out.splitlines()]


@pytest.mark.parametrize("headers", [True, False], ids=["stripped+headers", "debug"])
def test_every_member_order_is_judged_by_its_offsets(tmp_path, headers):
    base = [(SHAPES[shape][0], " ".join(MEMBERS)) for shape, _ in CASES]
    edited = [(SHAPES[shape][0], " ".join(order)) for shape, order in CASES]
    old = _build(tmp_path / "old", base, headers)
    new = _build(tmp_path / "new", edited, headers)
    moved = [
        a != b
        for a, b in zip(
            _offsets(tmp_path / "old"), _offsets(tmp_path / "new"), strict=True
        )
    ]
    assert 0 < sum(moved) < len(CASES)
    result = run_compare_request(CompareRequest(old, new)).diff
    breaking = {
        c.symbol
        for c in result.changes
        if c.compatibility_decision and c.compatibility_decision.value == "BREAKING"
    }
    assert [f"R{i}" in breaking for i in range(len(CASES))] == moved


@pytest.mark.parametrize("edit,code", [("int b; int a;", 4), ("int a; int b;", 0)])
def test_the_command_line_and_a_stored_baseline_agree(tmp_path, edit, code):
    text = "struct {{ {body} }} s;"
    old = _build(tmp_path / "old", [(text, "int a; int b;")], True)
    new = _build(tmp_path / "new", [(text, edit)], True)
    baseline = tmp_path / "old.json"

    def abicheck(*args: str) -> int:
        done = subprocess.run(abicheck_command(*args), capture_output=True, check=False)
        return done.returncode

    assert not abicheck(
        "dump", str(old.path), "-H", str(old.headers[0]), "-o", str(baseline)
    )
    for operand, extra in (
        (old.path, ["--header", f"old={old.headers[0]}"]),
        (baseline, []),
    ):
        report = tmp_path / "report.json"
        got = abicheck(
            "compare", str(operand), str(new.path), *extra,
            "--header", f"new={new.headers[0]}", "-o", f"json={report}",
        )  # fmt: skip
        assert got == code
        assert bool(json.loads(report.read_text())["changes"]) is bool(code)


@pytest.mark.parametrize("headers", [True, False], ids=["stripped+headers", "debug"])
def test_a_nested_kind_counts_and_a_nested_unions_order_does_not(tmp_path, headers):
    """At every depth: a union's members share one offset, a struct's do not."""
    pair = "union {{ {body} }} v;"
    texts = [pair]
    for i in range(3):
        texts.append(f"struct {{{{ {texts[-1]} }}}} w{i};")
    reordered = (
        [(t, "int a; int b;") for t in texts],
        [(t, "int b; int a;") for t in texts],
    )
    old, new = (
        _build(tmp_path / f"order{i}", side, headers)
        for i, side in enumerate(reordered)
    )
    assert run_compare_request(CompareRequest(old, new)).diff.changes == []
    # One member each: only the kind differs, and no offset or size moves.
    bodies = [(t, "int a;") for t in texts]
    changed = [(t.replace("union", "struct"), body) for t, body in bodies]
    result = run_compare_request(
        CompareRequest(
            _build(tmp_path / "union", bodies, headers),
            _build(tmp_path / "struct", changed, headers),
        )
    ).diff
    assert {c.symbol.split("::")[0] for c in result.changes} >= {
        f"R{i}" for i in range(len(texts))
    }
