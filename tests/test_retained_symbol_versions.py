# SPDX-License-Identifier: Apache-2.0
"""A new signature under a new default symbol version, the old version kept.

Oracle for the integration cases: a client built against the old library, run
with each library. It keeps its answer exactly when the new library still
defines ``f@V1`` as the old function.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.compare.retained_versions import grade_retained_versions
from abicheck.diff_helpers import make_change
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import AbiSnapshot
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from tests import _lane_compare as lanes
from tests._integration_platform import LINUX_ONLY

V1 = "V1 { global: f; local: *; };\n"
V1_V2 = V1 + "V2 { global: f; } V1;\n"
SYMVER = '__asm__(".symver f1,f@V1"); __asm__(".symver f2,f@@V2");\n'
CLIENT = (
    '#include "lib.h"\n#include <stdio.h>\nint main(void){printf("%d\\n",(int)f(-3));}'
)

#: name: (new header, new source, new version script, client keeps, verdict)
CASES = {
    "parameter_added": (
        "int f(int a, int *b);",
        SYMVER + "int f1(int a){return a;}\n"
        "int f2(int a, int *b){return b ? a + *b : a * 7;}",
        V1_V2,
        True,
        "API_BREAK",
    ),
    "return_changed": (
        "double f(int a);",
        SYMVER + "int f1(int a){return a;}\ndouble f2(int a){return a * 2.5;}",
        V1_V2,
        True,
        "API_BREAK",
    ),
    # The old version is an alias of the new function.
    "one_function_two_versions": (
        "double f(int a);",
        '__asm__(".symver f2,f@V1"); __asm__(".symver f3,f@@V2");\n'
        'double f3(int a){return a * 2.5;}\ndouble f2(int) __attribute__((alias("f3")));',
        V1_V2,
        False,
        "BREAKING",
    ),
    # The default version itself changed.
    "same_version": (
        "double f(int a);",
        "double f(int a){return a * 2.5;}",
        V1,
        False,
        "BREAKING",
    ),
}


@LINUX_ONLY
@pytest.mark.parametrize("name", CASES)
@pytest.mark.integration
def test_old_client_decides_the_grade(name: str, tmp_path: Path) -> None:
    header, source, script, keeps, verdict = CASES[name]
    sides = []
    for side, h, c, m in (
        ("old", "int f(int a);", "int f(int a){return a;}", V1),
        ("new", header, source, script),
    ):
        (tmp_path / f"{side}.map").write_text(m, encoding="utf-8")
        link = (f"-Wl,--version-script={tmp_path / side}.map",)
        sides.append(lanes.build_side(tmp_path / side, h, c, link=link))
    before, after = lanes.client_output((sides[0], sides[1]), CLIENT, tmp_path)
    assert before == "-3"
    assert (after == before) is keeps
    for lane in lanes.HEADER_LANES:
        result = lanes.compare_sides(*sides, lane)
        assert result.verdict == verdict, (lane, result)
        assert ("soname_bump_recommended" in result.kinds) is (not keeps)


def _symbol(version: str, default: bool, **fields: object) -> ElfSymbol:
    return ElfSymbol(name="f", version=version, is_default=default, **fields)


def _snapshot(*symbols: ElfSymbol) -> AbiSnapshot:
    versions = sorted({s.version for s in symbols if s.version})
    elf = ElfMetadata(symbols=list(symbols), versions_defined=versions)
    return AbiSnapshot(library="l.so", version="1", elf=elf)


OLD = _snapshot(_symbol("V1", True, size=8))


@pytest.mark.parametrize(
    ("new", "graded"),
    [
        ((_symbol("V1", False, size=8), _symbol("V2", True, size=16)), True),
        (
            (
                _symbol("V1", False, size=8, value_alignment=16),
                _symbol("V2", True, size=8, value_alignment=64),
            ),
            True,
        ),
        (
            (
                _symbol("V1", False, size=8, code_hash="aa"),
                _symbol("V2", True, size=8, code_hash="bb"),
            ),
            True,
        ),
        # Nothing tells the two entries apart: they may be one function.
        ((_symbol("V1", False, size=8), _symbol("V2", True, size=8)), False),
        # An unknown fact is not a difference.
        ((_symbol("V1", False, size=0), _symbol("V2", True, size=8)), False),
        # The old version is gone, or still the default.
        ((_symbol("V2", True, size=16),), False),
        ((_symbol("V1", True, size=16),), False),
        # Another version than the one built callers ask for.
        ((_symbol("V0", False, size=8), _symbol("V2", True, size=16)), False),
        ((), False),
    ],
)
def test_only_a_distinct_kept_version_lowers_the_grade(new, graded: bool) -> None:
    change = make_change(ChangeKind.FUNC_RETURN_CHANGED, symbol="f", name="f")
    grade_retained_versions([change], OLD, _snapshot(*new))
    assert change.effective_verdict == (Verdict.API_BREAK if graded else None)


def test_an_unversioned_old_library_keeps_the_break() -> None:
    old = _snapshot(_symbol("", True, size=8))
    new = _snapshot(_symbol("V1", False, size=8), _symbol("V2", True, size=16))
    change = make_change(ChangeKind.FUNC_RETURN_CHANGED, symbol="f", name="f")
    grade_retained_versions([change], old, new)
    assert change.effective_verdict is None


def test_a_removal_is_never_regraded() -> None:
    new = _snapshot(_symbol("V1", False, size=8), _symbol("V2", True, size=16))
    change = make_change(ChangeKind.FUNC_REMOVED, symbol="f", description="gone")
    grade_retained_versions([change], OLD, new)
    assert change.effective_verdict is None


@pytest.mark.known_gap_canary
def test_a_type_behind_a_new_version_keeps_its_break() -> None:
    new = _snapshot(_symbol("V1", False, size=8), _symbol("V2", True, size=16))
    change = make_change(ChangeKind.TYPE_SIZE_CHANGED, symbol="s", description="s")
    change.affected_symbols = ["f"]
    grade_retained_versions([change], OLD, new)
    assert change.effective_verdict is None
