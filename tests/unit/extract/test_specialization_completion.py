# SPDX-License-Identifier: Apache-2.0
"""Naming a specialization completes it, whichever compiler is asked.

The clang and native GCC reruns against a scripted compiler: it accepts an
assertion about any class it was given a definition for and names the line of
one it rejects. ``tests/test_castxml_specialization_completion.py`` runs the
real ones."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from abicheck.extract.headers.clang.named_specializations import (
    complete_named_specializations,
    named_specializations,
)
from abicheck.extract.headers.gcc.named_specializations import acquire_completed

_ASSERTED = re.compile(r"sizeof\((.+)\) > 0")


def _asserted(text: str) -> dict[int, str]:
    """``{line: class}`` of the assertions in a driver file."""
    lines = enumerate(text.splitlines(), 1)
    return {n: m[1] for n, line in lines if (m := _ASSERTED.search(line))}


def _specialization(name: str, argument: str, *, complete: bool) -> dict[str, Any]:
    node: dict[str, Any] = {
        "id": f"{name}<{argument}>",
        "kind": "ClassTemplateSpecializationDecl",
        "name": name,
        "inner": [{"kind": "TemplateArgument", "type": {"qualType": argument}}],
    }
    return {**node, "completeDefinition": True} if complete else node


def _template(name: str, *specializations: dict[str, Any], defined: bool = True) -> Any:
    pattern = {"kind": "CXXRecordDecl", "name": name, "completeDefinition": defined}
    parameter = {"kind": "TemplateTypeParmDecl", "name": "T"}
    return {
        "id": name,
        "kind": "ClassTemplateDecl",
        "name": name,
        "inner": [parameter, pattern, *specializations],
    }


def _unit(header: Path, *members: Any) -> dict[str, Any]:
    space = {
        "kind": "NamespaceDecl",
        "name": "n",
        "loc": {"file": str(header)},
        "inner": list(members),
    }
    return {"kind": "TranslationUnitDecl", "inner": [None, space]}


def _tree(header: Path, complete: set[str]) -> dict[str, Any]:
    def spec(name: str, argument: str) -> dict[str, Any]:
        done = f"::n::{name}<{argument}>" in complete
        return _specialization(name, argument, complete=done)

    # Completing A<int> names C<int>.
    third = [spec("C", "int")] if "::n::A<int>" in complete else []
    return _unit(
        header,
        _template("A", spec("A", "int")),
        _template("Bad", spec("Bad", "int")),
        _template("C", *third),
        _template("Fwd", spec("Fwd", "int"), defined=False),
    )


def test_clang_completes_what_it_can_and_what_that_names(tmp_path: Path) -> None:
    header, aggregate = tmp_path / "api.h", tmp_path / "agg.hpp"
    header.write_text("")
    runs: list[list[str]] = []

    def run() -> subprocess.CompletedProcess[str]:
        asked = _asserted(aggregate.read_text())
        runs.append(sorted(asked.values()))
        bad = [n for n, name in asked.items() if "Bad" in name]
        text = "".join(f"{aggregate}:{n}:1: error: no\n" for n in bad)
        return subprocess.CompletedProcess([], int(bool(bad)), "", text)

    def parse(_: subprocess.CompletedProcess[str]) -> dict[str, Any]:
        return _tree(header, set(_asserted(aggregate.read_text()).values()))

    root = complete_named_specializations(
        _tree(header, set()), [header], aggregate, run, parse
    )

    a, bad, c = "::n::A<int>", "::n::Bad<int>", "::n::C<int>"
    assert runs == [[a, bad], [a], [a, c]]
    assert named_specializations(root, [header]) == (bad,)


def test_clang_keeps_the_first_parse_when_no_line_is_named(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    root = _tree(header, set())
    failed = subprocess.CompletedProcess([], 1, "", "out of memory")
    aggregate = tmp_path / "agg.hpp"
    kept = complete_named_specializations(
        root, [header], aggregate, lambda: failed, lambda _: {}
    )
    assert kept is root


def test_another_projects_template_is_left_alone(tmp_path: Path) -> None:
    root = _tree(Path("/usr/include/v.h"), set())
    assert named_specializations(root, [tmp_path / "api.h"]) == ()


def _gcc_rows(header: Path, complete: set[str]) -> list[dict[str, Any]]:
    names = ["A<int>", "Bad<int>", *(["C<int>"] if "::A<int>" in complete else [])]
    base = {"kind": "record_type", "dependent": False, "source": str(header)}
    rows = [{**base, "name": n, "complete": f"::{n}" in complete} for n in names]
    foreign = {**base, "name": "V<int>", "complete": False, "source": "/usr/v.h"}
    pattern = {**base, "name": "A<T>", "complete": False, "dependent": True}
    closure = {**base, "name": "A<<lambda()> >", "complete": False}
    return [*rows, foreign, pattern, closure]


def test_gcc_completes_what_it_can_and_what_that_names(tmp_path: Path) -> None:
    header, wrapper = tmp_path / "api.h", tmp_path / "aggregate.h"
    wrapper.write_text('#include "api.h"\n')
    runs: list[list[str]] = []

    def acquire() -> list[dict[str, Any]]:
        asked = _asserted(wrapper.read_text())
        runs.append(sorted(asked.values()))
        bad = [n for n, name in asked.items() if "Bad" in name]
        if bad:
            raise RuntimeError("".join(f"{wrapper}:{n}:1: error: no\n" for n in bad))
        return _gcc_rows(header, set(asked.values()))

    rows = acquire_completed(wrapper, [header], acquire)

    assert runs == [
        [],
        ["::A<int>", "::Bad<int>"],
        ["::A<int>"],
        ["::A<int>", "::C<int>"],
    ]
    assert {r["name"] for r in rows if r["complete"]} == {"A<int>", "C<int>"}


def test_gcc_keeps_the_first_rows_when_no_line_is_named(tmp_path: Path) -> None:
    header, wrapper = tmp_path / "api.h", tmp_path / "aggregate.h"
    wrapper.write_text("")
    first = _gcc_rows(header, set())
    answers = iter([first])

    def acquire() -> list[dict[str, Any]]:
        for rows in answers:
            return rows
        raise RuntimeError("plugin crashed")

    assert acquire_completed(wrapper, [header], acquire) is first
