# Copyright 2026 Nikolay Petrov
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Debug info must not switch off the ``.pyi`` public-contract oracle.

An extension's importers cannot see its internal functions and types, with or
without ``-g``. Debug info gives every exported declaration a public
visibility, which used to pass for a public C-header surface, so the same
internal churn was demoted without ``-g`` and BREAKING with it.

The oracle for the churn rows is the language rule itself (nothing ``import``
reaches changed), and the controls are real Python-visible, loader-visible and
header-declared breaks.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc"),
    # GNU ld flags and in-file DWARF; test_python_stub_every_binary_format.py
    # covers the stub oracle on the host's own format and on PE.
    pytest.mark.skipif(sys.platform != "linux", reason="needs DWARF in an ELF module"),
]

_STUB = "def read(size: int) -> bytes: ...\n"
_INIT = "void *PyInit_ext(void) { return 0; }\n"

#: Internal churn, each a (old, new) pair of C definitions.
_CHURN = {
    "function-removed": ("int helper(int x) { return x; }", ""),
    "struct-resized": (
        "struct c { int n; int a[1]; }; int use(struct c *c) { return c->n; }",
        "struct c { int n; int a[2]; }; int use(struct c *c) { return c->n; }",
    ),
    "parameter-type": (
        "int use(int x) { return x != 0; }",
        "int use(double x) { return x != 0; }",
    ),
    "pointer-level": (
        "int use(int *x) { return x != 0; }",
        "int use(int **x) { return x != 0; }",
    ),
    "return-pointer-level": (
        "int *use(void) { return 0; }",
        "int **use(void) { return 0; }",
    ),
    "type-became-opaque": (
        "struct o { int n; }; int use(struct o *o) { return o != 0; }",
        "struct o; int use(struct o *o) { return o != 0; }",
    ),
    "struct-became-union": (
        "struct o { int n; }; int use(struct o *o) { return o != 0; }",
        "union o { int n; }; int use(union o *o) { return o != 0; }",
    ),
    "variable-resized": ("int table[4] = {1};", "int table[8] = {1};"),
    "enum-value": (
        "enum e { A = 1 }; int use(enum e x) { return x == A; }",
        "enum e { A = 2 }; int use(enum e x) { return x == A; }",
    ),
}


def _build(side: Path, body: str, *, stub: str | None = _STUB, flags=("-g",)) -> Path:
    side.mkdir(parents=True)
    (side / "ext.c").write_text(f"{body}\n{_INIT}")
    out = side / "ext.abi3.so"
    subprocess.run(
        ["gcc", "-shared", "-fPIC", *flags, str(side / "ext.c"), "-o", str(out)],
        check=True,
    )
    (side / "ext.c").unlink()
    if stub is not None:
        (side / "ext.pyi").write_text(stub)
    return out


def _compare(tmp_path: Path, old: Path, new: Path, *extra: str) -> tuple[int, Any]:
    report = tmp_path / "r.json"
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), *extra, "-o", f"json={report}"]
    )
    assert report.exists(), result.output
    return result.exit_code, json.loads(report.read_text())


def _breaks(report: Any) -> set[str]:
    return {
        c["kind"] for c in report["changes"] if c["severity"] in ("breaking", "error")
    }


@pytest.mark.parametrize("flags", [("-g",), ("-g0",)], ids=["debug", "no-debug"])
@pytest.mark.parametrize("churn", sorted(_CHURN))
def test_internal_churn_does_not_break_importers(
    tmp_path: Path, churn: str, flags: tuple[str, ...]
) -> None:
    before, after = _CHURN[churn]
    old = _build(tmp_path / "v1", before, flags=flags)
    new = _build(tmp_path / "v2", after, flags=flags)
    code, report = _compare(tmp_path, old, new)
    assert _breaks(report) == set()
    # Without debug info the layout is unread, so the run may be unconfirmed.
    assert code == 0 or (flags == ("-g0",) and code == 1), report["changes"]
    demoted = report["surface_scope"]["out_of_surface_changes"]
    if (churn, flags) == ("type-became-opaque", ("-g",)):
        # Debug info that only declares a type does not say the type is gone.
        notes = report["analysis_assurance"]["notes"]
        assert any("does not define o" in note for note in notes), notes
    elif flags == ("-g",) or churn == "function-removed":
        assert demoted, "the churn is disclosed, not dropped"
        assert {c["reason"] for c in demoted} == {"off-python-surface"}


def test_a_stub_break_beside_internal_churn_is_reported(tmp_path: Path) -> None:
    before, after = _CHURN["struct-resized"]
    old = _build(tmp_path / "v1", before)
    new = _build(tmp_path / "v2", after, stub="def read(count: int) -> bytes: ...\n")
    code, report = _compare(tmp_path, old, new)
    assert code == 2
    assert {c["kind"] for c in report["changes"]} == {"python_api_parameter_renamed"}


def test_a_lost_init_export_still_breaks(tmp_path: Path) -> None:
    """Without its init export the module cannot be imported at all."""
    old = _build(tmp_path / "v1", "int helper(int x) { return x; }")
    new = _build(
        tmp_path / "v2",
        "extern int PyErr_Clear(void); int go(void) { return PyErr_Clear(); }\n"
        "#define PyInit_ext PyInit_other",
        flags=("-g", "-Wl,--unresolved-symbols=ignore-all"),
    )
    code, report = _compare(tmp_path, old, new)
    assert code == 4
    assert "PyInit_ext" in {c["symbol"] for c in report["changes"]}


@pytest.mark.parametrize("stub", [None, _STUB], ids=["no-stub", "with-stub"])
def test_a_break_in_a_declared_c_api_still_breaks(
    tmp_path: Path, stub: str | None
) -> None:
    """A hybrid module's header outranks the stub; no stub means no oracle."""
    before, after = _CHURN["function-removed"]
    old = _build(tmp_path / "v1", before, stub=stub)
    new = _build(tmp_path / "v2", after, stub=stub)
    extra: list[str] = []
    if stub is not None:
        if shutil.which("castxml") is None:
            pytest.skip("needs castxml")
        for side, text in (("old", "int helper(int x);\n"), ("new", "int other;\n")):
            header = tmp_path / f"{side}.h"
            header.write_text(text)
            extra += ["-H", f"{side}={header}"]
    code, report = _compare(tmp_path, old, new, *extra)
    assert code == 4
    assert "helper" in {c["symbol"] for c in report["changes"]}
