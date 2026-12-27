# SPDX-License-Identifier: Apache-2.0
"""A typedef respelled in a header reads the same at ``--depth binary``,
whichever evidence the stored snapshot has beside its debug information."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="DWARF in ELF"),
]

#: case -> (declarations before, after, whether the type is another one).
_CASES = {
    "result": ("{0} make(void);", "unsigned make(void);", False),
    "parameter": ("int take({0} *v);", "int take(unsigned *v);", False),
    "through_two": ("typedef {0} key_t2; key_t2 make(void);", "unsigned make(void);", False),
    "variable": ("extern {0} count;", "extern unsigned count;", False),
    "another_type": ("{0} make(void);", "unsigned long make(void);", True),
}  # fmt: skip
_BODIES = {
    "make": "{type} make(void) {{ return 0; }}",
    "take": "int take({type} *v) {{ return (int)*v; }}",
    "count": "{type} count = 3;",
}


def _abicheck(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*abicheck_command(), *map(str, args)],
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )


def _stored(
    tmp_path: Path, case: str, compiler: str
) -> tuple[dict[str, dict[str, Path]], bool]:
    if not shutil.which(compiler):
        pytest.skip(f"{compiler} not found")
    before, after, differs = _CASES[case]
    name = next(n for n in _BODIES if n in after)
    stored: dict[str, dict[str, Path]] = {}
    for side, text in (("old", before.format("id_type")), ("new", after)):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.h"
        header.write_text(f"typedef unsigned id_type;\n{text}\n")
        spelled = {"old": "id_type", "new": "unsigned"}[side]
        if case == "through_two" and side == "old":
            spelled = "key_t2"
        if differs and side == "new":
            spelled = "unsigned long"
        body = _BODIES[name].format(type=spelled)
        (root / "api.c").write_text(f'#include "api.h"\n{body}\n')
        library = root / "libapi.so"
        command = [compiler, "-g", "-shared", "-fPIC", str(root / "api.c")]
        subprocess.run([*command, "-o", str(library)], check=True)
        stored[side] = {}
        for mode, more in (
            ("binary", ["--depth", "binary"]),
            ("headers", ["-H", header, "--set", "compile.lang=c"]),
        ):
            out = root / f"{mode}.json"
            done = _abicheck("dump", library, *more, "-o", out)
            assert done.returncode == 0, done.stderr
            stored[side][mode] = out
    return stored, differs


@pytest.mark.parametrize("compiler", ["gcc", "clang"])
@pytest.mark.parametrize("case", sorted(_CASES))
def test_a_respelled_typedef_is_the_same_type_at_binary_depth(
    tmp_path: Path, case: str, compiler: str
) -> None:
    stored, differs = _stored(tmp_path, case, compiler)
    answer = _answers(stored, "headers", "headers")
    assert answer[0] == ("BREAKING" if differs else "NO_CHANGE"), answer


def test_a_pointer_to_a_respelled_typedef_from_debug_info(
    tmp_path: Path,
) -> None:
    """The same two libraries, dumped without their headers."""
    stored, _ = _stored(tmp_path, "parameter", "gcc")
    verdict, kinds = _answers(stored, "binary", "binary")
    # The typedef itself is gone from the new debug information.
    assert (verdict, kinds) == ("COMPATIBLE_WITH_RISK", {"typedef_removed"})


def _answers(
    stored: dict[str, dict[str, Path]], old: str, new: str
) -> tuple[str, set[str]]:
    done = _abicheck(
        "compare", stored["old"][old], stored["new"][new],
        "--depth", "binary", "-o", "json=-",
    )  # fmt: skip
    assert done.stdout.startswith("{"), done.stderr
    report = json.loads(done.stdout)
    return report["verdict"], {c["kind"] for c in report["changes"]}
