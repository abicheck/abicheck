# SPDX-License-Identifier: Apache-2.0
"""``one::T *`` against ``two::T *`` is a change even when both read ``T *``."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.compare.type_identity_changes import identity_change
from abicheck.model import Fact
from tests._abicheck_subprocess import abicheck_command, abicheck_env


def _ids(*names: str) -> Fact[tuple[str, ...]]:
    return Fact.present(names)


@pytest.mark.parametrize(
    ("old", "new", "before", "after", "expected"),
    [
        ("T *", "T *", "one::T", "two::T", ("one::T *", "two::T *")),
        ("const T &", "const T &", "T", "n::T", ("const T &", "const n::T &")),
        ("T *", "T *", "one::T", "one::T", None),
        # Another leaf, or another spelling: the spelling detectors report it.
        ("T *", "T *", "one::T", "one::U", None),
        ("T *", "T **", "one::T", "two::T", None),
        # Spelled through an alias, which is its own entity.
        ("alias_t", "alias_t", "one::T", "two::T", None),
        # One argument list in two notations.
        ("B<int> *", "B<int> *", "n::B<int>", "n::B<int >", None),
        ("B<A<int>> *", "B<A<int>> *", "B<A<int> >", "B<A<int>>", None),
        ("B<unsigned> *", "B<unsigned> *", "B<unsigned>", "B<unsigned int>", None),
    ],
)
def test_identity_change(
    old: str, new: str, before: str, after: str, expected: tuple[str, str] | None
) -> None:
    assert identity_change(old, new, _ids(before), _ids(after)) == expected


@pytest.mark.parametrize(
    "unknown", [None, Fact.not_collected(), Fact.present(()), Fact.present(("a", "b"))]
)
def test_an_unknown_identity_states_nothing(unknown) -> None:
    known = _ids("one::T")
    assert identity_change("T *", "T *", known, unknown) is None
    assert identity_change("T *", "T *", unknown, known) is None


_ENUMS = "namespace one { enum class E { a }; } namespace two { enum class E { b }; }"


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("g++") is None, reason="builds ELF with g++"
)
@pytest.mark.parametrize("headers", [False, True], ids=["dwarf", "headers"])
@pytest.mark.parametrize("slot", ["{ns}::E a", "{ns}::E *a", "int n, const {ns}::E &a"])
def test_an_enum_parameter_of_another_namespace_is_reported_once(
    tmp_path: Path, slot: str, headers: bool
) -> None:
    """From debug info alone and from headers, whichever detector sees it."""
    command = abicheck_command("compare")
    for side, ns in (("old", "one"), ("new", "two")):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.h"
        header.write_text(f'{_ENUMS}\nextern "C" void take({slot.format(ns=ns)});\n')
        (root / "a.cpp").write_text(
            f'#include "api.h"\nvoid take({slot.format(ns=ns)}) {{}}\n'
        )
        subprocess.run(
            ["g++", "-g", "-shared", "-fPIC", "a.cpp", "-o", "liba.so"],
            cwd=root,
            check=True,
        )
        command.append(str(root / "liba.so"))
        if headers:
            command += ["--header", f"{side}={header}"]
    report = tmp_path / "report.json"
    done = subprocess.run(
        [*command, "-o", f"json={report}"], env=abicheck_env(), check=False
    )
    assert done.returncode == 4
    changes = json.loads(report.read_text())["changes"]
    assert [c["kind"] for c in changes if c["symbol"] == "take"] == [
        "func_params_changed"
    ]
