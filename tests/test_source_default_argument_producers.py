"""Default-argument edits read the same through both L4 producers.

Bug class (2026-12-05): the default-argument detector split the extractors'
joined spelling on every comma, so a default containing one (a call, a
string literal) or an unnamed parameter misaligned the parameters. The unit
domain in ``test_source_default_argument_semantics`` feeds hand-written
spellings; this test runs the real producers (castxml and clang) on real
headers and then the comparison, so a change in either producer's spelling
cannot drift from what the detector parses. The oracle is the per-parameter
C++ rule written into each case.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.buildsource.build_evidence import CompileUnit
from abicheck.buildsource.source_abi import SourceAbiSurface
from abicheck.buildsource.source_diff import diff_source_abi
from abicheck.buildsource.source_extractors.castxml import CastxmlSourceExtractor
from abicheck.buildsource.source_extractors.clang import ClangSourceExtractor
from abicheck.checker_policy import ChangeKind as K

pytestmark = pytest.mark.integration

_PRE = "int g(int, int);\n"
_BASE = 'void f(const char* s = "a,b=2", int x = g(1, 2), int = 1\'000);\n'

_CASES = [
    # (new declaration, expected kinds) -- the old side is always _BASE.
    (_BASE, set()),
    (
        'void f(const char* s = "a,b=3", int x = g(1, 2), int = 1\'000);\n',
        {K.DEFAULT_ARGUMENT_CHANGED},
    ),
    (
        'void f(const char* s = "a,b=2", int x = g(2, 1), int = 1\'000);\n',
        {K.DEFAULT_ARGUMENT_CHANGED},
    ),
    (
        'void f(const char* s = "a,b=2", int x = g(1, 2), int = 7);\n',
        {K.DEFAULT_ARGUMENT_CHANGED},
    ),
    (
        "void f(const char* s, int x = g(1, 2), int = 1'000);\n",
        {K.PARAM_DEFAULT_VALUE_REMOVED},
    ),
    ("void f(const char* s, int x, int = 1'000);\n", {K.PARAM_DEFAULT_VALUE_REMOVED}),
    ("void f(const char* s, int x, int);\n", {K.PARAM_DEFAULT_VALUE_REMOVED}),
    ('void f(const char* t = "a,b=2", int y = g(1, 2), int z = 1\'000);\n', set()),
    (
        "void f(const char* s, int x = g(1, 3), int = 1'000);\n",
        {K.PARAM_DEFAULT_VALUE_REMOVED, K.DEFAULT_ARGUMENT_CHANGED},
    ),
]


def _surface(extractor, decl: str, root: Path) -> SourceAbiSurface:
    root.mkdir()
    header = root / "api.h"
    header.write_text("#pragma once\n" + _PRE + decl)
    src = root / "api.cpp"
    src.write_text('#include "api.h"\n')
    cu = CompileUnit(
        id=f"cu://{root.name}", source=str(src), language="CXX", standard="c++17"
    )
    tu = extractor.extract(cu, public_header_roots=[str(header)], target_id="t://l")
    fns = [e for e in tu.functions if e.qualified_name.endswith("f")]
    assert len(fns) == 1, [e.qualified_name for e in tu.functions]
    return SourceAbiSurface(reachable_declarations=fns)


@pytest.fixture(params=["castxml", "clang"])
def extractor(request):
    ex = (
        CastxmlSourceExtractor()
        if request.param == "castxml"
        else ClangSourceExtractor()
    )
    if not ex.available():
        pytest.skip(f"{request.param} not installed")
    return ex


@pytest.mark.parametrize(("new", "expected"), _CASES)
def test_producer_spelling_reaches_the_language_rule(
    extractor, new: str, expected: set[K], tmp_path: Path
) -> None:
    old = _surface(extractor, _BASE, tmp_path / "old")
    changes = diff_source_abi(old, _surface(extractor, new, tmp_path / "new"))
    assert {c.kind for c in changes} == expected
