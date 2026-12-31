"""Every clang AST pass must parse GCC's own headers.

GCC >= 11 headers (unconditionally GCC's ``omp.h``) use the deallocator form
``__attribute__((__malloc__ (dealloc)))``, which clang rejects as a hard
error. A run that puts a GCC resource directory on the include path -- which
any castxml-compatible setup does -- used to lose the whole semantic header
graph to it, silently. The fix is one define carried by every AST pass, and
never by a macro pass.
"""

from __future__ import annotations

import glob
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck._compiler_options import (
    CLANG_GCC_HEADER_COMPAT_DEFINES,
    clang_ast_dump_tail,
)
from abicheck.buildsource.build_evidence import CompileUnit


def _unit() -> CompileUnit:
    return CompileUnit(id="u", source="a.c", argv=["cc", "-c", "a.c"], language="C")


class TestEveryAstBuilderCarriesTheShim:
    def test_tail(self) -> None:
        tail = clang_ast_dump_tail("x.h")
        assert tail[-1] == "x.h"
        for d in CLANG_GCC_HEADER_COMPAT_DEFINES:
            assert d in tail

    def test_l2_header_command(self) -> None:
        from abicheck.extract.headers.ast_config import _build_clang_header_command

        for force_cpp in (False, True):
            cmd = _build_clang_header_command(
                "clang", "gnu", [], Path("agg.h"), force_cpp=force_cpp
            )
            assert set(CLANG_GCC_HEADER_COMPAT_DEFINES) <= set(cmd)
            assert cmd[-1] == "agg.h"

    def test_l4_ast_command_but_not_macro_command(self) -> None:
        from abicheck.buildsource.source_extractors.clang_command import (
            build_clang_command,
            build_clang_macro_command,
        )

        ast_cmd = build_clang_command(_unit(), Path("a.c"))
        macro_cmd = build_clang_macro_command(_unit(), Path("a.c"))
        assert set(CLANG_GCC_HEADER_COMPAT_DEFINES) <= set(ast_cmd)
        # A define on a -E -dM/-dD pass would be recorded as the TU's own macro.
        assert not set(CLANG_GCC_HEADER_COMPAT_DEFINES) & set(macro_cmd)

    def test_shared_ast_dump_carries_the_compat_defines(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from abicheck.buildsource import clang_ast_run
        from abicheck.buildsource.source_extractors.clang_command import (
            build_clang_command,
        )

        seen: list[list[str]] = []

        def fake_run(cmd, **_k):
            seen.append(list(cmd))
            raise OSError("stop")

        monkeypatch.setattr(clang_ast_run.deadline, "run_bounded", fake_run)
        cmd = build_clang_command(_unit(), Path("a.c"))
        dump = clang_ast_run.dump_tu_ast(cmd, cwd=None, timeout=5, unit_label="a.c")
        assert dump.ast is None
        assert dump.stage == clang_ast_run.STAGE_RUN
        assert len(seen) == 1
        assert set(CLANG_GCC_HEADER_COMPAT_DEFINES) <= set(seen[0])


_GCC_OMP = sorted(glob.glob("/usr/lib/gcc/*/*/include/omp.h"))


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang") is None, reason="clang not installed")
@pytest.mark.skipif(not _GCC_OMP, reason="no GCC omp.h on this host")
@pytest.mark.parametrize("lang", ["c", "c++"])
def test_real_gcc_omp_h_parses_and_keeps_declarations(
    tmp_path: Path, lang: str
) -> None:
    omp = Path(_GCC_OMP[-1])
    hdr = tmp_path / "t.h"
    hdr.write_text("#include <omp.h>\n#include <stdlib.h>\n")
    base = ["clang", "-x", lang, "-I", str(omp.parent)]
    bare = subprocess.run(
        [*base, "-fsyntax-only", str(hdr)], capture_output=True, text=True
    )
    fixed = subprocess.run(
        [*base, *clang_ast_dump_tail(str(hdr))], capture_output=True, text=True
    )
    # Negative control: when this clang still rejects GCC's deallocator
    # form, that rejection is the only thing the shim changes.
    if bare.returncode != 0:
        assert "__malloc__" in bare.stderr, bare.stderr
    assert fixed.returncode == 0, fixed.stderr
    names: set[str] = set()

    def walk(n: dict) -> None:
        if isinstance(n.get("name"), str):
            names.add(n["name"])
        for c in n.get("inner", []) or []:
            walk(c)

    walk(json.loads(fixed.stdout))
    assert {"omp_alloc", "omp_free", "malloc"} <= names


_SIZED = "-fsized-deallocation"


@pytest.mark.parametrize(
    ("cc", "options", "cpp", "expected"),
    [
        ("clang", (), True, [_SIZED]),
        ("clang", ("-std=c++14",), True, [_SIZED]),
        ("clang", ("-std=gnu++20",), True, [_SIZED]),
        ("clang", ("-std=c++11",), True, []),
        ("clang", ("-std=gnu++98",), True, []),
        ("clang", ("-fno-sized-deallocation",), True, ["-fno-sized-deallocation"]),
        ("clang", (_SIZED,), True, [_SIZED]),
        # What a response file holds is unknown, so it is not overridden.
        ("clang", ("-std=c++17", "@flags.rsp"), True, []),
        # Clang rejects a module or PCH file built under the other setting.
        ("clang", ("-fmodule-file=m=m.pcm",), True, []),
        ("clang", ("-fmodule-file=m.pcm",), True, []),
        ("clang", ("-fprebuilt-module-path=pcms",), True, []),
        ("clang", ("-include-pch", "a.pch"), True, []),
        ("clang", ("-Xclang", "-include-pch", "-Xclang", "a.pch"), True, []),
        # A module map, or the switch alone, reads no file built before.
        ("clang", ("-fmodules", "-fmodule-map-file=m"), True, [_SIZED]),
        ("clang", (), False, []),
        ("clang-cl", (), True, []),
    ],
)
def test_l2_declares_the_sized_deallocation_gcc_does(
    cc: str, options: tuple[str, ...], cpp: bool, expected: list[str]
) -> None:
    from abicheck.extract.headers.ast_config import _build_clang_header_command

    cmd = _build_clang_header_command(
        cc, "gnu", [], Path("agg.h"), force_cpp=cpp, gcc_option_tokens=options
    )
    assert [a for a in cmd if a.endswith("sized-deallocation")] == expected
    assert cmd[-1] == "agg.h"


@pytest.mark.parametrize("suffix", ["pch", "gch"])
@pytest.mark.parametrize(
    ("content", "expected"),
    [(b"CPCH\1", []), (b"gpchC014", [_SIZED]), (None, [_SIZED])],
    ids=["clang", "gcc", "absent"],
)
def test_a_pch_clang_loads_for_an_include_keeps_its_settings(
    tmp_path: Path, suffix: str, content: bytes | None, expected: list[str]
) -> None:
    from abicheck.extract.headers.ast_config import _build_clang_header_command

    prefix = tmp_path / "prefix.h"
    prefix.write_text("int a;\n")
    if content is not None:
        (tmp_path / f"prefix.h.{suffix}").write_bytes(content)
    options = ("-include", str(prefix))
    cmd = _build_clang_header_command(
        "clang", "gnu", [], Path("a.h"), force_cpp=True, gcc_option_tokens=options
    )
    assert [a for a in cmd if a.endswith("sized-deallocation")] == expected


@pytest.mark.skipif(shutil.which("clang++") is None, reason="clang not installed")
@pytest.mark.parametrize("suffix", ["pch", "gch"])
def test_a_header_parses_with_the_pch_of_its_forced_include(
    tmp_path: Path, suffix: str
) -> None:
    from abicheck.extract.headers.ast_config import _build_clang_header_command

    prefix, header = tmp_path / "prefix.h", tmp_path / "a.hpp"
    prefix.write_text("struct P {};\n")
    header.write_text("P make();\n")
    pch = f"{prefix}.{suffix}"
    make = ["clang++", "-std=c++17", "-x", "c++-header", str(prefix), "-o", pch]
    subprocess.run(make, check=True)
    options = ("-std=c++17", "-include", str(prefix))
    cmd = _build_clang_header_command(
        "clang++", "gnu", [], header, force_cpp=True, gcc_option_tokens=options
    )
    done = subprocess.run(cmd, capture_output=True, text=True)
    assert "in PCH file" not in done.stderr


@pytest.mark.parametrize(
    ("argv", "language", "expected"),
    [
        (["g++", "-c", "a.cpp"], "CXX", [_SIZED]),
        (["g++", "-std=c++11", "-c", "a.cpp"], "CXX", []),
        # A clang that built the unit answered for itself.
        (["clang++", "-c", "a.cpp"], "CXX", []),
        (["gcc", "-c", "a.c"], "C", []),
    ],
)
def test_l4_declares_the_sized_deallocation_the_unit_had(
    argv: list[str], language: str, expected: list[str]
) -> None:
    from abicheck.buildsource.source_extractors.clang_command import (
        build_clang_command,
    )

    unit = CompileUnit(id="u", source=argv[-1], argv=argv, language=language)
    unit.compiler = argv[0]
    unit.standard = "c++11" if "-std=c++11" in argv else ""
    cmd = build_clang_command(unit, Path(argv[-1]))
    assert [a for a in cmd if a.endswith("sized-deallocation")] == expected


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang") is None, reason="clang not installed")
@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")
def test_a_header_gcc_accepts_for_its_sized_delete_parses(tmp_path: Path) -> None:
    from abicheck.extract.headers.ast_config import _build_clang_header_command

    hdr = tmp_path / "t.hpp"
    hdr.write_text(
        "#include <new>\n"
        "inline void release(void* p, std::size_t n) {\n"
        "  ::operator delete(p, n, std::align_val_t{64});\n}\n"
    )
    gcc = ["g++", "-std=c++17", "-fsyntax-only", "-x", "c++", str(hdr)]
    assert subprocess.run(gcc, capture_output=True).returncode == 0
    cmd = _build_clang_header_command(
        "clang", "gnu", [], hdr, force_cpp=True, gcc_option_tokens=("-std=c++17",)
    )
    done = subprocess.run(cmd, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[:2000]
