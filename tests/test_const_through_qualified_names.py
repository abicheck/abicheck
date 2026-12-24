# SPDX-License-Identifier: Apache-2.0
"""``const`` that a typedef gains behind a qualified or unresolved name.

The oracle for each name is the C++ declaration it stands for, written out in
the table, not the resolver.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.compare.typedef_spelling_keys import (
    const_levels,
    typedef_spelling_index,
)
from abicheck.model import AbiSnapshot

_TYPEDEFS = {
    "a::plain": "double",
    "a::readonly": "const double",
    "a::again": "a::readonly",
    "b::mixed": "double",
    "c::mixed": "const double",
    "loop": "struct loop",
    "a::view": "const double *",
    "a::ring": "a::ring2",
    "a::ring2": "a::ring",
}


@pytest.mark.parametrize(
    ("spelling", "const"),
    [
        ("double", set()),
        ("volatile double", set()),
        ("const double", {0}),
        ("double const", {0}),
        ("a::plain", set()),
        ("::a::readonly", {0}),
        ("a::again", {0}),
        ("volatile a::again", {0}),
        ("x::plain", set()),  # namespace x = a;
        ("x::readonly", {0}),
        ("x::again", {0}),
        ("mixed", None),
        ("x::mixed", None),
        ("x::missing", None),
        ("Traits<int>::type", None),
        ("Traits<int, const int>::type", None),
        ("const Traits<int>::type", {0}),
        ("std::size_t", set()),
        ("size_t", set()),
        ("ns::S *", set()),
        ("Box<int> *", set()),
        ("ns::S *const", {0}),
        ("a::ring", set()),
        ("a::view", {1}),
        ("const a::view", {0, 1}),
        ("a::view *", {2}),
        ("const double *", {1}),
        ("double *const", {0}),
        ("double *const *", {1}),
        ("Box<const int> *", set()),
        ("void (*)(double)", set()),
        ("void (*const)(double)", {"void (*const)(double)"}),
    ],
)
def test_const_levels_of_a_spelling(spelling: str, const: object) -> None:
    snap = AbiSnapshot(library="l", version="1")
    snap.declarations.typedefs_qualified.update(_TYPEDEFS)
    index = typedef_spelling_index(snap)
    assert const_levels(spelling, snap, index) == const


_HEADER = (
    "namespace a {{ using plain = double; using readonly = const double;"
    " using fast = volatile double; }}\n"
    "namespace x = a;\n"
    "template <class T> struct Tr {{ using type = const T; }};\n"
    "using target = {};\n"
    'extern "C" int f(void);\n'
)


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    ("old", "new", "breaks"),
    [
        ("x::plain", "x::readonly", True),
        ("x::readonly", "x::plain", True),
        ("a::plain", "a::readonly", True),
        ("a::plain", "x::readonly", True),
        ("a::plain", "Tr<double>::type", True),
        ("x::plain", "double", False),
        ("x::plain", "x::fast", False),
        ("x::readonly", "const double", False),
    ],
)
def test_cli_keeps_a_const_change_behind_a_namespace_alias(
    tmp_path: Path, backend: str, old: str, new: str, breaks: bool
) -> None:
    from click.testing import CliRunner

    from abicheck.cli import main

    if not shutil.which(backend) or not shutil.which("g++"):
        pytest.skip("missing native frontend or compiler")
    snapshots = []
    for side, target in (("old", old), ("new", new)):
        root = tmp_path / side
        root.mkdir()
        (root / "api.hpp").write_text(_HEADER.format(target))
        subprocess.run(
            ["g++", "-O2", "-g0", "-s", "-shared", "-fPIC", "-xc++", "-"]
            + ["-I", str(root), "-o", str(root / "libq.so")],
            input='#include "api.hpp"\nint f(void) { return 0; }\n',
            text=True,
            check=True,
        )
        args = ["dump", root / "libq.so", "-H", root / "api.hpp"]
        args += ["-o", root / "s.json", "--set", f"compile.frontend={backend}"]
        result = CliRunner().invoke(main, [str(a) for a in args])
        assert result.exit_code == 0, result.output
        snapshots.append(str(root / "s.json"))
    out = tmp_path / "r.json"
    result = CliRunner().invoke(main, ["compare", *snapshots, "-o", f"json={out}"])
    kinds = {c["kind"] for c in json.loads(out.read_text())["changes"]}
    assert ("typedef_base_changed" in kinds) is breaks, (kinds, result.output)
    assert result.exit_code == (4 if breaks else 0), result.output
