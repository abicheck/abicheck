# SPDX-License-Identifier: Apache-2.0
"""Generate header-only releases with a macro backed by an unnamed union."""

from pathlib import Path

from abiforge.run.single_factors import run

_HEADER = """\
/** Storage of the public wildcard representation. */
static const union {
    unsigned bits;
    TYPE value;
    double reserve;
} wildcard_rep = {0x7fc000d0u};
#define WILDCARD (wildcard_rep.value)
"""


def build(
    work: Path, *, language: str, retyped: bool
) -> tuple[tuple[Path, Path], tuple[int, int]]:
    standard, assertion, compiler = (
        ("c11", "_Static_assert", "gcc")
        if language == "c"
        else ("c++17", "static_assert", "g++")
    )
    headers = []
    exits = []
    for side, spelling in (("old", "float"), ("new", "double" if retyped else "float")):
        directory = work / side
        directory.mkdir()
        header = directory / "api.h"
        declarations = _HEADER.replace("TYPE", spelling)
        header.write_text(declarations if side == "old" else "\n\n" + declarations)
        client = run(
            [
                compiler,
                f"-std={standard}",
                "-pedantic-errors",
                "-x",
                language,
                "-fsyntax-only",
                "-",
            ],
            directory,
            f'#include "api.h"\n{assertion}(sizeof(WILDCARD) == sizeof(float), "wildcard");',
            check=False,
        )
        headers.append(header)
        exits.append(client.returncode)
    return (headers[0], headers[1]), (exits[0], exits[1])
