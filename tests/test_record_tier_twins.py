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

"""One record change seen by the header tier and the debug tier is one finding.

Both tiers emit ``FIELD_RENAMED`` and ``USED_RESERVED_FIELD``, one under the
bare leaf (``Config``) and one under the debug spelling (``lab::Config``), so
the same edit was reported twice. The oracle is the number of *edited records*
in the input, counted by the test from how it built the pair, never by a name
helper of the implementation. Distinct records that share a leaf name must keep
one finding each.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind
from abicheck.cli import main
from abicheck.dwarf_metadata import DwarfMetadata, FieldInfo, StructLayout
from abicheck.model import AbiSnapshot, RecordType, TypeField
from abicheck.model.identity import Namespace, entity_id_for_type


def _snap(
    version: str,
    records: dict[str, tuple[str, str]],
    alignment: int | None = None,
    debug: bool = True,
) -> AbiSnapshot:
    """A header + debug snapshot of ``{qualified name: (field, field)}``."""
    types = []
    structs = {}
    for qualified, fields in records.items():
        scope, _, leaf = qualified.rpartition("::")
        types.append(
            RecordType(
                name=leaf,
                qualified_name=qualified if scope else None,
                kind="struct",
                size_bits=64,
                alignment_bits=alignment,
                fields=[
                    TypeField(name=n, type="int", offset_bits=32 * i)
                    for i, n in enumerate(fields)
                ],
                entity_id=entity_id_for_type(
                    tuple(Namespace(p) for p in scope.split("::") if p), leaf
                ),
            )
        )
        structs[qualified] = StructLayout(
            name=qualified,
            byte_size=8,
            fields=[
                FieldInfo(name=n, type_name="int", byte_offset=4 * i, byte_size=4)
                for i, n in enumerate(fields)
            ],
        )
    return AbiSnapshot(
        library="lib.so",
        version=version,
        types=types,
        from_headers=True,
        dwarf=DwarfMetadata(has_dwarf=True, structs=structs) if debug else None,
    )


RENAME = (("a", "verbosity"), ("a", "log_level"), ChangeKind.FIELD_RENAMED)
RESERVED = (("a", "_reserved1"), ("a", "log_level"), ChangeKind.USED_RESERVED_FIELD)


@pytest.mark.parametrize("debug", [True, False])
@pytest.mark.parametrize("alignment", [None, 32])
@pytest.mark.parametrize(("before", "after", "kind"), [RENAME, RESERVED])
@pytest.mark.parametrize(
    ("edited", "untouched"),
    [
        (["Config"], []),
        (["lab::Config"], []),
        (["lab::inner::Config"], []),
        (["lab::Outer::Config"], ["lab::Outer"]),
        # A namesake that did not change must not absorb or multiply the edit.
        (["lab::Config"], ["other::Config"]),
        (["lab::Config"], ["Config"]),
        # Namesakes that all change are separate findings.
        (["lab::Config", "other::Config"], []),
        (["Config", "lab::Config"], []),
        (["a::Config", "b::Config", "a::b::Config"], ["c::Config"]),
    ],
)
def test_one_finding_per_edited_record(
    before: tuple[str, str],
    after: tuple[str, str],
    kind: ChangeKind,
    edited: list[str],
    untouched: list[str],
    alignment: int | None,
    debug: bool,
) -> None:
    old = _snap("1", dict.fromkeys(edited + untouched, before), alignment, debug)
    records = {**dict.fromkeys(edited, after), **dict.fromkeys(untouched, before)}
    new = _snap("2", records, alignment, debug)
    found = [
        c
        for c in compare(old, new, scope_to_public_surface=False).changes
        if c.kind is kind
    ]
    assert len(found) == len(edited), [(c.symbol, c.entity_id) for c in found]


def test_two_different_renames_in_one_record_stay_two() -> None:
    old = _snap("1", {"lab::Config": ("a", "b")})
    new = _snap("2", {"lab::Config": ("x", "y")})
    found = {
        (c.old_value, c.new_value)
        for c in compare(old, new, scope_to_public_surface=False).changes
        if c.kind is ChangeKind.FIELD_RENAMED
    }
    assert found == {("a", "x"), ("b", "y")}


_SRC = """
#include "api.h"
int use_a(const lab::Config& c) {{ return c.timeout; }}
int use_b(const other::Config& c) {{ return c.timeout; }}
"""
_HDR = """
#pragma once
namespace lab {{ struct Config {{ int timeout; int {a}; }}; }}
namespace other {{ struct Config {{ int timeout; int {b}; }}; }}
int use_a(const lab::Config& c);
int use_b(const other::Config& c);
"""


@pytest.mark.integration
@pytest.mark.parametrize(
    ("new_a", "new_b", "expected"),
    [("log_level", "verbosity", 1), ("log_level", "log_level", 2)],
)
def test_compiled_library_with_headers_and_debug_info(
    tmp_path: Path, new_a: str, new_b: str, expected: int
) -> None:
    gxx = shutil.which("g++")
    if gxx is None:
        pytest.skip("needs g++")
    args = ["compare"]
    for side, a, b in (("old", "verbosity", "verbosity"), ("new", new_a, new_b)):
        d = tmp_path / side
        d.mkdir()
        (d / "api.h").write_text(_HDR.format(a=a, b=b))
        (d / "lib.cpp").write_text(_SRC.format())
        subprocess.run(
            [gxx, "-g", "-shared", "-fPIC", "lib.cpp", "-o", "lib.so"],
            cwd=d,
            check=True,
        )
        args.append(str(d / "lib.so"))
        args += ["-H", f"{side}={d / 'api.h'}"]
    report = tmp_path / "r.json"
    CliRunner().invoke(main, [*args, "-o", f"json={report}"])
    data = json.loads(report.read_text())
    renames = [c for c in data["changes"] if c["kind"] == "field_renamed"]
    assert len(renames) == expected
    assert data["summary"]["source_breaks"] == expected
