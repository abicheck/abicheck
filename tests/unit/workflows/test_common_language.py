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

"""When a side guessed to be C is read again as C++, and which reading is kept."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from abicheck.errors import SnapshotError
from abicheck.extract.headers.toolchain import _resolve_force_cpp
from abicheck.extract.headers.undecided_language import undecided_headers_are_cxx
from abicheck.model import AbiSnapshot, Fact, Function, Visibility
from abicheck.workflows.artifact.execute import SideResolution
from abicheck.workflows.compare.common_language import resolve_in_common_language


def _side(mode: str | None, *names: str, exported: bool = False) -> SideResolution:
    functions = [
        Function(
            name=name,
            mangled=name,
            return_type="int",
            visibility=Visibility.PUBLIC,
            is_extern_c=mode == "c",
            binary_exported_fact=Fact.present(exported),
        )
        for name in names
    ]
    snapshot = AbiSnapshot(library="lib.so", version="1", functions=functions)
    snapshot.ast_toolchain = {"resolved_lang_mode": mode} if mode else {}
    return SideResolution(snapshot, (), None)


def _never() -> SideResolution:
    raise AssertionError("this side must not be read again")


def _fails() -> SideResolution:
    raise SnapshotError("not C++")


def test_the_c_side_is_read_again_whichever_side_it_is() -> None:
    c, cxx, again = _side("c", "f"), _side("c++", "f"), _side("c++", "f")
    assert resolve_in_common_language(c, cxx, lambda: again, _never) == (again, cxx)
    assert resolve_in_common_language(cxx, c, _never, lambda: again) == (cxx, again)


@pytest.mark.parametrize(
    "old, new",
    [("c", "c"), ("c++", "c++"), ("c", None), (None, "c++"), ("c", "heterogeneous")],
)
def test_nothing_is_read_again_without_a_c_side_beside_a_cxx_one(
    old: str | None, new: str | None
) -> None:
    sides = _side(old, "f"), _side(new, "f")
    assert resolve_in_common_language(*sides, _never, _never) == sides


def test_a_library_that_exports_the_c_name_is_c() -> None:
    sides = _side("c", "f", exported=True), _side("c++", "f")
    assert resolve_in_common_language(*sides, _never, _never) == sides


@pytest.mark.parametrize(
    "again",
    [None, _fails, lambda: _side("c++"), lambda: _side("c", "f")],
    ids=["stored", "not-cxx", "loses-a-declaration", "still-c"],
)
def test_the_first_reading_stays_when_there_is_no_better_one(
    again: Callable[[], SideResolution] | None,
) -> None:
    sides = _side("c", "f"), _side("c++", "f")
    assert resolve_in_common_language(*sides, again, _never) == sides


@pytest.mark.parametrize(
    "lang, options, expected",
    [(None, None, True), ("c", None, False), (None, "-std=c11", False)],
)
def test_only_an_undecided_header_changes_language(
    lang: str | None, options: str | None, expected: bool, tmp_path: Path
) -> None:
    header = tmp_path / "api.h"
    header.write_text("int f(int);\n", encoding="utf-8")
    assert not _resolve_force_cpp(lang, [header], options, ())
    with undecided_headers_are_cxx():
        assert _resolve_force_cpp(lang, [header], options, ()) is expected
    assert not _resolve_force_cpp(lang, [header], options, ())
