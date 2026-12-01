"""Exercise the production L4 extractor, linker and comparator on public headers."""

import shutil

import pytest

from abicheck.buildsource.build_evidence import CompileUnit
from abicheck.buildsource.source_diff import diff_source_abi
from abicheck.buildsource.source_extractors.clang import ClangSourceExtractor
from abicheck.buildsource.source_link import link_source_abi


@pytest.mark.integration
@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("#define F(x) (x)", "#define F (x) (x)", "public_macro_value_changed"),
        ("#define F (x) (x)", "#define F(x) (x)", "public_macro_value_changed"),
        ("#define F(x) (x)", "#define F(x)  (x)", None),
        (
            "constexpr int f(){return sizeof(int);}",
            "constexpr int f(){return sizeof(char);}",
            "inline_body_changed",
        ),
        (
            "constexpr int f(){return alignof(int);}",
            "constexpr int f(){return alignof(double);}",
            "inline_body_changed",
        ),
        (
            "struct S{int x; S():x(1){}};",
            "struct S{int x; S():x(2){}};",
            "inline_body_changed",
        ),
        (
            "struct S{int a=0,b=0; S():a(1){}};",
            "struct S{int a=0,b=0; S():b(1){}};",
            "inline_body_changed",
        ),
        (
            "struct S{int a,b; S():a(1),b(2){}};",
            "struct S{int a,b; S():b(2),a(1){}};",
            None,
        ),
    ],
)
def test_public_header_change(tmp_path, old, new, expected):
    compiler = shutil.which("clang++")
    if not compiler:
        pytest.skip("requires clang++")
    extractor = ClangSourceExtractor(clang_bin=compiler, compiler_binary=compiler)
    surfaces = []
    for side, contents in (("old", old), ("new", new)):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(contents)
        src = root / "provider.cpp"
        src.write_text('#include "api.hpp"\n')
        cu = CompileUnit(
            id="provider",
            source=str(src),
            directory=str(root),
            language="CXX",
            standard="c++11",
            argv=[compiler, "-std=c++11", "-c", str(src)],
        )
        tu = extractor.extract(cu, public_header_roots=[str(header)])
        surfaces.append(link_source_abi([tu]))
    assert {change.kind.value for change in diff_source_abi(*surfaces)} == (
        {expected} if expected else set()
    )
