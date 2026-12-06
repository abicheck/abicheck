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

from abicheck._compiler_options import SOURCE_AST_PARSE_FLAGS, clang_ast_dump_tail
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


@pytest.fixture(params=[None, "x86_64-pc-windows-msvc"], ids=["host", "msvc"])
def target(request) -> str | None:
    """The host triple, and MSVC's, whose clang delays template body parsing."""
    return request.param


def _template_hash(source: str, tmp_path, target: str | None = None) -> str:
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("clang++ not installed")
    src = tmp_path / "t.cpp"
    src.write_text(source)
    out = subprocess.run(
        [
            clang,
            *([f"--target={target}"] if target else []),
            "-std=c++17",
            *SOURCE_AST_PARSE_FLAGS,
            *clang_ast_dump_tail(str(src)),
        ],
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
    old: str, new: str, changed: bool, target: str | None, tmp_path
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert (
        _template_hash(old, tmp_path / "a", target)
        != _template_hash(new, tmp_path / "b", target)
    ) == changed


#: The asserted key is an Itanium name, so the dump is pinned to an Itanium
#: target whatever the host clang defaults to (an MSVC triple on Windows).
_ITANIUM = "x86_64-pc-linux-gnu"


def _inline_bodies(source: str, tmp_path) -> dict[str, str]:
    """The extractor's inline-body fingerprints of a public header."""
    from abicheck.buildsource.build_evidence import CompileUnit
    from abicheck.buildsource.source_extractors.clang import source_abi_from_clang_ast

    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("clang++ not installed")
    header = tmp_path / "api.h"
    header.write_text(source)
    ast = json.loads(
        subprocess.run(
            [
                clang,
                f"--target={_ITANIUM}",
                "-std=c++17",
                "-fsyntax-only",
                "-x",
                "c++",
                "-Xclang",
                "-ast-dump=json",
                str(header),
            ],
            capture_output=True,
            check=True,
            text=True,
        ).stdout
    )
    for node in ast["inner"]:  # clang spells the file only on the first node
        if isinstance(node.get("loc"), dict):
            node["loc"]["file"] = "include/api.h"
    cu = CompileUnit(
        id="cu://x",
        source="x.cpp",
        language="CXX",
        standard="c++17",
        target_triple=_ITANIUM,
    )
    tu = source_abi_from_clang_ast(ast, cu, ["include/"], "target://l")
    return {e.mangled_name: e.body_hash for e in tu.inline_bodies}


@pytest.mark.parametrize("edited", [False, True])
def test_an_explicit_specialization_body_stays_observable(
    edited: bool, tmp_path
) -> None:
    """Dropping specializations from the template hash loses nothing: a full
    specialization is its own inline body, fingerprinted on its own."""
    spec = "template<> inline int f<int>(int v) {{ return {}; }}\n"
    base = "template<class T> inline int f(T v) { return 0; }\n"
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    old = _inline_bodies(base + spec.format(1), tmp_path / "a")
    new = _inline_bodies(base + spec.format(2 if edited else 1), tmp_path / "b")
    assert "_Z1fIiEiT_" in old
    assert (old["_Z1fIiEiT_"] != new["_Z1fIiEiT_"]) == edited
