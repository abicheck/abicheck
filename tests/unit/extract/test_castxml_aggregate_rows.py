# SPDX-License-Identifier: Apache-2.0
"""CastXML's own answer to "is this class an aggregate", against the compiler."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree

import pytest

from abicheck.extract.headers.castxml.aggregate_rows import castxml_aggregate_rows
from abicheck.model import source_name_table as keys

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (shutil.which("castxml") and shutil.which("g++")),
        reason="needs castxml and g++",
    ),
]

#: name -> definition. No template, base or inline function: such a header
#: asks for the clang join, which then answers instead.
CLASSES = {
    "Plain": "struct Plain { int a; char b; };",
    "Bits": "struct Bits { unsigned a : 2; unsigned : 3; unsigned b : 1; };",
    "Nested": "struct Nested { struct In { int z; } in; static int s; };",
    "Anonymous": "struct Anonymous { union { int a; float b; }; int c; };",
    "Choice": "union Choice { int a; float b; };",
    "Public": "class Public { public: int a; };",
    "Private": "class Private { int a; };",
    "Mixed": "struct Mixed { int a; private: int b; };",
    "Virtual": "struct Virtual { int a; virtual void f(); };",
    "Constructed": "struct Constructed { int a; Constructed(const char *); };",
}


def test_the_rows_agree_with_the_compiler(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    header.write_text(
        "namespace n {\n" + "\n".join(CLASSES.values()) + "\nstruct Fwd;\n}\n"
    )
    probe = tmp_path / "probe.cpp"
    probe.write_text(
        '#include <cstdio>\n#include <type_traits>\n#include "api.h"\nint main() {\n'
        + "".join(
            f'std::printf("%s %d\\n", "{name}", std::is_aggregate_v<n::{name}>);\n'
            for name in CLASSES
        )
        + "}\n"
    )
    subprocess.run(
        ["g++", "-std=c++17", str(probe), "-o", str(tmp_path / "probe")], check=True
    )
    answer = subprocess.run(
        [str(tmp_path / "probe")], capture_output=True, text=True, check=True
    ).stdout
    aggregates = {
        name for name, yes in map(str.split, answer.splitlines()) if yes == "1"
    }
    assert {"Plain", "Choice", "Public"} <= aggregates

    subprocess.run(
        ["castxml", "--castxml-output=1", "-x", "c++", "-std=c++17"]
        + [str(header), "-o", str(tmp_path / "out.xml")],
        check=True,
    )
    root = ElementTree.parse(tmp_path / "out.xml").getroot()
    ids = {el.get("id") for el in root.iter("File") if el.get("name") == str(header)}
    rows = {
        key.removeprefix(f"{keys.AGGREGATE}n::"): json.loads(value)
        for key, value, file in castxml_aggregate_rows(root, ids)
        if file == str(header)
    }

    assert {name for name, row in rows.items() if "members" in row} == (
        aggregates | {"Nested::In"}
    )
    assert rows["Constructed"] == {"constructors": True}
    assert rows["Bits"] == {"members": ["a", "b"]}
    assert rows["Choice"] == {"members": ["a"]}
    assert "Virtual" not in rows and "Fwd" not in rows
    assert castxml_aggregate_rows(root, set()) == []
