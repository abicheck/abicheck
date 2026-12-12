"""Field and method access widening on real compiled headers.

ADR-096: a member moving up the access lattice (private -> protected ->
public) grants new source-level access, so it must be reported as
FIELD_ACCESS_WIDENED / METHOD_ACCESS_WIDENED (COMPATIBLE), not dropped. The
opposite direction must still read as the narrowing kind. Both header
backends are exercised on real g++ builds.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.dumper import dump
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.workflows.compare_policy import compare_snapshots
from abicheck.workflows.snapshot_factory import finish_provenance

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF .so files"),
    pytest.mark.skipif(shutil.which("g++") is None, reason="g++ unavailable"),
]

_HEADER = """#pragma GCC visibility push(default)
class Widget {{
public:
    Widget();
    int value() const;
{field_spec}:
    int count_;
{method_spec}:
    int helper() const;
}};
#pragma GCC visibility pop
"""

_SOURCE = """#include "lib.h"
Widget::Widget() : count_(0) {}
int Widget::value() const { return helper(); }
int Widget::helper() const { return count_; }
"""


def _snapshot(tmp: Path, field_spec: str, method_spec: str, version: str, backend: str):  # type: ignore[no-untyped-def]
    if shutil.which("castxml" if backend == "castxml" else "clang++") is None:
        pytest.skip(f"{backend} unavailable")
    tmp.mkdir(parents=True, exist_ok=True)
    header = tmp / "lib.h"
    header.write_text(_HEADER.format(field_spec=field_spec, method_spec=method_spec))
    (tmp / "lib.cpp").write_text(_SOURCE)
    so = tmp / "liblib.so"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-g",
            "-shared",
            "-fPIC",
            "-o",
            str(so),
            str(tmp / "lib.cpp"),
        ],
        check=True,
        capture_output=True,
    )
    snap = dump(
        so,
        [header],
        version=version,
        compiler="c++",
        lang="c++",
        header_backend=backend,
        gcc_options="-std=c++17",
    )
    return finish_provenance(snap, [header], None)


def _kinds(tmp_path: Path, old: str, new: str, backend: str) -> set[ChangeKind]:
    a = _snapshot(tmp_path / "old", old, old, "1", backend)
    b = _snapshot(tmp_path / "new", new, new, "2", backend)
    return {c.kind for c in compare_snapshots(a, b).changes}


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("old", "new"),
    [("private", "public"), ("protected", "public"), ("private", "protected")],
)
def test_widening_reported(tmp_path: Path, backend: str, old: str, new: str) -> None:
    kinds = _kinds(tmp_path, old, new, backend)
    assert ChangeKind.FIELD_ACCESS_WIDENED in kinds
    assert ChangeKind.METHOD_ACCESS_WIDENED in kinds
    assert ChangeKind.FIELD_ACCESS_CHANGED not in kinds
    assert ChangeKind.METHOD_ACCESS_CHANGED not in kinds


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_narrowing_not_reported_as_widening(tmp_path: Path, backend: str) -> None:
    kinds = _kinds(tmp_path, "public", "private", backend)
    assert ChangeKind.FIELD_ACCESS_WIDENED not in kinds
    assert ChangeKind.METHOD_ACCESS_WIDENED not in kinds
    assert ChangeKind.FIELD_ACCESS_CHANGED in kinds
    assert ChangeKind.METHOD_ACCESS_CHANGED in kinds
