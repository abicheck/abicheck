# SPDX-License-Identifier: Apache-2.0
"""A compiler option that gives plain ``char`` another sign, seen through an alias.

An alias of ``char`` names the same type as ``char`` itself, so the report must be
the one the same header gives without the alias. That report is the oracle: C
interfaces get ``char_signedness_changed`` and no other finding.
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
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
    pytest.mark.skipif(not shutil.which("gcc"), reason="requires GCC"),
]

_SLOTS = {
    "parameter": "int f({T} v);",
    "result": "{T} f(void);",
    "both": "{T} f({T} v);",
    "const result": "const {T} f(void);",
}
_ALIASES = {
    "one": "typedef char Alias;",
    "chain": "typedef char Byte; typedef Byte Alias;",
}


def _report(
    root: Path, header: str, backend: str, cxx: bool
) -> tuple[str, list[tuple[str, str]]]:
    root.mkdir()
    api = root / "api.h"
    api.write_text(header + "\n")
    body = header.rpartition(";")[0] + " { return 0; }\n"
    language = "c++" if cxx else "c"
    sides = []
    for name, options in (("old", ["-fsigned-char"]), ("new", ["-funsigned-char"])):
        library, stored = root / f"lib{name}.so", root / f"{name}.json"
        subprocess.run(
            ["gcc", *options, "-shared", "-fPIC", "-s", "-x", language, "-"]
            + ["-o", library],
            input=body,
            text=True,
            check=True,
        )
        settings = [
            f"compile.frontend={backend}",
            f"compile.options={options[0]}",
            f"compile.lang={language}",
        ]
        subprocess.run(
            abicheck_command(
                "dump", library, "-H", api, "-o", stored,
                *(part for setting in settings for part in ("--set", setting)),
            ),
            check=True,
            capture_output=True,
        )  # fmt: skip
        sides.append(stored)
    out = root / "report.json"
    subprocess.run(
        abicheck_command("compare", *sides, "-o", f"json={out}"), capture_output=True
    )
    report = json.loads(out.read_text())
    return report["verdict"], sorted(
        (change["kind"], change["symbol"]) for change in report["changes"]
    )


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("cxx", [False, True], ids=["c", "c++"])
@pytest.mark.parametrize("slot", _SLOTS)
def test_an_alias_of_char_is_reported_as_char(
    tmp_path: Path, slot: str, cxx: bool, backend: str
) -> None:
    if not shutil.which(backend):
        pytest.skip(f"requires {backend}")
    direct = _report(tmp_path / "direct", _SLOTS[slot].format(T="char"), backend, cxx)
    if not cxx:
        assert direct == (
            "COMPATIBLE_WITH_RISK",
            [("char_signedness_changed", "<char>")],
        )
    for name, prelude in _ALIASES.items():
        header = prelude + " " + _SLOTS[slot].format(T="Alias")
        assert _report(tmp_path / name, header, backend, cxx) == direct


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_an_alias_that_got_another_char_type_is_a_break(
    tmp_path: Path, backend: str
) -> None:
    """The control: the header reads the option and points the alias at another type."""
    if not shutil.which(backend):
        pytest.skip(f"requires {backend}")
    header = (
        "#ifdef __CHAR_UNSIGNED__\ntypedef unsigned char Alias;\n#else\n"
        "typedef signed char Alias;\n#endif\nint f(Alias v);"
    )
    verdict, _ = _report(tmp_path / "moved", header, backend, False)
    assert verdict == "BREAKING"
