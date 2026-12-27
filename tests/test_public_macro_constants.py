# SPDX-License-Identifier: Apache-2.0
"""Public header macro changes have an independent consumer compile oracle."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compare.public_macro_constants import diff_public_macro_constants
from abicheck.compare.source_replay_twins import (
    SOURCE_REPLAY_EVIDENCE,
    drop_replay_twins,
)
from abicheck.extract.declaration_provenance import build_public_set
from abicheck.extract.headers.macro_constants import (
    MACRO_TABLE,
    observe,
    public_macro_constants,
)
from abicheck.model import AbiSnapshot
from abicheck.model.change import Change
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.workflows.dump.native import run_dump


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(("lang", "compiler"), [("c", "gcc"), ("c++", "g++")])
def test_public_macro_client(
    tmp_path: Path, backend: str, lang: str, compiler: str
) -> None:
    if not shutil.which(backend) or not shutil.which(compiler):
        pytest.skip("missing native frontend or compiler")
    lib = tmp_path / "libapi.so"
    cc = [compiler, "-O2", "-g0", "-x", lang]
    subprocess.run(
        [*cc, "-s", "-shared", "-fPIC", "-", "-o", lib],
        input="int api(void){return 1;}",
        text=True,
        check=True,
    )
    snapshots = {}
    for side, definition in (
        ("old", "#define MAX_COUNT 12"),
        ("changed", "#define MAX_COUNT 11"),
        ("removed", ""),
        ("same", "#define MAX_COUNT (014) /* octal */"),
        ("moved", '#include "detail.h"'),
    ):
        root = tmp_path / side
        root.mkdir()
        (root / "detail.h").write_text("#define MAX_COUNT 12\n")
        header = root / "api.h"
        guard = f"API_{side.upper()}_H"
        header.write_text(
            f"#ifndef {guard}\n#define {guard} 1\n{definition}\nint api(void);\n#endif\n"
        )
        client = subprocess.run(
            [*cc, "-fsyntax-only", "-"],
            cwd=root,
            input='#include "api.h"\n#if MAX_COUNT != 12\n#error MAX_COUNT incompatible\n#endif\n',
            text=True,
            capture_output=True,
        )
        if side in {"changed", "removed"}:
            assert client.returncode != 0 and "MAX_COUNT" in client.stderr
        else:
            assert client.returncode == 0, client.stderr
        snapshot = run_dump(
            lib,
            "elf",
            [header],
            public_headers=[header],
            version=side,
            lang=lang,
            lang_explicit=True,
            frontend=backend,
        )
        path = root / "snapshot.json"
        save_snapshot(snapshot, path)
        snapshots[side] = load_snapshot(path)
    for side, kind in (
        ("removed", ChangeKind.PUBLIC_MACRO_REMOVED),
        ("changed", ChangeKind.PUBLIC_MACRO_VALUE_CHANGED),
    ):
        result = compare(snapshots["old"], snapshots[side])
        assert result.verdict == Verdict.API_BREAK
        assert [
            (c.kind, c.symbol, c.old_value, c.new_value) for c in result.changes
        ] == [(kind, "MAX_COUNT", "12", "" if side == "removed" else "11")]
    for side in ("same", "moved"):
        assert not compare(snapshots["old"], snapshots[side]).changes


def _marker(header: Path) -> str:
    """*header* as a preprocessor spells it in a line marker."""
    return str(header).replace("\\", "\\\\")


def test_only_active_owned_constants(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    header.write_text("#if !defined(GUARD)\n#define GUARD 1\nint api(void);\n#endif\n")
    begin = f'# 1 "agg.c"\n#define BUILD 8\n# 1 "{_marker(header)}" 1\n'
    end = '# 2 "agg.c" 2\n'
    body = """#define GUARD 1
#define API 4
#undef API
#define _INTERNAL 4
#define VALUE ((0xA))
#define EXPR (1+3)
#define CALL(x) 2
#define LARGE 65535
#define FLAG 1U
#define PATH "/a" "/b"
#define RATE 1.50
#define EMPTY
#define lower 7
"""
    assert observe(begin + body, header) is None
    assert observe(begin + body + '# 1 "nested.h" 1\n' + end, header) is None
    result = observe(begin + body + end, header)
    assert result
    table = json.loads(result)
    assert {n: v for n, v in table.items() if not n.startswith("@")} == {
        "GUARD": "?guard",
        "VALUE": "10",
        "EXPR": "=( 1 + 3 )",
        "CALL": "(x)=2",
        "LARGE": "=65535",
        "FLAG": "=1U",
        "PATH": '="/a" "/b"',
        "RATE": "=1.50",
        "EMPTY": "=",
        "lower": "7",
    }
    # The command line defines BUILD, so it is no macro of the header.
    assert not any("BUILD" in key for key in table)
    changed = observe(begin.replace("BUILD 8", "BUILD 9") + end, header)
    assert changed and json.loads(changed)["@environment"] != table["@environment"]


#: An inventory that names no dependencies, and one that does.
_OLDER = {"@header": "api.h", "@producer": "clang", "@environment": "env"}
_SCOPE = {"@header": "api.h", "@producer": "clang", "@format": "2"}


@pytest.mark.parametrize("scope", [_OLDER, _SCOPE])
def test_missing_or_incomparable_inventory(scope: dict[str, str]) -> None:
    old = AbiSnapshot(
        library="lib", version="1", public_macro_constants={**scope, "COUNT": "4"}
    )
    for table in (
        None,
        {},
        {**scope, "COUNT": "?"},
        {**scope, "@header": "internal.h"},
        {**scope, "@producer": "castxml"},
        # Its environment is another one, or is not known to be the same.
        {**_OLDER, "@environment": "other"},
    ):
        new = AbiSnapshot(library="lib", version="2", public_macro_constants=table)
        assert not diff_public_macro_constants(old, new)
        assert not diff_public_macro_constants(new, old)


@pytest.mark.parametrize("scope", [_OLDER, _SCOPE])
def test_numeric_context_is_not_an_api_name(scope: dict[str, str]) -> None:
    old = AbiSnapshot(
        library="lib",
        version="1",
        public_macro_constants={**scope, "@version": "2", "COUNT": "0"},
    )
    new = AbiSnapshot(library="lib", version="2", public_macro_constants=scope)
    assert [(c.kind, c.symbol) for c in diff_public_macro_constants(old, new)] == [
        (ChangeKind.PUBLIC_MACRO_REMOVED, "COUNT")
    ]


@pytest.mark.parametrize(
    "kind", [ChangeKind.PUBLIC_MACRO_REMOVED, ChangeKind.PUBLIC_MACRO_VALUE_CHANGED]
)
def test_replay_twin_is_subject_specific(kind: ChangeKind) -> None:
    direct = Change(kind=kind, symbol="COUNT", description="header")
    replay = Change(
        kind=kind,
        symbol="COUNT",
        description="source",
        evidence_category=SOURCE_REPLAY_EVIDENCE,
    )
    other = Change(
        kind=kind,
        symbol="SIZE",
        description="source",
        evidence_category=SOURCE_REPLAY_EVIDENCE,
    )
    assert drop_replay_twins([direct, replay, other]) == [direct, other]


_LICENSE = "/* Copyright.\n   #ifndef OTHER */\n// one line\n"


@pytest.mark.parametrize(
    ("source", "value"),
    [
        # The conditional spans the header, so it is an include guard.
        ("#ifndef OPT_A\n#define OPT_A 1\nint api(void);\n#endif\n", "?guard"),
        (_LICENSE + "#ifndef OPT_A\n#define OPT_A 1\nint f;\n#endif // A\n", "?guard"),
        ("#pragma once\n#ifndef OPT_A\n#define OPT_A 1\nint f;\n#endif\n", "?guard"),
        ("#if !defined ( OPT_A )\n#define OPT_A 1\nint f;\n#endif /*\n*/\n", "?guard"),
        (
            "#ifndef OPT_A\n#define OPT_A 1\n#if X\nint f;\n#else\nint g;\n#endif\n#endif\n",
            "?guard",
        ),
        # Something of the header is outside it, so it is a default value.
        ("#pragma once\n#ifndef OPT_A\n#define OPT_A 1\n#endif\nint f;\n", "1"),
        ("#ifndef OPT_A\n#define OPT_A 1\n#endif\nint f;\n", "1"),
        ("int f;\n#ifndef OPT_A\n#define OPT_A 1\nint g;\n#endif\n", "1"),
        ("#ifndef OPT_A\n#define OPT_A 1\n#endif\n#if X\nint f;\n#endif\n", "1"),
        ("#ifndef OPT_A\n#define OPT_A 1\n#else\nint f;\n#endif\n", "1"),
        ("#if !defined(OPT_A) && X\n#define OPT_A 1\nint f;\n#endif\n", "1"),
        ("#ifndef API_H\n#ifndef OPT_A\n#define OPT_A 1\n#endif\n#endif\n", "1"),
        # A guard's name decides when the test does not span the header.
        ("#ifndef API_H\n#define API_H 1\n#endif\nint f;\n", "?"),
        # A header of nothing but one default, such as a configuration header.
        ("#pragma once\n#ifndef OPT_A\n#define OPT_A 1\n#endif\n", "1"),
    ],
)
def test_only_a_conditional_around_the_header_is_its_guard(
    tmp_path: Path, source: str, value: str
) -> None:
    header = tmp_path / "api.h"
    header.write_text(source)
    name = "OPT_A" if "OPT_A" in source else "API_H"
    text = f'# 1 "a.c"\n# 1 "{_marker(header)}" 1\n#define {name} 1\n# 2 "a.c" 2\n'
    table = json.loads(observe(text, header) or "{}")
    assert table[name] == value


@pytest.mark.parametrize("flag", ["", " 3"])
@pytest.mark.parametrize("called_public", [True, False])
def test_an_included_header_is_public_when_the_caller_says_so(
    tmp_path: Path, flag: str, called_public: bool
) -> None:
    """Also one the compiler calls a system header, as any in ``/usr/include``."""
    include = tmp_path / "lib"
    include.mkdir()
    header, part = include / "api.h", include / "part.h"
    header.write_text('#include "part.h"\n#define OWN 1\n')
    part.write_text(
        "#ifndef PART_H\n#define PART_H 1\n#define LIMIT 7\nint f;\n#endif\n"
    )
    text = (
        f'# 1 "a.c"\n# 1 "{_marker(header)}" 1\n# 1 "{_marker(part)}" 1{flag}\n'
        f"#define PART_H 1\n#define LIMIT 7\nint f;\n"
        f'# 2 "{_marker(header)}" 2\n#define OWN 1\n# 2 "a.c" 2\n'
    )
    payload = observe(text, header)
    assert payload
    headers, dirs, known = build_public_set(
        [header], [include] if called_public else None
    )
    parser = SimpleNamespace(
        _have_public_set=known,
        _pub_header_segs=headers,
        _pub_dir_segs=dirs,
        _root={MACRO_TABLE: payload},
    )
    table = public_macro_constants(parser, "clang")
    assert table
    own = {n: v for n, v in table.items() if not n.startswith("@")}
    expected = {"OWN": "1"} | (
        {"LIMIT": "7", "PART_H": "?guard"} if called_public else {}
    )
    assert own == expected
    assert any(n.endswith(" LIMIT") for n in table) is not called_public


def test_several_headers_make_one_inventory(tmp_path: Path) -> None:
    first, second = tmp_path / "a.h", tmp_path / "b.h"
    first.write_text("#define A 1\n")
    second.write_text("#define B 2\n")
    text = (
        f'# 1 "x.c"\n# 1 "{_marker(first)}" 1\n#define A 1\n# 2 "x.c" 2\n'
        f'# 1 "{_marker(second)}" 1\n#define B 2\n# 3 "x.c" 2\n'
    )
    payload = observe(text, first, second)
    assert payload
    table = json.loads(payload)
    assert (table["A"], table["B"]) == ("1", "2")
    # A header the text does not show was not read.
    assert observe(text.partition(f'# 1 "{_marker(second)}"')[0], first, second) is None
