# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The exported-symbol denominator is the export table's, in every format.

A header parse models members nothing emits (implicit copy constructors,
implicit destructors), so counting ABI-visible declarations put "24 exported
symbols" on a library that exports 14 and inflated its compatibility
percentage. Oracles: ``nm -D`` on the compiled library, and entry lists the
test wrote itself.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.macho_metadata import MachoExport, MachoMetadata
from abicheck.model import AbiSnapshot, Function, Variable
from abicheck.model.export_read import ExportReadState
from abicheck.model.exported_symbol_count import exported_symbol_count
from abicheck.pe_metadata import PeExport, PeMetadata


def _declared(n: int) -> list[Function]:
    return [
        Function(name=f"f{i}", mangled=f"f{i}", return_type="int") for i in range(n)
    ]


def _snap(declared: int, **platform: object) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib",
        version="1",
        functions=_declared(declared),
        variables=[Variable(name="g", mangled="g", type="int")],
        **platform,  # type: ignore[arg-type]
    )


def _elf(*names: str, **kw: object) -> ElfMetadata:
    return ElfMetadata(
        machine="EM_X86_64",
        symbols=[ElfSymbol(name=n) for n in names],
        **kw,  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("declared", [0, 1, 7])
@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ({"elf": _elf("f0", "_ZTV1A", "undeclared")}, 3),
        # One symbol at two versions is one name.
        ({"elf": _elf("f0", "f0", "g")}, 2),
        ({"elf": _elf()}, None),
        (
            {
                "pe": PeMetadata(
                    machine="AMD64",
                    exports=[
                        PeExport(name="f0", ordinal=1),
                        PeExport(name="", ordinal=2),
                        PeExport(name="", ordinal=3),
                    ],
                )
            },
            3,
        ),
        (
            {
                "macho": MachoMetadata(
                    cpu_type="ARM64",
                    exports=[MachoExport(name="f0"), MachoExport(name="f1")],
                )
            },
            2,
        ),
    ],
)
def test_a_read_export_table_is_the_count_whatever_is_declared(
    declared: int, platform: dict[str, object], expected: int | None
) -> None:
    assert exported_symbol_count(_snap(declared, **platform)) == expected


@pytest.mark.parametrize(
    "platform",
    [
        {},
        {"elf": _elf("f0", export_read=ExportReadState.PARTIAL)},
        {"elf": _elf(export_read=ExportReadState.FAILED)},
    ],
)
@pytest.mark.parametrize("declared", [1, 5])
def test_without_a_complete_table_the_declarations_are_counted(
    declared: int, platform: dict[str, object]
) -> None:
    assert exported_symbol_count(_snap(declared, **platform)) == declared + 1


_HDR = """
#pragma once
namespace lab {{
struct Point {{ int x; int y; }};
class Shape {{ public: virtual ~Shape(); virtual double area() const; }};
int norm(const Point& p);
{extra}
}}
"""
_SRC = """
#include "api.h"
namespace lab {{
Shape::~Shape() {{}}
double Shape::area() const {{ return 0; }}
int norm(const Point& p) {{ return p.x; }}
{extra}
}}
"""


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="nm -D reads an ELF table")
def test_every_format_divides_by_the_dynamic_table(tmp_path: Path) -> None:
    gxx, nm = shutil.which("g++"), shutil.which("nm")
    if gxx is None or nm is None:
        pytest.skip("needs g++ and nm")
    args = ["compare"]
    for side, decl, body in (
        ("old", "int gone(int);", "int gone(int v) { return v; }"),
        ("new", "", ""),
    ):
        d = tmp_path / side
        d.mkdir()
        (d / "api.h").write_text(_HDR.format(extra=decl))
        (d / "lib.cpp").write_text(_SRC.format(extra=body))
        subprocess.run(
            [gxx, "-g", "-shared", "-fPIC", "lib.cpp", "-o", "lib.so"],
            cwd=d,
            check=True,
        )
        args += [str(d / "lib.so"), "-H", f"{side}={d / 'api.h'}"]
    exported = len(
        subprocess.run(
            [nm, "-D", "--defined-only", str(tmp_path / "old" / "lib.so")],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
    )
    out = {f: tmp_path / f"r.{f}" for f in ("json", "html")}
    CliRunner().invoke(
        main, [*args, *(a for f, p in out.items() for a in ("-o", f"{f}={p}"))]
    )
    summary = json.loads(out["json"].read_text(encoding="utf-8"))["summary"]
    html = out["html"].read_text(encoding="utf-8")

    assert summary["breaking"] == 1
    assert f"/ {exported} exported symbols" in html
    expected_pct = round((exported - 1) / exported * 100, 1)
    assert summary["binary_compatibility_pct"] == expected_pct
    assert re.search(rf"\b{re.escape(str(expected_pct))}\s*%", html)
