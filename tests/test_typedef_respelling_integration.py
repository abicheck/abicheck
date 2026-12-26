# SPDX-License-Identifier: Apache-2.0
"""A type written through a typedef is the same type, unless the alias differs."""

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
    pytest.mark.skipif(not sys.platform.startswith("linux"), reason="builds ELF"),
]

RECORD = "struct rec { int a; }; typedef struct rec rec_t%s; int use(%s *p);"
ALIGNED = " __attribute__((aligned(16)))"
USE = "int use(struct rec *p) { return p->a; }"
SCOPED = "namespace m { typedef void *handle; %s open(int k); }"
OPEN = "void *m::open(int) { return 0; }"

CASES = {
    "scoped-result": ("c++", SCOPED % "void *", SCOPED % "handle", OPEN, False),
    "other-result": (
        "c++",
        SCOPED % "void *",
        SCOPED % "char *",
        OPEN.replace("void", "char"),
        True,
    ),
    "pointee": ("c", RECORD % ("", "struct rec"), RECORD % ("", "rec_t"), USE, False),
    "aligned-pointee": (
        "c",
        RECORD % (ALIGNED, "struct rec"),
        RECORD % (ALIGNED, "rec_t"),
        USE,
        True,
    ),
}


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("case", CASES)
def test_a_respelled_type(tmp_path: Path, case: str, backend: str) -> None:
    lang, old, new, body, changed = CASES[case]
    compiler = {"c": "gcc", "c++": "g++"}[lang]
    if not all(map(shutil.which, (compiler, "clang", backend))):
        pytest.skip(f"requires {compiler}, clang and {backend}")
    operands: list[str] = []
    for side, text in (("old", old), ("new", new)):
        root = tmp_path / side
        root.mkdir()
        header, library = root / "api.h", root / "libapi.so"
        header.write_text(text + "\n")
        own = body if side == "new" or "char" not in body else OPEN
        subprocess.run(
            [compiler, "-shared", "-fPIC", "-x", lang, "-", "-o", str(library)],
            input=f'#include "{header}"\n{own}\n',
            text=True,
            check=True,
        )
        operands += [str(library), "--header", f"{side}={header}"]
    report = tmp_path / "report.json"
    settings = ("--set", f"compile.frontend={backend}", "--set", f"compile.lang={lang}")
    done = subprocess.run(
        abicheck_command("compare", *operands, *settings, "-o", f"json={report}"),
        capture_output=True,
        text=True,
        check=False,
    )
    result = json.loads(report.read_text())
    kinds = {change["kind"] for change in result["changes"]}
    if changed:
        assert done.returncode == 4, kinds
        assert kinds & {"func_params_changed", "func_return_changed"}
    else:
        assert (done.returncode, result["verdict"], kinds) == (0, "NO_CHANGE", set())
