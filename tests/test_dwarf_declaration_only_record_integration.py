"""A record one side only declares in DWARF is neither added nor removed.

GCC emits only a declaration DIE for a class with a virtual base and no key
function in a TU that never constructs it. When the other library carries the
definition, the layouts cannot be compared: no type appeared or vanished, and
the run says what it did not compare.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed"),
    # The gap is in the ELF/DWARF path; g++ on Windows builds a PE image.
    pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="Linux ELF/DWARF only"
    ),
]

OLD = "struct LB2 { int k; };\nstruct LD2 : virtual LB2 { int d; };\nint ld2_use(LD2* p) { return p->d; }\n"
NEW = "struct LB2 { int k; };\nstruct LD2 : LB2 { int d; };\nint ld2_use(LD2* p) { return p->d; }\n"


def _build(tmp: Path, name: str, src: str) -> Path:
    cpp = tmp / f"{name}.cpp"
    cpp.write_text(src)
    out = tmp / f"lib{name}.so"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O0",
            "-g",
            "-shared",
            "-fPIC",
            str(cpp),
            "-o",
            str(out),
        ],
        check=True,
        capture_output=True,
    )
    return out


@pytest.mark.parametrize("reverse", [False, True])
def test_a_one_sided_definition_is_undecided(tmp_path: Path, reverse: bool) -> None:
    sources = [("declares", OLD), ("defines", NEW)]
    old, new = (
        _build(tmp_path, name, text)
        for name, text in (reversed(sources) if reverse else sources)
    )
    report = tmp_path / "r.json"
    subprocess.run(
        abicheck_command("compare", str(old), str(new), "-o", f"json={report}"),
        check=False,
        capture_output=True,
        timeout=600,
    )
    data = json.loads(report.read_text())
    assert [c["kind"] for c in data["changes"] if c["symbol"] != "DT_SONAME"] == []
    assurance = data["analysis_assurance"]
    assert assurance["status"] == "partial"
    assert "only declares LD2" in json.dumps(assurance)
