# SPDX-License-Identifier: Apache-2.0
"""Public header macro changes have an independent consumer compile oracle."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compare.public_macro_constants import diff_public_macro_constants
from abicheck.compare.source_replay_twins import (
    SOURCE_REPLAY_EVIDENCE,
    drop_replay_twins,
)
from abicheck.extract.headers.macro_constants import observe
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


def _recorded(payload: str | None, header: Path) -> dict[str, str]:
    """The macros *header* itself defines, as the parse recorded them."""
    assert payload
    return json.loads(payload)["macros"].get(str(header), {})


def test_only_active_owned_constants(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    header.write_text("#if !defined(GUARD)\n#define GUARD 1\nint api(void);\n#endif\n")
    begin = f'# 1 "agg.c"\n#define BUILD 8\n# 1 "{header}" 1\n'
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
    assert _recorded(result, header) == {
        "GUARD": "?guard",
        "VALUE": "10",
        "EXPR": "4",
        "CALL": "(x) 2",
        "LARGE": "65535",
        "FLAG": "1",
        "PATH": '="/a/b"',
        "RATE": "=1.5",
        "EMPTY": "?=",
        "lower": "7",
    }
    # The command line defines BUILD, so it is no macro of the header.
    assert json.loads(result or "")["external"] == ["BUILD"]


_SCOPE = {"@format": "2", "@header": "api.h", "@producer": "clang", "@external": ""}


def test_missing_or_incomparable_inventory() -> None:
    scope = _SCOPE
    old = AbiSnapshot(
        library="lib", version="1", public_macro_constants={**scope, "COUNT": "4"}
    )
    for table in (
        None,
        {},
        {**scope, "COUNT": "?"},
        {**scope, "@header": "internal.h"},
        {**scope, "@producer": "castxml"},
        # Written before values were expanded: no key says what it left out.
        {"@header": "api.h", "@producer": "clang", "@environment": "env"},
    ):
        new = AbiSnapshot(library="lib", version="2", public_macro_constants=table)
        assert not diff_public_macro_constants(old, new)
        assert not diff_public_macro_constants(new, old)


def test_numeric_context_is_not_an_api_name() -> None:
    scope = _SCOPE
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
        # Around other code, 1 can be a guard or a value: nothing is claimed.
        ("int f;\n#ifndef OPT_A\n#define OPT_A 1\nint g;\n#endif\n", "?"),
        ("#ifndef OPT_A\n#define OPT_A 1\n#endif\n#if X\nint f;\n#endif\n", "1"),
        ("#ifndef OPT_A\n#define OPT_A 1\n#else\nint f;\n#endif\n", "?"),
        ("#if !defined(OPT_A) && X\n#define OPT_A 1\nint f;\n#endif\n", "?"),
        ("#ifndef API_H\n#ifndef OPT_A\n#define OPT_A 1\n#endif\n#endif\n", "1"),
        # A header of nothing but one default, such as a configuration header.
        ("#pragma once\n#ifndef OPT_A\n#define OPT_A 1\n#endif\n", "1"),
    ],
)
def test_only_a_conditional_around_the_header_is_its_guard(
    tmp_path: Path, source: str, value: str
) -> None:
    header = tmp_path / "api.h"
    header.write_text(source)
    text = f'# 1 "a.c"\n# 1 "{header}" 1\n#define OPT_A 1\n# 2 "a.c" 2\n'
    assert _recorded(observe(text, header), header)["OPT_A"] == value
