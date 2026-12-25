# SPDX-License-Identifier: Apache-2.0
"""What a rebuild uses of the standard library is not the library's own surface.

Bug class ``scoping.dependency_usage_read_as_declaration``. The oracle for
"nothing broke" is an old client: compiled against the old header and run
against the new library, it prints what it printed before. Each compatible
edit has a sibling that does break, and both go through the CLI.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures"),
    pytest.mark.skipif(
        not (shutil.which("g++") and shutil.which("clang++")),
        reason="needs g++/clang++",
    ),
]

FRONTENDS = ("castxml", "clang")
_BREAKS = {"API_BREAK", "BREAKING"}


class Edit(NamedTuple):
    old: str
    new: str
    old_body: str
    new_body: str
    client: str
    breaks: bool
    #: Kinds that must (True) or must not (False) be reported.
    kinds: dict[str, bool]


_FIXED = "#include <cstdint>\n"
_STD = "#include <optional>\n#include <string>\n#include <vector>\n"
_COUNT = "int count(int v) { return v + 1; }\n"
_CALL = 'std::printf("%d", count(4));'

_EDITS = {
    "last_use_of_a_system_typedef": Edit(
        _FIXED + "int count(int);\ninline uint16_t low(int v) { return v; }",
        _FIXED + "int count(int);\ninline unsigned short low(int v) { return v; }",
        _COUNT,
        _COUNT,
        _CALL,
        False,
        {"typedef_removed": False},
    ),
    "own_typedef_dropped": Edit(
        _FIXED + "int count(int);\ntypedef uint16_t word;",
        _FIXED + "int count(int);",
        _COUNT,
        _COUNT,
        _CALL,
        True,
        {"typedef_removed": True},
    ),
    "own_specialization_of_a_standard_template_dropped": Edit(
        "#include <functional>\nint count(int);\nstruct K { int a; };\n"
        "namespace std { template <> struct hash<K> { unsigned long "
        "operator()(const K &k) const { return k.a; } }; }",
        "#include <functional>\nint count(int);\nstruct K { int a; };",
        _COUNT,
        _COUNT,
        _CALL,
        True,
        {"inline_function_removed": True},
    ),
    "system_record_no_longer_used": Edit(
        "#include <ctime>\nint count(int);\ninline int year(const tm &t)"
        " { return t.tm_year; }",
        "#include <ctime>\nint count(int);\ninline int year(const tm *t)"
        " { return t->tm_year; }\nint extra(int);",
        _COUNT,
        _COUNT + "int extra(int v) { return v; }",
        _CALL,
        True,
        {"type_removed": False},
    ),
    "system_specialization_becomes_complete": Edit(
        _STD + "int count(int);\nint peek(const std::optional<int> &);",
        _STD + "int count(int);\nint peek(const std::optional<int> &);\n"
        "inline int both(std::optional<int> v) { return v.value_or(0); }",
        _COUNT + "int peek(const std::optional<int> &v) { return *v; }",
        _COUNT + "int peek(const std::optional<int> &v) { return *v; }",
        _CALL,
        False,
        {"type_base_changed": False},
    ),
    "returned_text_becomes_a_string": Edit(
        _STD + "int count(int);\nconst char *label();",
        _STD + "int count(int);\nstd::string label();",
        _COUNT + 'const char *label() { return "a"; }',
        _COUNT + 'std::string label() { return "a"; }',
        'std::printf("%s", label());',
        True,
        {"glibcxx_dual_abi_changed": False, "func_return_changed": True},
    ),
    "returned_text_under_the_other_abi": Edit(
        _STD + "int count(int);\nstd::string label();",
        "#define _GLIBCXX_USE_CXX11_ABI 0\n" + _STD + "int count(int);\n"
        "std::string label();",
        _COUNT + 'std::string label() { return "a"; }',
        _COUNT + 'std::string label() { return "a"; }',
        'std::printf("%s", label().c_str());',
        True,
        {"glibcxx_dual_abi_changed": True},
    ),
    "container_use_in_a_body": Edit(
        _STD + "int count(int);",
        _STD + "int count(int);",
        _COUNT,
        "int count(int v) { std::vector<int> s; s.push_back(v);"
        " s.insert(s.begin(), 1); return s.front() + s.back(); }\n",
        _CALL,
        False,
        {},
    ),
    "exception_specification_on_the_move": Edit(
        "int count(int);\nstruct M { M(); M(const M &); M(M &&) noexcept; int v; };",
        "int count(int);\nstruct M { M(); M(const M &); M(M &&); int v; };",
        _COUNT + "M::M() {}\nM::M(const M &) {}\nM::M(M &&) noexcept {}",
        _COUNT + "M::M() {}\nM::M(const M &) {}\nM::M(M &&) {}",
        _CALL,
        False,
        {"func_noexcept_removed": True},
    ),
}


def _build(root: Path, header: str, body: str) -> None:
    root.mkdir()
    (root / "api.h").write_text(f"#pragma once\n{header}\n")
    (root / "lib.cpp").write_text(f'#include "api.h"\n{body}\n')
    subprocess.run(
        ["g++", "-std=c++17", "-shared", "-fPIC", "-s", str(root / "lib.cpp")]
        + ["-o", str(root / "liba.so")],
        check=True,
        capture_output=True,
    )


def _old_client_agrees(root: Path, client: str) -> bool:
    source = root / "client.cpp"
    source.write_text(
        '#include "api.h"\n#include <cstdio>\nint main() { ' + client + " }\n"
    )
    program = root / "client"
    subprocess.run(
        ["g++", "-std=c++17", f"-I{root / 'old'}", str(source)]
        + [str(root / "old/liba.so"), "-o", str(program)],
        check=True,
        capture_output=True,
    )
    runs = [
        subprocess.run(
            [str(program)],
            check=False,
            capture_output=True,
            env={"LD_LIBRARY_PATH": str(root / side)},
        )
        for side in ("old", "new")
    ]
    assert runs[0].returncode == 0
    return (runs[1].returncode, runs[1].stdout) == (0, runs[0].stdout)


@pytest.mark.parametrize("frontend", FRONTENDS)
@pytest.mark.parametrize("name", _EDITS)
def test_the_verdict_follows_the_library_s_own_edit(
    tmp_path: Path, name: str, frontend: str
) -> None:
    edit = _EDITS[name]
    _build(tmp_path / "old", edit.old, edit.old_body)
    _build(tmp_path / "new", edit.new, edit.new_body)
    if not edit.breaks:
        assert _old_client_agrees(tmp_path, edit.client)
    config = tmp_path / "abicheck.yml"
    config.write_text(f"compile:\n  std: c++17\n  frontend: {frontend}\n")

    done = subprocess.run(
        abicheck_command("compare")
        + [str(tmp_path / side / "liba.so") for side in ("old", "new")]
        + [f"-H{side}={tmp_path / side / 'api.h'}" for side in ("old", "new")]
        + ["--config", str(config), "-o", "json=-"],
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    report = json.loads(done.stdout)
    found = {c["kind"] for c in report["changes"]}

    assert (report["verdict"] in _BREAKS) is edit.breaks, found
    assert {kind: kind in found for kind in edit.kinds} == edit.kinds, found
