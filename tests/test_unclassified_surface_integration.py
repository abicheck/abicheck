"""ADR-096 D3 on a real build: an unexplained ELF fact becomes a finding.

The same source built with and without ``-fstack-protector-all`` differs in
``elf.has_stack_canary``, which no detector reports. With
``assurance.unclassified_surface`` the comparison must name that field as an
``UNCLASSIFIED_SURFACE_CHANGE``; without it, no such finding appears.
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

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF .so files"),
    pytest.mark.skipif(shutil.which("gcc") is None, reason="gcc unavailable"),
]

_SOURCE = """
#include <string.h>
int fill(char *out, const char *in) {
    char buf[64];
    strcpy(buf, in);
    strcpy(out, buf);
    return (int)strlen(buf);
}
"""


def _snapshot(tmp: Path, flag: str, version: str):  # type: ignore[no-untyped-def]
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "lib.c").write_text(_SOURCE)
    so = tmp / "liblib.so"
    subprocess.run(
        ["gcc", "-O0", "-shared", "-fPIC", flag, "-o", str(so), str(tmp / "lib.c")],
        check=True,
        capture_output=True,
    )
    return dump(so, [], version=version)


def test_stack_canary_change_is_reported_only_when_opted_in(tmp_path: Path) -> None:
    old = _snapshot(tmp_path / "old", "-fno-stack-protector", "1")
    new = _snapshot(tmp_path / "new", "-fstack-protector-all", "2")
    assert old.elf is not None and new.elf is not None
    assert (old.elf.has_stack_canary, new.elf.has_stack_canary) == (False, True)

    def kinds(**kw: bool) -> dict[str, ChangeKind]:
        result = compare_snapshots(old, new, **kw)
        return {c.symbol: c.kind for c in result.changes}

    assert ChangeKind.UNCLASSIFIED_SURFACE_CHANGE not in kinds().values()
    assert (
        kinds(surface_residual=True).get("binary#elf.has_stack_canary")
        == ChangeKind.UNCLASSIFIED_SURFACE_CHANGE
    )
