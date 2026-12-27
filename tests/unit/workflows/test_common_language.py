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
from contextlib import nullcontext
from pathlib import Path

import pytest

from abicheck.errors import SnapshotError
from abicheck.extract.headers import manifest
from abicheck.extract.headers.toolchain import _resolve_force_cpp
from abicheck.extract.headers.undecided_language import (
    undecided_header_is_cxx,
    undecided_headers_are_cxx,
)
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


def _with(side: SideResolution, field: str, *names: str) -> SideResolution:
    setattr(side.snapshot.declarations, field, dict.fromkeys(names, "int"))
    return side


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


@pytest.mark.parametrize("shared", [True, False])
def test_an_exported_c_name_is_read_again_beside_its_extern_c(shared: bool) -> None:
    """The other release offers the same C function to C++ callers."""
    c, cxx, again = _side("c", "f", exported=True), _side("c++", "f"), _side("c++", "f")
    offered = cxx.snapshot.declarations.functions[0]
    offered.name = "f" if shared else "g"
    offered.declared_extern_c = True
    expected = (again, cxx) if shared else (c, cxx)
    assert resolve_in_common_language(c, cxx, lambda: again, _never) == expected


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


@pytest.mark.parametrize("field", ["typedefs", "constants"])
def test_a_reading_that_loses_a_typedef_or_a_constant_is_not_kept(field: str) -> None:
    old, new = _with(_side("c", "f"), field, "a", "b"), _side("c++", "f")
    fewer = _with(_side("c++", "f"), field, "a")
    more = _with(_side("c++", "f"), field, "a", "b", "wider")
    assert resolve_in_common_language(old, new, lambda: fewer, _never) == (old, new)
    assert resolve_in_common_language(old, new, lambda: more, _never) == (more, new)


@pytest.mark.parametrize("jobs", [1, 3], ids=["serial", "pool"])
@pytest.mark.parametrize("cxx", [True, False])
def test_every_translation_unit_is_read_in_the_callers_language(
    cxx: bool, jobs: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pool worker and the serial path resolve undecided headers alike."""
    monkeypatch.setattr(manifest, "_tu_jobs", lambda count: jobs)
    monkeypatch.setattr(
        manifest, "run_tu_fragment", lambda tu, **kw: (tu, undecided_header_is_cxx())
    )
    with undecided_headers_are_cxx() if cxx else nullcontext():
        read = manifest._run_tu_fragments(
            ("a", "b", "c"),
            header_ast_parser=None,
            backend="auto",
            compiler="c++",
            gcc_path=None,
            gcc_prefix=None,
            gcc_options=None,
            gcc_option_tokens=(),
            sysroot=None,
            nostdinc=False,
            lang=None,
            exported_dynamic=set(),
            exported_static=set(),
            public_header_paths=[],
            public_dir_paths=[],
            extra_hash_dirs=(),
        )
    assert read == [("a", cxx), ("b", cxx), ("c", cxx)]
