"""A template's body fingerprint does not see the instantiations clang nests in it.

Bug class (2026-12-05): clang lists every explicit instantiation and
specialization inside the ``*TemplateDecl`` beside the pattern, and the whole
node was hashed, so adding ``template long tpi<long>(long);`` reported
``template_body_changed`` on an untouched template. The oracle is the source
text itself: each case pairs two translation units whose template *pattern* is
identical (only instantiations differ) or differs (the pattern was edited).
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from abicheck.buildsource.source_extractors.clang_nodes import _subtree_hash

pytestmark = pytest.mark.integration

_FN = "template<class T> T tpi(T v) { return v + 1; }\n"
_FN_EDITED = "template<class T> T tpi(T v) { return v + 2; }\n"
_REC = "template<class T> struct S { T x; };\n"
_REC_EDITED = "template<class T> struct S { T x; T y; };\n"

_CASES = [
    # (old, new, pattern changed?)
    (_FN, _FN + "template int tpi<int>(int);\n", False),
    (
        _FN + "template int tpi<int>(int);\n",
        _FN + "template long tpi<long>(long);\n",
        False,
    ),
    (_FN, _FN + "extern template int tpi<int>(int);\n", False),
    (_FN, _FN + "template<> int tpi<int>(int v) { return 0; }\n", False),
    (_FN, _FN_EDITED + "template int tpi<int>(int);\n", True),
    (_REC, _REC + "template struct S<int>;\n", False),
    (_REC, _REC + "template<> struct S<char> { int z; };\n", False),
    (_REC, _REC_EDITED + "template struct S<int>;\n", True),
]


def _template_hash(source: str, tmp_path) -> str:
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("clang++ not installed")
    src = tmp_path / "t.cpp"
    src.write_text(source)
    out = subprocess.run(
        [clang, "-std=c++17", "-fsyntax-only", "-Xclang", "-ast-dump=json", str(src)],
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    nodes = [
        n
        for n in json.loads(out)["inner"]
        if str(n.get("kind", "")).endswith("TemplateDecl")
        and n.get("name") in ("tpi", "S")
    ]
    assert len(nodes) == 1
    return _subtree_hash(nodes[0], file=str(src))


@pytest.mark.parametrize(("old", "new", "changed"), _CASES)
def test_template_hash_follows_the_pattern_only(
    old: str, new: str, changed: bool, tmp_path
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert (
        _template_hash(old, tmp_path / "a") != _template_hash(new, tmp_path / "b")
    ) == changed
