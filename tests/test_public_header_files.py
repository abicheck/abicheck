# SPDX-License-Identifier: Apache-2.0
"""Which header files a release has, what each brings, and the macros of all of
them: what a client loses that no comparison of declarations shows."""

from __future__ import annotations

import itertools
import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compare.header_files import diff_public_header_files
from abicheck.compare.public_macro_constants import diff_public_macro_constants
from abicheck.extract.headers.header_files import header_entries, include_targets
from abicheck.extract.headers.macro_constants import observe
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.workflows.dump.native import run_dump

K = ChangeKind


def _snapshot(files: dict[str, str], **entries: str) -> AbiSnapshot:
    return AbiSnapshot(
        library="liba.so",
        version="1",
        public_macro_constants={
            **{(k if k[0] == "@" else f"@file {k}"): v for k, v in files.items()},
            **entries,
        },
    )


def _found(
    old: dict[str, str], new: dict[str, str]
) -> set[tuple[ChangeKind, str, str]]:
    changes = diff_public_header_files(_snapshot(old), _snapshot(new))
    return {(c.kind, c.symbol, c.old_value or c.new_value or "") for c in changes}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('#include <a.h>\n#include "b.h"\n', ["a.h", "b.h"]),
        ("#ifndef G\n#define G\n#include <a.h>\n#endif\n", ["a.h"]),
        ("#if !defined(G)\n#define G\n#include <a.h>\n#endif // G\n", ["a.h"]),
        ("#pragma once\n#ifdef X\n#include <a.h>\n#endif\nint f(void);\n", ["?a.h"]),
        ("#pragma once\n#ifdef __cplusplus\n#include <a.h>\n#endif\nint x;", ["a.h"]),
        # The guard does not span the file: what follows makes the test a condition.
        ("#ifndef G\n#include <a.h>\n#endif\nint f(void);\n", ["?a.h"]),
        ("#ifndef G\n#define G\n#ifdef X\n#include <a.h>\n#endif\n#endif\n", ["?a.h"]),
        ("/* #include <a.h> */\n// #include <b.h>\nint x;\n", []),
        ("#include MACRO\n", []),
        ("#\\\ninclude <a.h>\n", ["a.h"]),
    ],
)
def test_an_include_counts_when_no_client_macro_decides_it(
    source: str, expected: list[str]
) -> None:
    assert include_targets(source) == expected


def test_a_header_is_named_as_a_client_includes_it() -> None:
    dirs = [("usr", "include"), ("usr", "include", "lib")]
    files = {
        "/usr/include/lib/sub/a.h": ["x.h", "?y.h"],
        "/usr/include/b.h": [""],
        "/elsewhere/c.h": [],
    }
    assert header_entries(files, dirs) == {
        "@file sub/a.h": "x.h\n?y.h",
        "@reached b.h": "",
        "@file c.h": "",
    }


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        # The declarations can have moved; the client's #include cannot follow.
        (
            {"a.h": "b.h", "b.h": ""},
            {"a.h": ""},
            {(K.PUBLIC_HEADER_REMOVED, "b.h", "b.h")},
        ),
        ({"a.h": ""}, {"a.h": "", "b.h": ""}, {(K.PUBLIC_HEADER_ADDED, "b.h", "b.h")}),
        (
            {"a.h": "b.h", "b.h": ""},
            {"a.h": "", "b.h": ""},
            {(K.PUBLIC_INCLUDE_REMOVED, "a.h", "b.h")},
        ),
        # Still brought, by way of a third header.
        (
            {"a.h": "b.h", "b.h": "", "c.h": ""},
            {"a.h": "c.h", "b.h": "", "c.h": "b.h"},
            set(),
        ),
        # Now under a condition: the header text alone does not say it is gone.
        ({"a.h": "b.h", "b.h": ""}, {"a.h": "?b.h", "b.h": ""}, set()),
        ({"a.h": "?b.h", "b.h": ""}, {"a.h": "", "b.h": ""}, set()),
        (
            {"a.h": "stdlib.h"},
            {"a.h": ""},
            {(K.FOREIGN_INCLUDE_REMOVED, "a.h", "stdlib.h")},
        ),
        ({"a.h": "stdint.h"}, {"a.h": "cstdint"}, set()),
        # Named beside the header that includes it.
        (
            {"d/a.h": "b.h", "d/b.h": ""},
            {"d/a.h": "", "d/b.h": ""},
            {(K.PUBLIC_INCLUDE_REMOVED, "d/a.h", "b.h")},
        ),
        # The run was given other files: their names say nothing.
        ({"v1.h": ""}, {"v2.h": ""}, set()),
        ({"a.h": "", "b.h": "", "c.h": ""}, {"a.h": "", "x.h": "", "y.h": ""}, set()),
        # A file only reached through the umbrella is not known to be gone.
        (
            {"a.h": "b.h", "@reached b.h": ""},
            {"a.h": ""},
            {(K.PUBLIC_INCLUDE_REMOVED, "a.h", "b.h")},
        ),
        ({}, {"a.h": ""}, set()),
    ],
)
def test_the_files_two_trees_have(
    old: dict[str, str],
    new: dict[str, str],
    expected: set[tuple[ChangeKind, str, str]],
) -> None:
    assert _found(old, new) == expected


def _closure(tree: dict[str, str], start: str) -> set[str]:
    """What a client gets from *start*, by plain search: the oracle."""
    seen: set[str] = set()
    todo = [start]
    while todo:
        name = todo.pop()
        if name not in seen and name in tree:
            seen.add(name)
            todo += tree[name].split()
    return seen


def test_an_include_finding_is_a_loss_of_the_closure_exhaustively() -> None:
    """Every pair of include graphs over three headers."""
    names = ("a.h", "b.h", "c.h")
    edges = [(x, y) for x in names for y in names if x != y]
    trees = []
    for bits in itertools.product((0, 1), repeat=len(edges)):
        chosen = [e for e, bit in zip(edges, bits, strict=True) if bit]
        trees.append({n: "\n".join(y for x, y in chosen if x == n) for n in names})
    for old, new in itertools.product(trees, repeat=2):
        lost = {
            (header, target)
            for header in names
            for target in old[header].split()
            if target not in _closure(new, header)
        }
        found = {
            (header, target)
            for kind, header, targets in _found(old, new)
            for target in targets.split(", ")
            if kind == K.PUBLIC_INCLUDE_REMOVED
        }
        assert found == lost, (old, new)


def _stream(tmp_path: Path, headers: dict[str, str], outside: str = "") -> list[Path]:
    paths = []
    for name, text in headers.items():
        paths.append(tmp_path / name)
        paths[-1].write_text(text)
    return paths


def _preprocessed(paths: list[Path], extra: str = "") -> str:
    parts = ['# 1 "agg.h"\n', extra]
    for at, path in enumerate(paths, 1):
        parts.append(f'# 1 "{path}" 1\n{path.read_text()}# {at + 1} "agg.h" 2\n')
    return "".join(parts)


def test_the_macros_of_every_header_are_read(tmp_path: Path) -> None:
    paths = _stream(tmp_path, {"a.h": "#define A 1\n", "b.h": "#define B 2\n"})
    payload = observe(_preprocessed(paths), *paths)
    assert payload is not None
    table = json.loads(payload)
    assert (table["A"], table["B"]) == ("1", "2")
    # A stream that never enters one of them is no reading of it.
    assert observe(_preprocessed(paths[:1]), *paths) is None


def test_one_unreadable_header_blocks_only_its_own_macros(tmp_path: Path) -> None:
    text = '#pragma push_macro("B")\n#define B 2\n'
    paths = _stream(tmp_path, {"a.h": "#define A 1\n", "b.h": text})
    payload = observe(_preprocessed(paths), *paths)
    assert payload is not None
    table = json.loads(payload)
    assert table["A"] == "1" and "B" not in table and "@included B" in table


SCOPE = {"@header": "*", "@producer": "clang", "@environment": "e", "@names": "all"}


@pytest.mark.parametrize(
    ("old_system", "new_system", "compared"),
    [
        ("/usr/include/limits.h 1", "/usr/include/limits.h 1", True),
        # Including another system header is the library's own edit.
        ("/usr/include/limits.h 1", "", True),
        ("", "/usr/include/limits.h 1", True),
        # The same header with another text is another machine.
        ("/usr/include/limits.h 1", "/usr/include/limits.h 2", False),
    ],
)
def test_system_headers_decide_whether_macros_compare(
    old_system: str, new_system: str, compared: bool
) -> None:
    old = _snapshot({}, **SCOPE, **{"@system": old_system}, SIZE="1")
    new = _snapshot({}, **SCOPE, **{"@system": new_system}, SIZE="2")
    kinds = [c.kind for c in diff_public_macro_constants(old, new)]
    assert kinds == ([K.PUBLIC_MACRO_VALUE_CHANGED] if compared else [])


OLD = {
    "a.h": '#ifndef A_H\n#define A_H\n#include <limits.h>\n#include "b.h"\n'
    "#define SIZE 1\nint fa(void);\n#endif\n",
    "b.h": "#pragma once\n#define DEPTH 2\ntypedef int bt;\nint fb(void);\n",
    "c.h": "#pragma once\ntypedef int ct;\n",
}
NEW = {
    "a.h": "#ifndef A_H\n#define A_H\n#define SIZE 2\ntypedef int ct;\n"
    "int fa(void);\n#endif\n",
    "b.h": "#pragma once\n#define DEPTH 3\ntypedef int bt;\nint fb(void);\n",
}


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="ELF")
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_header_tree_against_its_clients(tmp_path: Path, backend: str) -> None:
    if not shutil.which(backend) or not shutil.which("gcc"):
        pytest.skip("missing native frontend or compiler")
    lib = tmp_path / "liba.so"
    subprocess.run(
        ["gcc", "-s", "-shared", "-fPIC", "-xc", "-", "-o", lib],
        input="int fa(void){return 0;}int fb(void){return 0;}",
        text=True,
        check=True,
    )
    snapshots = {}
    for side, tree in (("old", OLD), ("new", NEW)):
        root = tmp_path / side
        root.mkdir()
        headers = _stream(root, tree)
        snapshot = run_dump(
            lib,
            "elf",
            headers,
            public_headers=headers,
            version=side,
            lang="c",
            lang_explicit=True,
            frontend=backend,
        )
        save_snapshot(snapshot, root / "s.json")
        snapshots[side] = load_snapshot(root / "s.json")

    def accepts(side: str, client: str) -> bool:
        cmd = ["gcc", "-fsyntax-only", "-xc", "-I", str(tmp_path / side), "-"]
        return subprocess.run(cmd, input=client, text=True).returncode == 0

    result = compare(snapshots["old"], snapshots["new"])
    found = {(c.kind, c.symbol) for c in result.changes}
    for client, finding in {
        '#include "c.h"\nct x;': (K.PUBLIC_HEADER_REMOVED, "c.h"),
        '#include "a.h"\nbt x;': (K.PUBLIC_INCLUDE_REMOVED, "a.h"),
        '#include "a.h"\nint x = INT_MAX;': (K.FOREIGN_INCLUDE_REMOVED, "a.h"),
        '#include "a.h"\n_Static_assert(SIZE == 1, "");': (
            K.PUBLIC_MACRO_VALUE_CHANGED,
            "SIZE",
        ),
        '#include "b.h"\n_Static_assert(DEPTH == 2, "");': (
            K.PUBLIC_MACRO_VALUE_CHANGED,
            "DEPTH",
        ),
    }.items():
        assert accepts("old", client) and not accepts("new", client), client
        assert finding in found, client
    assert {
        "public_header_removed",
        "public_include_removed",
        "foreign_include_removed",
        "public_macro_value_changed",
    } <= {kind.value for kind, _ in found}
    back = {
        (c.kind.value, c.symbol) for c in compare(*reversed(snapshots.values())).changes
    }
    assert ("public_header_added", "c.h") in back
    assert result.verdict == Verdict.API_BREAK
    assert not compare(snapshots["old"], snapshots["old"]).changes
