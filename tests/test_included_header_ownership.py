# SPDX-License-Identifier: Apache-2.0
"""A header that the listed public header includes is not private.

The oracle is a client that includes the listed header alone: what it can
call, an ABI change of an export can break, however the run spells its scope.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.checker_types import DiffResult
from abicheck.extract.declaration_provenance import (
    apply_provenance,
    build_public_set,
    classify_origin,
)
from abicheck.extract.included_header_ownership import (
    names_itself_private,
    parsed_include_closure,
    under_a_public_header,
)
from abicheck.model import AbiSnapshot, Function, ScopeOrigin
from abicheck.workflows.dump.native import run_dump


def _segments(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.split("/") if part)


@pytest.mark.parametrize(
    ("header", "private"),
    [
        ("/w/internal/lib/api/a.h", False),  # The checkout's own directory.
        ("/w/internal/lib/a.h", False),
        ("/w/internal/lib/internal/a.h", True),
        ("/w/internal/lib/api/Detail/a.h", True),
        ("/w/internal/lib/impl/a.h", True),
        ("/w/internal/lib/a_impl.h", True),
        ("/w/internal/lib/qstring_p.h", True),
        ("/w/internal/lib/internal.h", True),
        ("/w/internal/lib/detail_private.h", True),
        ("/w/internal/lib/glib-private.h", True),
        ("/w/internal/lib/Tree_Internal.hpp", True),
        ("/w/internal/lib/private_key.h", False),
        ("/w/internal/lib/array_impl.hpp", False),  # Bodies of public templates.
        ("/w/internal/lib/details_of_order.h", False),
        ("/w/internal/common/b.h", False),
    ],
)
def test_a_path_can_call_a_header_private(header: str, private: bool) -> None:
    public = [_segments("/w/internal/lib/lib.h")]
    assert names_itself_private(_segments(header), public) is private


def test_only_a_header_below_a_listed_one_ships_with_it() -> None:
    public = [_segments("/w/include/lib.h"), ("bare.h",)]
    assert under_a_public_header(_segments("/w/include/api/a.h"), public)
    assert under_a_public_header(_segments("/w/include/a.h"), public)
    assert not under_a_public_header(_segments("/w/other/a.h"), public)


@pytest.mark.parametrize(
    ("header", "closure", "origin"),
    [
        ("/w/include/lib.h", True, ScopeOrigin.PUBLIC_HEADER),
        ("/w/include/api/a.h", True, ScopeOrigin.UNKNOWN),
        ("/w/common/a.h", True, ScopeOrigin.UNKNOWN),
        ("/w/include/detail/a.h", True, ScopeOrigin.PRIVATE_HEADER),
        ("/usr/include/stdio.h", True, ScopeOrigin.SYSTEM_HEADER),
        ("/w/include/api.pb.h", True, ScopeOrigin.GENERATED),
        ("/w/include/api/a.h", False, ScopeOrigin.PRIVATE_HEADER),
    ],
)
def test_origin_of_an_included_header(
    header: str, closure: bool, origin: ScopeOrigin
) -> None:
    headers, directories, have = build_public_set(["/w/include/lib.h"], None)
    assert (
        classify_origin(
            header,
            headers,
            directories,
            have_public_set=have,
            include_closure=closure,
        )
        is origin
    )


def test_what_counts_as_a_stated_boundary() -> None:
    parsed = AbiSnapshot(library="l", version="1", from_headers=True)
    debug = AbiSnapshot(library="l", version="1")
    listed, other = ["/w/lib.h"], "/w/other.h"
    assert parsed_include_closure(parsed, listed, None, listed)
    assert parsed_include_closure(parsed, [*listed, other], [], listed)
    # A declared directory, a parsed header left out of the public list, no
    # record of what was parsed, and debug information instead of headers.
    assert not parsed_include_closure(parsed, listed, ["/w"], listed)
    assert not parsed_include_closure(parsed, listed, None, [*listed, other])
    assert not parsed_include_closure(parsed, listed, None, None)
    assert not parsed_include_closure(debug, listed, None, listed)


def test_naming_a_search_root_never_makes_a_header_private() -> None:
    """More ``-I`` roots can place a header, and never drop its findings."""
    placed = {ScopeOrigin.PUBLIC_HEADER, ScopeOrigin.UNKNOWN}
    for header in ("/w/include/api/a.h", "/w/common/a.h", "/dep/include/d.h"):
        for roots in ([], ["/w/include"], ["/w"], ["/dep/include"], ["/w", "/dep"]):
            snapshot = AbiSnapshot(library="l", version="1", from_headers=True)
            snapshot.declarations.functions = [
                Function(
                    name="f",
                    mangled="f",
                    return_type="int",
                    source_location=f"{header}:3",
                )
            ]
            apply_provenance(
                snapshot,
                ["/w/include/lib.h"],
                None,
                include_search_dirs=roots,
                parsed_headers=["/w/include/lib.h"],
            )
            assert snapshot.declarations.functions[0].origin in placed, (header, roots)


def _compare(
    tmp_path: Path,
    backend: str,
    files: tuple[dict[str, str], dict[str, str]],
    sources: tuple[str, str],
    *,
    search_root: bool = False,
    directory: str | None = None,
) -> DiffResult:
    snapshots = []
    for side, headers, source in zip(("old", "new"), files, sources):
        root = tmp_path / side
        for name, text in headers.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        (root / "lib.c").write_text('#include "lib.h"\n' + source)
        subprocess.run(
            ["gcc", "-shared", "-fPIC", "-s", "lib.c", "-o", "libapi.so"],
            cwd=root,
            check=True,
        )
        header = root / "lib.h"
        snapshots.append(
            run_dump(
                root / "libapi.so",
                "elf",
                [header],
                [root] if search_root else [],
                public_headers=[header],
                public_header_dirs=[root / directory] if directory else None,
                version=side,
                lang="c",
                lang_explicit=True,
                frontend=backend,
            )
        )
    return compare(*snapshots)


def _needs(backend: str) -> None:
    if platform.system() != "Linux":
        pytest.skip("ELF")
    if not shutil.which(backend) or not shutil.which("gcc"):
        pytest.skip("missing native frontend or compiler")


_CHANGES = {
    "return": ("int f(int);", "double f(int);", "int f(int a){return a;}", "double f(int a){return a;}"),
    "parameter": ("int f(int);", "int f(int*);", "int f(int a){return a;}", "int f(int*a){return 7;}"),
    "variable": ("extern int f;", "extern double f;", "int f = 3;", "double f = 3;"),
    "removed": ("int f(int); int g(void);", "int g(void);", "int g(void){return 0;} int f(int a){return a;}", "int g(void){return 0;}"),
}  # fmt: skip


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("search_root", [False, True])
@pytest.mark.parametrize("change", sorted(_CHANGES))
def test_a_break_in_an_included_header_is_reported(
    tmp_path: Path, backend: str, change: str, search_root: bool
) -> None:
    _needs(backend)
    before, after, old_source, new_source = _CHANGES[change]
    umbrella = {"lib.h": '#pragma once\n#include "api/a.h"\nint main_api(void);\n'}
    main = "int main_api(void){return 0;}"
    files = tuple(
        {**umbrella, "api/a.h": f"#pragma once\n{text}\n"} for text in (before, after)
    )
    result = _compare(
        tmp_path,
        backend,
        (files[0], files[1]),
        (old_source + main, new_source + main),
        search_root=search_root,
    )
    use = "f" if change == "variable" else "f(3)"
    client = tmp_path / "client.c"
    client.write_text(
        '#include "lib.h"\n#include <stdio.h>\n'
        f'int main(void){{printf("%d\\n", (int){use}); return 0;}}\n'
    )
    program = tmp_path / "client"
    subprocess.run(
        ["gcc", client, f"-I{tmp_path / 'old'}", f"-L{tmp_path / 'old'}", "-lapi", "-o", program],
        check=True,
    )  # fmt: skip
    seen = [
        subprocess.run(
            [program],
            env={**os.environ, "LD_LIBRARY_PATH": str(tmp_path / s), "LD_BIND_NOW": "1"},
            capture_output=True,
            text=True,
        ).stdout
        for s in ("old", "new")
    ]  # fmt: skip
    assert seen[0] == "3\n" and seen[1] != seen[0]
    assert result.verdict == Verdict.BREAKING


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_private_header_stays_quiet(tmp_path: Path, backend: str) -> None:
    _needs(backend)
    source = "int main_api(void){return 0;} int f(int a){return a;}"
    # The header's own path, or a declared directory, says it is internal.
    changed = "int main_api(void){return 0;} double f(int a){return a;}"
    for case, inner, directory in (("path", "detail", None), ("root", "src", "include")):  # fmt: skip
        sides = [
            {
                "lib.h": f'#pragma once\n#include "{inner}/a.h"\nint main_api(void);\n',
                f"{inner}/a.h": f"#pragma once\n{kind} f(int);\n",
                "include/empty.h": "",
            }
            for kind in ("int", "double")
        ]
        result = _compare(
            tmp_path / case,
            backend,
            (sides[0], sides[1]),
            (source, changed),
            directory=directory,
        )
        kinds = {c.kind for c in result.changes}
        assert ChangeKind.FUNC_RETURN_CHANGED not in kinds, case
        # Filtered, and still on record.
        assert ChangeKind.FUNC_RETURN_CHANGED in {
            c.kind for c in result.out_of_surface_changes
        }


@pytest.mark.integration
@pytest.mark.known_gap_canary
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_split_header_reads_as_undocumented(tmp_path: Path, backend: str) -> None:
    """No break, but the export accounting reads listed headers only."""
    _needs(backend)
    source = "int main_api(void){return 0;} int f(int a){return a;}"
    whole = {"lib.h": "#pragma once\nint main_api(void);\nint f(int);\n"}
    split = {
        "lib.h": '#pragma once\n#include "api/a.h"\nint main_api(void);\n',
        "api/a.h": "#pragma once\nint f(int);\n",
    }
    result = _compare(tmp_path, backend, (whole, split), (source, source))
    assert {(c.kind, c.symbol) for c in result.changes} == {
        (ChangeKind.EXPORTED_NOT_PUBLIC, "f")
    }
