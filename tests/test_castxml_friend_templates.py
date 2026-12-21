# SPDX-License-Identifier: Apache-2.0
"""A header-visible access grant can disappear without any symbol changes."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.dumper import dump
from abicheck.serialization import load_snapshot, save_snapshot

_HEADER = """
namespace api {
template<class> struct Reader;
struct Box { private: int value = 42; GRANT };
}
namespace unrelated { struct Box {}; }
extern "C" int value();
"""
_CLIENT = """
#include "api.hpp"
namespace api {
template<class T> struct Reader { int read(Box box) { return box.value; } };
}
int main() { return api::Reader<int>{}.read({}) != 42; }
"""


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or not all(shutil.which(tool) for tool in ("g++", "castxml", "clang++")),
    reason="Linux stripped C++ library and CastXML with its optional Clang join",
)
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_stripped_friend_removal_follows_client_access(
    tmp_path: Path, backend: str
) -> None:
    snapshots = {}
    for side, grant in (
        ("old", "template<class> friend struct Reader;"),
        ("new", ""),
        ("control", "template<typename T> friend class Reader;"),
    ):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(_HEADER.replace("GRANT", grant), encoding="utf-8")
        compiler = ["g++", "-std=c++20", "-O2", "-g0", "-x", "c++"]
        library = root / "libvalue.so"
        subprocess.run(
            [*compiler, "-s", "-shared", "-fPIC", "-", "-o", library],
            input='#include "api.hpp"\nint value() { return 42; }',
            cwd=root,
            text=True,
            check=True,
            timeout=30,
        )
        client = subprocess.run(
            [*compiler, "-fsyntax-only", "-"],
            input=_CLIENT,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if side == "new":
            assert client.returncode != 0 and "private" in client.stderr
        else:
            assert client.returncode == 0, client.stderr
        snapshot = dump(
            library, [header], header_backend=backend, gcc_options="-std=c++20"
        )
        path = root / "snapshot.json"
        save_snapshot(snapshot, path)
        snapshots[side] = load_snapshot(path)

    result = compare(snapshots["old"], snapshots["new"])
    assert result.verdict == Verdict.API_BREAK
    assert [(c.kind, c.symbol, c.old_value) for c in result.changes] == [
        (ChangeKind.CLASS_TEMPLATE_FRIEND_REMOVED, "api::Box", "api::Reader")
    ]
    assert not compare(snapshots["old"], snapshots["control"]).changes
