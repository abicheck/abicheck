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

"""Two releases are compared in one language, whatever each header looks like.

The oracle is the same comparison with ``compile.lang: c++`` declared: a guess
that is right must not answer differently from the declaration it replaces.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("castxml", "g++", "gcc")),
        reason="needs castxml, g++ and gcc",
    ),
]

_PLAIN = (
    "struct S { int a; char b[3]; };\nenum E { A, B };\nunion U { int i; float f; };\n"
    "extern int level;\nstruct S *make(const struct S *, enum E, int (*)(void *));\n"
)
#: One release has no sign of C++, the other has.
_PAIRS = {
    "noexcept": (_PLAIN + "int stop(int);\n", _PLAIN + "int stop(int) noexcept;\n"),
    "class": (_PLAIN, _PLAIN + "class K { int z; };\n"),
    "constructor": (_PLAIN, _PLAIN.replace("b[3];", "b[3]; S(int); ~S();")),
    "destructor": (
        "struct S { int a; };\nint keep(struct S *);\n",
        "struct S { int a; ~S(); };\nint keep(struct S *);\n",
    ),
    "parameter": ("int keep(int);\n", "int keep(long);\nint two(int) noexcept;\n"),
}


def _library(root: Path, name: str, source: str, compiler: str = "g++") -> Path:
    suffix = ".c" if compiler == "gcc" else ".cc"
    (root / f"{name}{suffix}").write_text(source, encoding="utf-8")
    library = root / f"{name}.so"
    subprocess.run(
        [compiler, "-g", "-shared", "-fPIC", str(root / f"{name}{suffix}")]
        + ["-o", str(library)],
        check=True,
    )
    return library


def _run(root: Path, *args: str, env: dict[str, str] | None = None) -> None:
    result = CliRunner().invoke(main, list(args), env=env)
    assert result.exit_code in (0, 2, 4), result.output


def _compare(
    root: Path,
    old: str,
    new: str,
    lang: str | None,
    frontend: str,
    *libraries: Path,
    options: tuple[str, ...] = (),
) -> tuple[str, list[tuple[str, str]]]:
    sides = {}
    for side, text in (("old", old), ("new", new)):
        (root / side).mkdir(exist_ok=True)
        (root / side / "api.h").write_text(text, encoding="utf-8")
        sides[side] = root / side / "api.h"
    config = root / f"{lang}.yml"
    config.write_text(
        f"compile:\n  frontend: {frontend}\n" + (f"  lang: {lang}\n" if lang else ""),
        encoding="utf-8",
    )
    report = root / f"{lang}.json"
    _run(
        root,
        "compare",
        *map(str, libraries),
        *("-H", f"old={sides['old']}", "-H", f"new={sides['new']}"),
        *("--config", str(config), "-o", f"json={report}", *options),
    )
    return _findings(report)


def _findings(report: Path) -> tuple[str, list[tuple[str, str]]]:
    data = json.loads(report.read_text(encoding="utf-8"))
    return data["verdict"], sorted((c["kind"], c["symbol"]) for c in data["changes"])


@pytest.fixture
def unrelated(tmp_path: Path) -> Path:
    """A library that exports nothing the headers declare."""
    return _library(tmp_path, "unrelated", "int unrelated() { return 0; }\n")


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("reverse", [False, True], ids=["gains", "loses"])
@pytest.mark.parametrize("edit", sorted(_PAIRS))
def test_a_guessed_language_answers_as_the_declared_one(
    edit: str, reverse: bool, frontend: str, tmp_path: Path, unrelated: Path
) -> None:
    if shutil.which(frontend) is None:
        pytest.skip(f"needs {frontend}")
    old, new = reversed(_PAIRS[edit]) if reverse else _PAIRS[edit]
    guessed = _compare(tmp_path, old, new, None, frontend, unrelated, unrelated)
    declared = _compare(tmp_path, old, new, "c++", frontend, unrelated, unrelated)
    assert guessed == declared


def test_a_struct_that_stops_being_trivially_copyable_is_seen(
    tmp_path: Path, unrelated: Path
) -> None:
    old, new = _PAIRS["constructor"]
    verdict, findings = _compare(
        tmp_path, old, new, None, "castxml", unrelated, unrelated
    )
    assert verdict == "BREAKING"
    assert ("trivially_copyable_lost", "S") in findings


@pytest.mark.parametrize("header", ["int keep(int);\n", 'extern "C" int keep(int);\n'])
def test_a_library_that_exports_the_c_name_stays_c(header: str, tmp_path: Path) -> None:
    """The change of linkage is real: the plain name is gone from the library."""
    old = _library(tmp_path, "old", "int keep(int a) { return a; }\n", "gcc")
    new = _library(tmp_path, "new", "int keep(int a) noexcept { return a; }\n")
    verdict, findings = _compare(
        tmp_path, header, "int keep(int) noexcept;\n", None, "castxml", old, new
    )
    assert verdict == "BREAKING"
    assert ("func_language_linkage_changed", "keep") in findings


def test_headers_that_are_not_cxx_keep_their_declarations(
    tmp_path: Path, unrelated: Path
) -> None:
    verdict, findings = _compare(
        tmp_path,
        "struct o { int new; };\nint keep(struct o *);\n",
        "struct o { long long value; };\nint keep(struct o *) noexcept;\n",
        None,
        "castxml",
        unrelated,
        unrelated,
    )
    kinds = {kind for kind, _ in findings}
    assert verdict == "BREAKING"
    assert "type_size_changed" in kinds
    assert "func_language_linkage_changed" not in kinds


_ONLY_C = "#ifndef __cplusplus\n{}\n#endif\n"
#: What only C reads in the old release, the new one, and the finding.
_C_ONLY = {
    "typedef": (
        _ONLY_C.format("typedef int only_in_c;"),
        "typedef long only_in_c;\n",
        "typedef_base_changed",
    ),
    "field": (
        "struct S { int kept;\n" + _ONLY_C.format("int gone;") + "};\n",
        "struct S { int kept; };\n",
        "type_field_removed",
    ),
    "enumerator": (
        "enum E { KEPT,\n" + _ONLY_C.format("GONE,") + "};\n",
        "enum E { KEPT };\n",
        "enum_member_removed",
    ),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("what", sorted(_C_ONLY))
def test_a_declaration_only_c_sees_is_not_lost(
    what: str, frontend: str, tmp_path: Path, unrelated: Path
) -> None:
    if shutil.which(frontend) is None:
        pytest.skip(f"needs {frontend}")
    old, new, kind = _C_ONLY[what]
    old, new = old + "int stop(int);\n", new + "int stop(int) noexcept;\n"
    _, findings = _compare(tmp_path, old, new, None, frontend, unrelated, unrelated)
    assert kind in {found for found, _ in findings}


def test_a_header_only_c_rejects_is_read_the_second_time(
    tmp_path: Path, unrelated: Path
) -> None:
    """The second reading does not reuse the headers the first one excluded."""
    only_cxx = "#ifndef __cplusplus\n#error C++ only\n#endif\nint extra({});\n"
    args = []
    for side, api, extra in (("old", "", "int"), ("new", " noexcept", "long")):
        (tmp_path / side).mkdir()
        for name, text in (
            ("api.h", f"int stop(int){api};\n"),
            ("extra.h", only_cxx.format(extra)),
        ):
            (tmp_path / side / name).write_text(text, encoding="utf-8")
            args += ["-H", f"{side}={tmp_path / side / name}"]
    reports = {}
    for lang in ("", "  lang: c++\n"):
        config, report = tmp_path / "c.yml", tmp_path / "r.json"
        config.write_text("compile:\n  frontend: castxml\n" + lang, encoding="utf-8")
        _run(
            tmp_path,
            *("compare", str(unrelated), str(unrelated), *args),
            *("--config", str(config), "-o", f"json={report}"),
            env={"ABICHECK_PARALLEL_EXTRACTION": "0"},
        )
        reports[lang] = _findings(report)
    assert reports[""] == reports["  lang: c++\n"]
    assert any("extra" in symbol for _, symbol in reports[""][1])


def test_the_second_reading_is_isolated_like_the_first(
    tmp_path: Path, unrelated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.workflows import side_isolation

    if not side_isolation.isolation_supported():
        pytest.skip("side isolation needs Linux")
    pair = _PAIRS["constructor"]
    expected = _compare(tmp_path, *pair, "c++", "castxml", unrelated, unrelated)
    forked: list[int] = []
    real = side_isolation._run_children

    def spy(ctx: object, fns: list) -> list:
        forked.append(len(fns))
        return real(ctx, fns)

    monkeypatch.setattr(side_isolation, "_run_children", spy)
    low_memory = ("--performance-profile", "low-memory")
    guessed = _compare(
        tmp_path, *pair, None, "castxml", unrelated, unrelated, options=low_memory
    )
    assert guessed == expected
    # One child per side, and one more for the side read again.
    assert forked == [1, 1, 1]


@pytest.mark.parametrize("edit", ["noexcept", "class"])
@pytest.mark.parametrize("stored", ["both", "old"])
def test_a_snapshot_read_as_c_proves_no_linkage(
    edit: str, stored: str, tmp_path: Path, unrelated: Path
) -> None:
    """A stored snapshot cannot be read again; what it did not see is unknown."""
    snapshots = {}
    for side, text in zip(("old", "new"), _PAIRS[edit], strict=True):
        header = tmp_path / f"{side}.h"
        header.write_text(text, encoding="utf-8")
        snapshots[side] = tmp_path / f"{side}.json"
        _run(
            tmp_path,
            *("dump", str(unrelated), "-H", str(header), "-o", str(snapshots[side])),
        )
    report = tmp_path / "report.json"
    new = (
        [str(snapshots["new"])]
        if stored == "both"
        else [str(unrelated), "-H", f"new={tmp_path / 'new.h'}"]
    )
    _run(tmp_path, "compare", str(snapshots["old"]), *new, "-o", f"json={report}")
    verdict, findings = _findings(report)
    assert verdict != "BREAKING"
    assert not {"func_language_linkage_changed", "inline_function_removed"} & {
        kind for kind, _ in findings
    }
