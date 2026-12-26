# SPDX-License-Identifier: Apache-2.0
"""One struct tag, two records: the answer may not depend on the link order."""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker_types import DiffResult
from abicheck.service import (
    CompareRequest,
    InputSpec,
    resolve_input,
    run_compare_request,
)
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

PUBLIC = {"old": "int a; int b;", "new": "int b; int a;"}
PRIVATE = {"old": "int x; int y;", "new": "int y; long q; int x;"}
ORDERS = (("public", "private"), ("private", "public"))


def _build(folder: Path, public: str, private: str, order: tuple[str, ...]) -> Path:
    """A library whose two units each define their own ``struct S``."""
    folder.mkdir()
    (folder / "api.h").write_text(
        f"struct S {{ {public} }};\nint visible(struct S *);\n"
    )
    (folder / "public.c").write_text(
        '#include "api.h"\nint visible(struct S *s) { return sizeof *s; }\n'
    )
    (folder / "private.c").write_text(
        f"struct S {{ {private} }};\n"
        "static int peek(struct S *s) { return s->x; }\n"
        "static struct S kept;\n"
        "__attribute__((used, visibility(\"hidden\"))) int look(void) { return peek(&kept); }\n"
    )  # fmt: skip
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", *(f"{name}.c" for name in order), "-o", "lib.so"],
        cwd=folder, check=True,
    )  # fmt: skip
    return folder


def _compare(old: Path, new: Path, headers: bool) -> DiffResult:
    sides = [
        InputSpec(path=side / "lib.so", headers=(side / "api.h",) if headers else ())
        for side in (old, new)
    ]
    return run_compare_request(CompareRequest(*sides)).diff


@pytest.mark.parametrize("orders", list(itertools.product(ORDERS, ORDERS)))
def test_the_header_names_the_public_record(tmp_path, orders):
    first, second = orders
    old = _build(tmp_path / "old", PUBLIC["old"], PRIVATE["old"], first)
    private = _build(tmp_path / "private", PUBLIC["old"], PRIVATE["new"], second)
    public = _build(tmp_path / "public", PUBLIC["new"], PRIVATE["old"], second)
    same = _compare(old, private, headers=True)
    assert (same.verdict.name, same.changes) == ("NO_CHANGE", [])
    broken = _compare(old, public, headers=True)
    assert broken.verdict.name == "BREAKING"
    assert not {"x", "y", "q"} & {c.field_name for c in broken.changes}


@pytest.mark.parametrize(
    "edited",
    [
        PRIVATE["new"],
        "int x; double y;",
        "char x; char y;",
        "long double x; int y;",
        "int x; struct { long q; } y;",
    ],
)
def test_without_headers_every_link_order_gives_one_answer(tmp_path, edited):
    answers: dict[str, set[str]] = {"same": set(), "public": set(), "private": set()}
    for i, (first, second) in enumerate(itertools.product(ORDERS, ORDERS)):
        root = tmp_path / str(i)
        root.mkdir()
        old = _build(root / "old", PUBLIC["old"], PRIVATE["old"], first)
        for edit, seen in answers.items():
            new = _build(
                root / edit,
                PUBLIC["new" if edit == "public" else "old"],
                edited if edit == "private" else PRIVATE["old"],
                second,
            )
            result = _compare(old, new, headers=False)
            # No source here is packed, so the alignment of one definition was
            # set against the members of the other if this is reported.
            assert "struct_packing_changed" not in {
                c.kind.value for c in result.changes
            }
            rows = sorted(
                (c.kind.value, c.symbol, str(c.old_value), str(c.new_value))
                for c in result.changes
            )
            seen.add(json.dumps([result.verdict.name, rows]))
            assert any(
                "several different definitions" in w and "(S)" in w
                for w in result.coverage_warnings
            )
    assert {edit: len(seen) for edit, seen in answers.items()} == dict.fromkeys(
        answers, 1
    )
    assert json.loads(answers["same"].pop()) == ["NO_CHANGE", []]
    # Whether a consumer can see the record is not known without a header.
    for edit in ("public", "private"):
        assert json.loads(answers[edit].pop())[0] == "BREAKING"


def _fields(result: DiffResult) -> set[str]:
    return {c.field_name for c in result.changes if c.field_name}


@pytest.mark.parametrize("orders", list(itertools.product(ORDERS, ORDERS)))
def test_every_edited_definition_is_compared(tmp_path, orders):
    """One pair may not stand for the others, however alike its sides are."""
    old = _build(
        tmp_path / "old", PUBLIC["old"], "int x; int b1; int c; int d;", orders[0]
    )
    new = _build(tmp_path / "new", PUBLIC["new"], "int x; int b1; int d; int c;", orders[1])  # fmt: skip
    result = _compare(old, new, headers=False)
    assert result.verdict.name == "BREAKING"
    assert {"a", "b", "c", "d"} <= _fields(result)
    rows = [(c.kind, c.symbol, c.field_name, c.old_value, c.new_value)
            for c in result.changes]  # fmt: skip
    assert len(rows) == len(set(rows))


@pytest.mark.parametrize("orders", list(itertools.product(ORDERS, ORDERS)))
def test_a_definition_edited_into_another_one_is_a_change(tmp_path, orders):
    old = _build(tmp_path / "old", "int x; int y;", "int y; int x;", orders[0])
    new = _build(tmp_path / "new", "int y; int x;", "int y; int x;", orders[1])
    result = _compare(old, new, headers=False)
    assert result.verdict.name == "BREAKING"
    assert {"x", "y"} <= _fields(result)
    # The other way round a definition appears, and none that was there is gone.
    assert _compare(new, new, headers=False).verdict.name == "NO_CHANGE"


#: An edit of the second definition, and the kind only that edit gives.
SECOND_EDITS = {
    "kind": ("struct S { int x; };", "union S { int x; };", "type_kind_changed"),
    "retype": ("struct S { int x; };", "struct S { float x; };", "type_field_type_changed"),
    "size": ("struct S { int x; };", "struct S { int x; int y; };", "type_size_changed"),
    "removed": ("struct S { int x; int y; };", "struct S { int x; };", "type_field_removed"),
}  # fmt: skip
#: Edits of the first definition. It has more members, so it is compared first.
FIRST_EDITS = {
    "order": ("int a; int b; int c; int d;", "int a; int b; int d; int c;"),
    "same_abi": ("long x; int b; int c; int d;", "long long x; int b; int c; int d;"),
}


@pytest.mark.parametrize("order", list(itertools.permutations(("one", "two"))))
@pytest.mark.parametrize("first", FIRST_EDITS)
@pytest.mark.parametrize("second", SECOND_EDITS)
def test_a_later_definition_is_judged_like_a_lone_one(tmp_path, first, second, order):
    """The oracle is the same edit in a library that has only that ``S``."""

    def build(name: str, units: dict[str, str]) -> Path:
        out = tmp_path / name
        out.mkdir()
        for unit, record in units.items():
            tag = f"{record.split()[0]} S"
            code = f"{record} int use_{unit}({tag} *s) {{ return s->x; }}"
            (out / f"{unit}.c").write_text(code)
        subprocess.run(
            ["gcc", "-g", "-shared", "-fPIC", *(f"{u}.c" for u in units), "-o", "lib.so"],
            cwd=out, check=True,
        )  # fmt: skip
        return out

    def rows(result: DiffResult) -> set[tuple[object, ...]]:
        return {
            (c.kind.value, c.symbol, c.field_name, c.old_value, c.new_value)
            for c in result.changes
            if "S" in (c.symbol, c.symbol.partition("::")[0])
        }

    before, after = FIRST_EDITS[first]
    # ``a`` and ``x`` name the same leading member in the unit's own accessor.
    before, after = (t.replace("int a;", "int x;") for t in (before, after))
    old2, new2, kind = SECOND_EDITS[second]
    old = {"one": f"struct S {{ {before} }};", "two": old2}
    new = {"one": f"struct S {{ {after} }};", "two": new2}
    lone = _compare(
        build("lone_old", {"two": old2}), build("lone_new", {"two": new2}), False
    )
    assert kind in {c.kind.value for c in lone.changes}
    both = _compare(
        build("old", {u: old[u] for u in order}),
        build("new", {u: new[u] for u in order}),
        headers=False,
    )
    assert rows(lone) <= rows(both)
    assert both.verdict.name == "BREAKING"
    # Each detector accounts for what it found in every round.
    named = {d.name: d.changes_count for d in lone.detector_results if d.changes_count}
    counts = {d.name: d.changes_count for d in both.detector_results}
    assert all(counts[name] >= count for name, count in named.items())


def test_the_selected_definition_is_the_one_lookups_find(tmp_path):
    from abicheck.compare.conflicting_debug_records import settle_conflicting_records

    sides = [
        resolve_input(
            _build(tmp_path / n, PUBLIC["old"], PRIVATE[n], ORDERS[0]) / "lib.so"
        )
        for n in ("old", "new")
    ]
    for snap in sides:
        assert snap.type_by_name("S") is not None  # the index is warm
    for snap in settle_conflicting_records(*sides)[0]:
        (record,) = (t for t in snap.declarations.types if t.name == "S")
        assert snap.type_by_name("S") is record


def test_a_symbol_with_two_providers_is_reported_for_the_one_that_changed(tmp_path):
    def side(name: str, body: str) -> Path:
        out = tmp_path / name
        out.mkdir()
        for lib, members in (("one", "int x; int y;"), ("two", body)):
            code = (
                f"struct R {{ {members} }}; int shared(struct R *r) {{ return r->x; }}"
            )
            subprocess.run(
                ["gcc", "-g", "-xc", "-", "-shared", "-fPIC",
                 f"-Wl,-soname,lib{lib}.so.1", "-o", str(out / f"lib{lib}.so.1")],
                input=code, text=True, check=True,
            )  # fmt: skip
        return out

    old, new = side("old", "int x; int y;"), side("new", "int y; int x;")
    report = tmp_path / "report.json"
    done = subprocess.run(
        abicheck_command("compare", str(old), str(new), "-o", f"json={report}"),
        capture_output=True, check=False,
    )  # fmt: skip
    assert done.returncode == 4
    data = json.loads(report.read_text())
    assert {
        row["library"]: row["verdict"] for row in data["libraries"]
    } == {"libone.so.1": "NO_CHANGE", "libtwo.so.1": "BREAKING"}  # fmt: skip
