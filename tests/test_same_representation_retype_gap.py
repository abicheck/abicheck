# SPDX-License-Identifier: Apache-2.0
"""Known gap: a retype within one representation is a risk, a client says more."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command
from tests._integration_platform import LINUX_ONLY

#: The library's declaration, and a client that must name its type.
_SLOTS = {
    "constant": ("constexpr {T} k = 4;", "const long *p = &k;"),
    "method": ("struct C {{ {T} f() {{ return 1; }} }};", "long (C::*p)() = &C::f;"),
}


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.known_gap_canary
@pytest.mark.parametrize("slot", sorted(_SLOTS))
def test_a_source_that_names_the_type_breaks_and_the_report_says_risk(
    tmp_path: Path, slot: str
) -> None:
    if not shutil.which("g++") or not shutil.which("castxml"):
        pytest.skip("needs g++ and castxml")
    declaration, use = _SLOTS[slot]
    compiles = {}
    for side, spelled in (("old", "long"), ("new", "long long")):
        root = tmp_path / side
        root.mkdir()
        header = declaration.format(T=spelled)
        (root / "api.hpp").write_text(f"{header}\nint anchor();\n")
        (root / "api.cpp").write_text(
            '#include "api.hpp"\nint anchor() { return 1; }\n'
        )
        build = ["g++", "-shared", "-fPIC", "-Wl,-soname,liba.so", "api.cpp"]
        subprocess.run([*build, "-o", "liba.so"], cwd=root, check=True)
        client = f'#include "api.hpp"\n{use}\n'
        check = ["g++", "-fsyntax-only", f"-I{root}", "-xc++", "-"]
        compiles[side] = not subprocess.run(
            check, input=client, text=True, capture_output=True
        ).returncode
    assert compiles == {"old": True, "new": False}
    argv = ["compare", str(tmp_path / "old/liba.so"), str(tmp_path / "new/liba.so")]
    for side in ("old", "new"):
        argv += ["--header", f"{side}={tmp_path / side / 'api.hpp'}"]
    report = tmp_path / "report.json"
    argv += ["--set", "compile.frontend=castxml", "-o", f"json={report}"]
    done = subprocess.run(abicheck_command(*argv), capture_output=True, text=True)
    assert report.exists(), done.stdout + done.stderr
    found = json.loads(report.read_text())
    assert found["verdict"] == "COMPATIBLE_WITH_RISK"
    assert "abi_equivalent_type_changed" in {c["kind"] for c in found["changes"]}
