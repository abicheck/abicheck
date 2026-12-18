# SPDX-License-Identifier: Apache-2.0
"""Cross-check the Lean path Outer.rows[i].value against a native compiler."""

from __future__ import annotations

import csv
import hashlib
import io
import subprocess
import tempfile
from pathlib import Path
from typing import TypedDict

from abiforge.model.array_address import ADDRESS

FIXTURE = Path(__file__).resolve().parents[2] / "formal/fixtures/recursive_layout.csv"
COLUMNS = ("alignment", "count", "index", "size", "align", "offset", "extent")


def cases(data: bytes) -> list[tuple[int, ...]]:
    reader = csv.reader(io.StringIO(data.decode("utf-8")))
    if next(reader, []) != list(COLUMNS):
        raise ValueError("unexpected Lean layout header")
    rows = [tuple(map(int, row)) for row in reader]
    keys = set()
    for a, n, i, size, align, offset, extent in rows:
        if a not in (4, 8, 16, 32) or not 0 <= i < n <= 4097:
            raise ValueError("unsupported layout or index outside array")
        if not (align > 0 and 0 <= offset < offset + extent <= size):
            raise ValueError("invalid member extent")
        if (a, n, i) in keys:
            raise ValueError("duplicate layout input")
        keys.add((a, n, i))
    if not rows:
        raise ValueError("empty layout export")
    return rows


def _source(rows: list[tuple[int, ...]], standard: str) -> str:
    # Only the input columns determine declarations. Each block has fresh tags.
    spec, query = {"c17": ("_Alignas", "_Alignof"), "c++17": ("alignas", "alignof")}[
        standard
    ]
    blocks = []
    for a, n, i, *_ in rows:
        blocks.append(f"""
    {{
        struct Inner {{ unsigned char tag; {spec}({a}) unsigned int value; unsigned char tail; }};
        struct Outer {{ unsigned char tag; struct Inner rows[{n}]; unsigned char tail; }};
        printf("%zu %zu %zu %zu\\n", sizeof(struct Outer), {query}(struct Outer),
               offsetof(struct Outer, rows[{i}].value), sizeof(unsigned int));
    }}""")
    return (
        "#include <stddef.h>\n#include <stdio.h>\nint main(void) {"
        + "".join(blocks)
        + "\n}\n"
    )


class Comparison(TypedDict):
    case: dict[str, int]
    measured: dict[str, int]
    matches: bool


class Measurement(TypedDict):
    operation: str
    subject: str
    flags: list[str]
    fixture_sha256: str
    comparisons: list[Comparison]


def measure(compiler: str, standard: str, fixture: Path = FIXTURE) -> Measurement:
    """Use compiler constants without allocating or dereferencing a large record."""
    data = fixture.read_bytes()
    rows = cases(data)
    language = "c" if standard == "c17" else "c++"
    flags = [f"-std={standard}", "-x", language, "-pedantic-errors"]
    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp) / "probe"
        subprocess.run(
            [compiler, *flags, "-", "-o", str(probe)],
            input=_source(rows, standard),
            text=True,
            check=True,
            timeout=60,
        )
        output = subprocess.check_output([probe], text=True, timeout=10)
    comparisons: list[Comparison] = []
    for row, line in zip(rows, output.splitlines(), strict=True):
        actual = tuple(map(int, line.split()))
        comparisons.append(
            {
                "case": dict(zip(COLUMNS, row, strict=True)),
                "measured": dict(zip(COLUMNS[3:], actual, strict=True)),
                "matches": actual == row[3:],
            }
        )
    return {
        "operation": ADDRESS.operation,
        "subject": "Outer.rows[i].value",
        "flags": flags,
        "fixture_sha256": hashlib.sha256(data).hexdigest(),
        "comparisons": comparisons,
    }
