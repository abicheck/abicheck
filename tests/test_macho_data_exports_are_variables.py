# SPDX-License-Identifier: Apache-2.0
"""A Mach-O data export is a variable on every dump route.

The oracle is the image itself: each symbol's section is chosen here, and a
section holds code only when the linker says so.
"""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.dumper import dump
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot
from abicheck.workflows.dump.macho import extract_macho
from tests._macho_synthetic import N_EXT, N_SECT, MachoSymbol, write_dylib

_SECTIONS = [
    ("__TEXT", "__text", 0x1000, 0x100),
    ("__TEXT", "__const", 0x1100, 0x100),
    ("__DATA_CONST", "__const", 0x4000, 0x100),
    ("__DATA", "__data", 0x8000, 0x100),
]
_FUNCTIONS = {"plain_c": 1, "_ZN3KLUD1Ev": 1, "_ZN3KLUD0Ev": 1}
_OBJECTS = {
    "_ZTS3KLU": 2,
    "limit": 2,
    "_ZTI3KLU": 3,
    "_ZTV3KLU": 3,
    "_ZTT3KLU": 3,
    "counter": 4,
    "_ZN2ns5valueE": 4,
}


def _library(path: Path) -> Path:
    path.parent.mkdir(exist_ok=True)
    symbols = [
        MachoSymbol(
            f"_{name}",
            N_SECT | N_EXT,
            n_sect=section,
            n_value=_SECTIONS[section - 1][2] + 8 * index,
        )
        for index, (name, section) in enumerate({**_FUNCTIONS, **_OBJECTS}.items())
    ]
    return write_dylib(path, symbols, sections=_SECTIONS)


def _names(snap: AbiSnapshot) -> tuple[set[str], set[str]]:
    store = snap.declarations
    return {f.mangled for f in store.functions}, {v.mangled for v in store.variables}


_WANTED = (set(_FUNCTIONS), set(_OBJECTS))


@pytest.mark.parametrize("route", ["extractor", "dumper", "cli"])
def test_each_route_separates_code_from_data(tmp_path: Path, route: str) -> None:
    lib = _library(tmp_path / "libk.dylib")
    if route == "extractor":
        snap = extract_macho(lib, "1")
    elif route == "dumper":
        snap = dump(lib, [], version="1")
    else:
        out = tmp_path / "s.json"
        assert (
            CliRunner().invoke(main, ["dump", str(lib), "-o", str(out)]).exit_code == 0
        )
        snap = load_snapshot(out)
    assert _names(snap) == _WANTED


def _older(path: Path, *, constants_are_code: bool) -> set[str]:
    """Rewrite a dump into what an older abicheck stored: every export a
    function and, before sections were asked for code, ``__TEXT`` constants
    marked as code. Returns the names that document cannot tell from code."""
    doc = json.loads(path.read_text())
    payload = doc["sections"]["declarations"]["payload"]
    for var in payload.pop("variables"):
        function = {k: v for k, v in var.items() if k not in ("type", "type_fact")}
        payload["functions"].append({**function, "return_type": "?"})
    payload["variables"] = []
    in_text = {name for name, section in _OBJECTS.items() if section == 2}
    if constants_are_code:
        for export in doc["sections"]["binary"]["payload"]["macho"]["exports"]:
            if export["name"] in in_text:
                export["is_data"] = False
    path.write_text(json.dumps(doc))
    return {"limit"} if constants_are_code else set()


@pytest.mark.parametrize("constants_are_code", [False, True])
def test_an_older_snapshot_is_corrected_from_its_own_export_table(
    tmp_path: Path, constants_are_code: bool
) -> None:
    lib = _library(tmp_path / "libk.dylib")
    out = tmp_path / "s.json"
    assert CliRunner().invoke(main, ["dump", str(lib), "-o", str(out)]).exit_code == 0
    unknown = _older(out, constants_are_code=constants_are_code)
    functions, variables = _names(load_snapshot(out))
    assert functions == set(_FUNCTIONS) | unknown
    assert variables == set(_OBJECTS) - unknown


@pytest.mark.parametrize(("old", "new"), product(["live", "stored", "older"], repeat=2))
def test_one_library_has_no_change_across_live_and_stored_operands(
    tmp_path: Path, old: str, new: str
) -> None:
    operands = []
    for side, form in (("old", old), ("new", new)):
        lib = operand = _library(tmp_path / side / "libk.dylib")
        if form != "live":
            operand = tmp_path / side / "s.json"
            done = CliRunner().invoke(main, ["dump", str(lib), "-o", str(operand)])
            assert done.exit_code == 0, done.output
        if form == "older":
            _older(operand, constants_are_code=False)
        operands.append(str(operand))
    report = tmp_path / "r.json"
    CliRunner().invoke(main, ["compare", *operands, "-o", f"json={report}"])
    kinds = {c["kind"] for c in json.loads(report.read_text())["changes"]}
    assert kinds <= {"soname_changed"}
