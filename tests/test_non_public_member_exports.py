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

"""An export that a header declares private or protected is not a lost export.

Oracle: the export tables, read with ``nm``. When both releases export the same
symbols and the new header still declares them, no finding may say that a
declaration lost its export, whatever the access of the member. The controls
remove the declaration or the export itself: those findings must stay.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.buildsource.source_abi import SourceAbiSurface, SourceAbiTu, SourceEntity
from abicheck.buildsource.source_diff import diff_source_abi
from abicheck.buildsource.source_link import link_source_abi, relink_surface_exports
from abicheck.cli import main

_LOST_MAPPING = {
    "source_decl_binary_symbol_mismatch",
    "source_to_binary_mapping_changed",
}
_RUN = "_ZN3lab4Calc3runEv"
_KEEP = "_ZN3lab4keepEv"


def _tu(public: list[str], hidden: list[str]) -> SourceAbiTu:
    return SourceAbiTu(
        tu_id="cu://calc.cc",
        functions=[
            SourceEntity(
                id=name,
                kind="function",
                qualified_name=name,
                mangled_name=name,
                visibility="public_header",
                api_relevant=True,
            )
            for name in public
        ],
        non_public_members=hidden,
        coverage={"functions": "complete", "variables": "complete"},
    )


def _lost(old: SourceAbiSurface, new: SourceAbiSurface) -> list[str]:
    return [
        c.symbol for c in diff_source_abi(old, new) if c.kind.value in _LOST_MAPPING
    ]


@pytest.mark.parametrize(
    ("hidden", "exports", "lost"),
    [
        pytest.param([_RUN], [_RUN, _KEEP], [], id="became-private"),
        pytest.param([], [_RUN, _KEEP], [_RUN], id="declaration-removed"),
    ],
)
@pytest.mark.parametrize("relink", [False, True], ids=["link", "relink"])
@pytest.mark.parametrize("stored", [False, True], ids=["live", "stored"])
def test_only_an_undeclared_export_is_reported(
    hidden: list[str], exports: list[str], lost: list[str], relink: bool, stored: bool
) -> None:
    def surface(tu: SourceAbiTu) -> SourceAbiSurface:
        if stored:
            tu = SourceAbiTu.from_dict(json.loads(json.dumps(tu.to_dict())))
        if not relink:
            out = link_source_abi([tu], exported_symbols=exports)
        else:
            bare = link_source_abi([tu])
            if stored:
                bare = SourceAbiSurface.from_dict(
                    json.loads(json.dumps(bare.to_dict()))
                )
            out = relink_surface_exports(bare, exports)
        return SourceAbiSurface.from_dict(out.to_dict()) if stored else out

    old, new = surface(_tu([_RUN, _KEEP], [])), surface(_tu([_KEEP], hidden))

    assert _lost(old, new) == lost
    assert new.unmatched["symbols_without_decl"] == lost
    assert new.coverage["unmatched_symbols"] == len(lost)


def test_every_clone_of_a_private_constructor_is_attributed() -> None:
    clones = ["_ZN3lab4CalcC1Ei", "_ZN3lab4CalcC2Ei"]
    surface = link_source_abi([_tu([], clones[:1])], exported_symbols=clones)

    assert surface.unmatched["symbols_without_decl"] == []


def test_a_public_declaration_wins_over_a_non_public_one() -> None:
    surface = link_source_abi(
        [_tu([_RUN], []), _tu([], [_RUN])], exported_symbols=[_RUN]
    )

    assert surface.mappings["source_decl_to_binary_symbol"] == {_RUN: _RUN}
    assert not surface.mappings["non_public_symbol_to_reason"]


# -- Compiled libraries through the CLI ---------------------------------------

#: Every kind of exported member, in one block whose access section changes.
_MEMBERS = """\
  explicit Calc(int seed);
  ~Calc();
  int method(int a);
  int const_method(int a) const;
  static int static_method(int a);
  virtual int virtual_method(int a);
  Calc& operator+=(int a);
  static int counter;
"""
_HEADER = """\
#pragma once
namespace lab {{
class Calc {{
 public:
  int stay(int a) const;
 {access}:
{members} private:
  int seed_;
}};
int keep();
}}
"""
_SOURCE = """\
#include "calc.h"
namespace lab {
int Calc::stay(int a) const { return a; }
Calc::Calc(int seed) : seed_(seed) {}
Calc::~Calc() {}
int Calc::method(int a) { return a + seed_; }
int Calc::const_method(int a) const { return a - seed_; }
int Calc::static_method(int a) { return a * 2; }
int Calc::virtual_method(int a) { return a * 3; }
Calc& Calc::operator+=(int a) { seed_ += a; return *this; }
int Calc::counter = 0;
int keep() { return 1; }
}
"""
_FRIEND_HEADER = """\
#pragma once
namespace lab {{
class Calc {{
 {access}:
  friend int peek(const Calc& c);
 private:
  int seed_ = 0;
}};
int keep();
}}
"""
_FRIEND_SOURCE = """\
#include "calc.h"
namespace lab {
int peek(const Calc& c) { return c.seed_; }
int keep() { return 1; }
}
"""

_needs_tools = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds an ELF .so"),
    pytest.mark.skipif(
        any(shutil.which(t) is None for t in ("g++", "castxml", "clang", "nm")),
        reason="needs g++, castxml, clang and nm",
    ),
]


def _side(root: Path, version: str, header: str, source: str) -> Path:
    side = root / version
    side.mkdir()
    (side / "calc.h").write_text(header, encoding="utf-8")
    (side / "calc.cc").write_text(source, encoding="utf-8")
    command = ["g++", "-shared", "-fPIC", f"-I{side}", str(side / "calc.cc")]
    subprocess.run([*command, "-o", str(side / "libcalc.so")], check=True)
    entry = {
        "directory": str(side),
        "arguments": ["g++", f"-I{side}", "-c", "calc.cc", "-o", "calc.o"],
        "file": str(side / "calc.cc"),
    }
    (side / "compile_commands.json").write_text(json.dumps([entry]), encoding="utf-8")
    return side


def _exports(side: Path) -> set[str]:
    out = subprocess.run(
        ["nm", "-D", "--defined-only", str(side / "libcalc.so")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {line.split()[-1] for line in out.splitlines()}


def _compare(old: Path, new: Path) -> dict:
    args = ["compare", str(old / "libcalc.so"), str(new / "libcalc.so")]
    for name, side in (("old", old), ("new", new)):
        args += ["--header", f"{name}={side / 'calc.h'}"]
        args += ["--sources", f"{name}={side}"]
        args += ["--build-info", f"{name}={side / 'compile_commands.json'}"]
    result = CliRunner().invoke(
        main, [*args, "--depth", "source", "-o", "json=report.json"]
    )
    assert result.exit_code in (0, 1, 2, 4), result.output
    return json.loads(Path("report.json").read_text(encoding="utf-8"))


def _replay_detail(report: dict) -> str:
    return next(
        row["detail"]
        for row in report["layer_coverage"]
        if row["layer"] == "L4_source_abi"
    )


@pytest.mark.parametrize("access", ["private", "protected"])
class TestCompiledLibrary:
    pytestmark = _needs_tools

    def test_narrowed_members_do_not_lose_their_exports(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, access: str
    ) -> None:
        monkeypatch.chdir(tmp_path)
        public = _HEADER.format(access="public", members=_MEMBERS)
        narrowed = _HEADER.format(access=access, members=_MEMBERS)
        old = _side(tmp_path, "v1", public, _SOURCE)
        new = _side(tmp_path, "v2", narrowed, _SOURCE)
        assert _exports(old) == _exports(new)

        report = _compare(old, new)

        kinds = [c["kind"] for c in report["changes"]]
        assert not _LOST_MAPPING & set(kinds), report["changes"]
        # The real break stays, once per narrowed member.
        assert report["verdict"] == "API_BREAK"
        narrowed_methods = {
            c["symbol"]
            for c in report["changes"]
            if c["kind"] == "method_access_changed"
        }
        assert "_ZN3lab4Calc6methodEi" in narrowed_methods
        assert "var_access_changed" in kinds
        assert ", 0 unmatched" in _replay_detail(report)

    def test_a_friend_is_not_hidden_by_the_section_it_is_written_in(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, access: str
    ) -> None:
        monkeypatch.chdir(tmp_path)
        old = _side(
            tmp_path, "v1", _FRIEND_HEADER.format(access="public"), _FRIEND_SOURCE
        )
        new = _side(
            tmp_path, "v2", _FRIEND_HEADER.format(access=access), _FRIEND_SOURCE
        )
        assert _exports(old) == _exports(new)

        report = _compare(old, new)

        assert not _LOST_MAPPING & {c["kind"] for c in report["changes"]}
        assert ", 0 unmatched" in _replay_detail(report)
