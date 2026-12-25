# SPDX-License-Identifier: Apache-2.0
"""A macro named like a public enumerator changes what a rebuilt client sees.

The oracle is the C compiler: a client asserts the old value of the name.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest
from _abicheck_subprocess import abicheck_command, abicheck_env

from abicheck.compare.public_macro_constants import (
    diff_public_macro_constants,
    diff_public_macro_enumerators,
)
from abicheck.detector_registry import registry
from abicheck.model import AbiSnapshot
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.entities import EnumMember, EnumType

_SCOPE = {
    "@format": "2",
    "@producer": "clang",
    "@header": "api.h",
    "@external": "",
}
_ENUM = "enum {{ OPT_A = {}, OPT_B = 2 }};"


def _macro_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    return diff_public_macro_constants(old, new) + diff_public_macro_enumerators(
        old, new
    )


def _snapshot(macros: dict[str, str], *enums: EnumType) -> AbiSnapshot:
    snapshot = AbiSnapshot(
        library="l", version="1", public_macro_constants={**_SCOPE, **macros}
    )
    snapshot.declarations.enums.extend(enums)
    return snapshot


@pytest.mark.parametrize("value", [-1, 0, 1, 5])
@pytest.mark.parametrize("macro", ["0", "1", "5", "?", None])
@pytest.mark.parametrize("anonymous", [False, True])
def test_only_a_different_plain_value_is_a_change(
    value: int, macro: str | None, anonymous: bool
) -> None:
    enum = EnumType("" if anonymous else "opt", [EnumMember("OPT_A", value)])
    macros = {} if macro is None else {"OPT_A": macro}
    found = _macro_changes(
        _snapshot({}, enum), _snapshot({**macros, "UNRELATED": "9"}, enum)
    )
    expected = macro in ("0", "1", "5") and str(value) != macro
    assert [(c.kind, c.symbol, c.old_value, c.new_value) for c in found] == (
        [(ChangeKind.PUBLIC_MACRO_VALUE_CHANGED, "OPT_A", str(value), macro)]
        if expected
        else []
    )


@pytest.mark.parametrize(
    "enum",
    [
        EnumType("E", [EnumMember("OPT_A", 1)], is_scoped=True),
        EnumType("E", [EnumMember("OPT_A", 1)], qualified_name="ns::E"),
    ],
)
def test_an_enumerator_behind_a_scope_is_not_compared(enum: EnumType) -> None:
    assert not _macro_changes(_snapshot({}, enum), _snapshot({"OPT_A": "5"}, enum))


@pytest.mark.parametrize(
    ("before", "after", "new_enum", "change"),
    [
        ("?self", "5", 1, ("1", "5")),
        ("?self", "1", 1, None),
        ("?self", "?self", 7, None),  # the enum comparison reports the member
        (None, "?self", 7, None),
        ("1", "?self", 1, None),
        ("1", "?self", 7, ("1", "7")),
        ("?self", None, 1, None),
        ("?guard", "5", 1, None),
    ],
)
def test_a_macro_for_its_own_name_reads_as_the_enumerator(
    before: str | None,
    after: str | None,
    new_enum: int,
    change: tuple[str, str] | None,
) -> None:
    old, new = (
        _snapshot(
            {} if macro is None else {"OPT_A": macro},
            EnumType("", [EnumMember("OPT_A", value)]),
        )
        for macro, value in ((before, 1), (after, new_enum))
    )
    found = _macro_changes(old, new)
    assert [(c.old_value, c.new_value) for c in found] == ([change] if change else [])


def test_an_existing_macro_keeps_its_own_comparison() -> None:
    enum = EnumType("E", [EnumMember("OPT_A", 1)])
    old = _snapshot({"OPT_A": "5"}, enum)
    assert not _macro_changes(old, _snapshot({"OPT_A": "5"}, enum))


@pytest.mark.parametrize("unreadable", [(), ("old",), ("new",), ("old", "new")])
@pytest.mark.parametrize(
    ("before", "after", "own"),
    [
        ("4", "5", True),
        ("4", "4", False),
        ("4", None, True),
        ("4", "?", False),
        ("4", "?self", False),  # The new value is an enumerator's.
        ("?self", "5", False),  # The old value is an enumerator's.
    ],
)
def test_unreadable_declarations_hide_only_what_needs_an_enumerator(
    unreadable: tuple[str, ...], before: str, after: str | None, own: bool
) -> None:
    sides = {}
    for side, macro in (("old", before), ("new", after)):
        snap = _snapshot({} if macro is None else {"OPT_A": macro})
        if side in unreadable:
            snap.unreadable_sections = (("declarations", "newer section version"),)
        else:
            snap.declarations.enums.append(EnumType("", [EnumMember("OPT_A", 1)]))
        sides[side] = snap
    changes, results = registry.run_all(sides["old"], sides["new"])
    found = [c for c in changes if c.kind.value.startswith("public_macro_")]
    by_enumerator = {("4", "?self"), ("?self", "5")}
    assert bool(found) == (own or (not unreadable and (before, after) in by_enumerator))
    states = {r.name: r.not_evaluated for r in results}
    assert states["public_macro_enumerators"] == bool(unreadable)
    assert not states["public_macro_constants"]


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("before", "after"),
    [
        (_ENUM.format(1), _ENUM.format(1) + "\n#define OPT_A 5"),
        (_ENUM.format(1), _ENUM.format(1) + "\n#define OPT_A 1"),
        ("enum opt {A, OPT_A};", "enum opt {A, OPT_A};\n#define OPT_A 0"),
        (_ENUM.format(1), _ENUM.format(1) + "\n#define OPT_A OPT_A"),
    ],
    ids=["hidden", "equal", "named", "self"],
)
def test_cli_agrees_with_a_rebuilt_client(
    tmp_path: Path, backend: str, before: str, after: str
) -> None:
    if not shutil.which(backend) or not shutil.which("gcc"):
        pytest.skip("missing native frontend or compiler")
    config = ["--set", "compile.lang=c", "--set", f"compile.frontend={backend}"]
    works = {}
    for side, text in (("old", before), ("new", after)):
        root = tmp_path / side
        root.mkdir()
        (root / "api.h").write_text(f"{text}\nint api(int option);\n")
        (root / "api.c").write_text('#include "api.h"\nint api(int o){return o;}\n')
        subprocess.run(
            "gcc -O2 -g0 -s -shared -fPIC api.c -o libapi.so".split(),
            cwd=root,
            check=True,
        )
        works[side] = not subprocess.run(
            ["gcc", "-fsyntax-only", "-x", "c", "-"],
            cwd=root,
            input='#include "api.h"\n_Static_assert(OPT_A == 1, "");\n',
            text=True,
            capture_output=True,
        ).returncode
        subprocess.run(
            abicheck_command("dump", "libapi.so", "-H", "api.h", *config)
            + ["-o", "snapshot.json"],
            env=abicheck_env(),
            cwd=root,
            check=True,
            capture_output=True,
        )
    assert works["old"]
    old, new = tmp_path / "old", tmp_path / "new"
    routes = {
        "stored": [old / "snapshot.json", new / "snapshot.json"],
        "live": [old / "libapi.so", new / "libapi.so"]
        + ["-H", f"old={old / 'api.h'}", "-H", f"new={new / 'api.h'}", *config],
    }
    for name, operands in routes.items():
        path = tmp_path / f"{name}.json"
        code = subprocess.run(
            abicheck_command("compare", *operands, "-o", f"json={path}"),
            env=abicheck_env(),
            capture_output=True,
        ).returncode
        report = json.loads(path.read_text())
        kinds = [(c["kind"], c["symbol"]) for c in report["changes"]]
        if works["new"]:
            assert (report["verdict"], code, kinds) == ("NO_CHANGE", 0, [])
        else:
            assert (report["verdict"], code) == ("API_BREAK", 2)
            assert kinds == [("public_macro_value_changed", "OPT_A")]
