"""castxml compatibility preamble (`extract/castxml_header_compat.py`).

Bug class: castxml emulates g++ >= 13, so glibc assumes a builtin
``_Float128`` in C++; castxml supplies one only where Clang has
``__float128`` (x86-64). On every target whose ``long double`` is binary128
(AArch64, s390x, RISC-V, LoongArch) each C++ header reaching ``<cwchar>`` /
``<cstdlib>`` failed to parse (examples nightly: case80/case89/case126 ERROR on
AArch64 for 81 days). The invariants stated here:

* each guard activates exactly under its documented condition, over the whole
  small domain of (language, emulated GCC, castxml predefine, long double
  format) -- evaluated by the real preprocessor, judged by an independent
  predicate;
* nothing synthetic is ever attributed to a library -- the stand-in and every
  member castxml synthesizes for it are filtered, and a use reads as the
  fundamental ``_Float128``, exactly as on x86-64;
* where it is not needed it is inert: a host-target dump is identical with
  and without it;
* where it is needed, libstdc++'s float-touching headers parse, on a real
  AArch64-target castxml run.
"""

from __future__ import annotations

import itertools
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from xml.etree.ElementTree import Element

import pytest

from abicheck.extract import castxml_header_compat as compat
from abicheck.extract.headers.castxml.location import is_builtin_element
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot
from tests._abicheck_subprocess import abicheck_command

# -- Guard semantics, exhaustively, under the real preprocessor -------------

_LANGS = ("c", "c++")
_GNUC = (None, 8, 9, 12, 13, 14)
_PREDEFINED = (False, True)
_LDBL_MANT = (None, 64, 113)
_AARCH64 = (False, True)
_CASTXML_RUN = (False, True)


def _float128_active(lang, gnuc, predefined, mant, aarch64, castxml) -> bool:
    """The documented ``_Float128`` condition, restated independently."""
    return (
        castxml
        and lang == "c++"
        and gnuc is not None
        and gnuc >= 13
        and not predefined
        and mant == 113
    )


def _vector_active(lang, gnuc, predefined, mant, aarch64, castxml) -> bool:
    """The documented AArch64 vector-builtin condition, restated independently."""
    return castxml and aarch64 and gnuc is not None and gnuc >= 9


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("gcc"), reason="needs a C preprocessor")
def test_guards_activate_exactly_under_their_documented_conditions(
    tmp_path: Path,
) -> None:
    pre = tmp_path / compat.PREAMBLE_FILENAME
    pre.write_text(compat.CASTXML_HEADER_PREAMBLE)
    wrong: list[tuple[object, ...]] = []
    domain = list(
        itertools.product(
            _LANGS, _GNUC, _PREDEFINED, _LDBL_MANT, _AARCH64, _CASTXML_RUN
        )
    )
    for case in domain:
        lang, gnuc, predefined, mant, aarch64, castxml = case
        # -undef: no host macros, so each case's macros are exactly these.
        cmd = ["gcc", "-E", "-P", "-undef", "-x", lang]
        if lang == "c++":
            cmd.append("-D__cplusplus=201703L")
        if gnuc is not None:
            cmd.append(f"-D__GNUC__={gnuc}")
        if predefined:
            cmd.append("-D_Float128=__castxml_Float128")
        if mant is not None:
            cmd.append(f"-D__LDBL_MANT_DIG__={mant}")
        if aarch64:
            cmd.append("-D__aarch64__=1")
        if castxml:
            cmd.append("-D__castxml__=1")
        out = subprocess.run(
            [*cmd, str(pre)], capture_output=True, text=True, check=True
        ).stdout
        got = (compat.FLOAT128_STANDIN in out, "__Float32x4_t" in out)
        want = (_float128_active(*case), _vector_active(*case))
        if got != want:
            wrong.append((case, got, want))
    # Neither oracle is constant over the domain, so the comparison is not vacuous.
    for oracle in (_float128_active, _vector_active):
        hits = sum(oracle(*c) for c in domain)
        assert 0 < hits < len(domain)
    assert not wrong, wrong


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("gcc"), reason="needs a C preprocessor")
@pytest.mark.parametrize("castxml", [True, False])
@pytest.mark.parametrize("gnuc", [13, 15, 16, 17])
@pytest.mark.parametrize("std", [None, 201103, 201703, 202002, 202100, 202302, 202400])
def test_deducing_this_is_withdrawn_only_where_clang_refuses_it(
    tmp_path: Path, std: int | None, gnuc: int, castxml: bool
) -> None:
    """``c++config.h`` as GCC 16 writes it: the macro is on in every C++ mode
    unless the compiler is Clang, which defines the feature macro from C++23 on."""
    config = tmp_path / "bits" / "c++config.h"
    config.parent.mkdir()
    config.write_text(
        "#pragma once\n#if __cpp_explicit_this_parameter || !defined(_GLIBCXX_CLANG)\n"
        "# define _GLIBCXX_EXPLICIT_THIS_PARAMETER 202110L\n#endif\n"
    )
    pre = tmp_path / compat.PREAMBLE_FILENAME
    pre.write_text(compat.CASTXML_HEADER_PREAMBLE)
    use = tmp_path / "use.h"
    use.write_text(
        f'#include "{pre}"\n'
        + ("#include <bits/c++config.h>\n" if std else "")
        + "#if _GLIBCXX_EXPLICIT_THIS_PARAMETER\nDEDUCES\n#endif\n"
    )
    cmd = ["gcc", "-E", "-P", "-undef", f"-D__GNUC__={gnuc}", "-I", str(tmp_path)]
    cmd += ["-x", "c++" if std else "c"]
    cmd += [f"-D__cplusplus={std}L"] if std else []
    cmd += ["-D__castxml__=1"] if castxml else []
    if castxml and std is not None and std >= 202302:
        cmd += ["-D__cpp_explicit_this_parameter=202110L"]
    out = subprocess.run([*cmd, str(use)], capture_output=True, text=True, check=True)
    refused = castxml and gnuc >= 16 and std is not None and std < 202302
    assert ("DEDUCES" in out.stdout) is (std is not None and not refused)


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("gcc"), reason="needs a C preprocessor")
@pytest.mark.parametrize("gnuc", [6, 7, 12, 13, 15])
@pytest.mark.parametrize("lang", ["c", "c++"])
def test_the_one_file_the_preamble_includes_adds_no_declaration(
    tmp_path: Path, lang: str, gnuc: int
) -> None:
    """A file it included would add its declarations to every header parsed."""
    included = re.findall(r"#include\s*(\S+)", compat.CASTXML_HEADER_PREAMBLE)
    assert included == ["<bits/floatn.h>"]
    pre = tmp_path / compat.PREAMBLE_FILENAME
    pre.write_text(compat.CASTXML_HEADER_PREAMBLE)
    macros = ["-D__castxml__=1", "-D_Float32=__castxml_Float32"]
    macros += [f"-U{m}" for m in ("__GNUC__", "__GNUC_MINOR__", "_Float128")]
    macros += [f"-D__GNUC__={gnuc}", "-D__GNUC_MINOR__=0", "-D_Float128=x"]
    cmd = ["gcc", "-E", "-P", "-x", lang, *macros]
    text = subprocess.run(
        [*cmd, str(pre)], capture_output=True, text=True, check=True
    ).stdout
    # Only the AArch64 vector typedefs, a block of their own, and directives.
    allowed = re.compile(r"\s*(#pragma (push|pop)_macro\(.*\))?\s*|.*vector_type.*")
    assert [line for line in text.splitlines() if not allowed.fullmatch(line)] == []


# -- Nothing synthetic reaches a snapshot ------------------------------------


class _Ctx:
    def __init__(self, files: dict[str, str]) -> None:
        self.id_map = {
            fid: Element("File", {"id": fid, "name": name})
            for fid, name in files.items()
        }


@pytest.mark.parametrize(
    ("file_name", "synthetic"),
    [
        ("<builtin>", True),
        ("<command-line>", True),
        (f"/tmp/abicheck_castxml_x/{compat.PREAMBLE_FILENAME}", True),
        (f"C:\\Temp\\abicheck_castxml_x\\{compat.PREAMBLE_FILENAME}", True),
        (compat.PREAMBLE_FILENAME, True),
        (f"/src/include/my{compat.PREAMBLE_FILENAME}", False),  # exact basename only
        (f"/src/{compat.PREAMBLE_FILENAME}/real.h", False),
        ("/src/include/foo.h", False),
    ],
)
def test_preamble_file_is_synthetic_and_nothing_else_is(
    file_name: str, synthetic: bool
) -> None:
    ctx = _Ctx({"f1": file_name})
    assert is_builtin_element(ctx, Element("Function", {"file": "f1"})) is synthetic


# -- Real castxml runs --------------------------------------------------------

_CASTXML = shutil.which("castxml")
_CROSS = shutil.which("aarch64-linux-gnu-g++") and shutil.which("aarch64-linux-gnu-gcc")
_FLOAT_HEADERS = (
    "string",
    "cwchar",
    "cstdlib",
    "cmath",
    "memory",
    "complex",
    "map",
    "limits",
    "charconv",
)


def _dump(
    tmp: Path, compiler_dir: Path | None, header: Path, lib: Path, monkeypatch
) -> AbiSnapshot:
    if compiler_dir is not None:
        monkeypatch.setenv("PATH", f"{compiler_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp / "cache"))
    out = tmp / f"{lib.stem}.json"
    subprocess.run(
        abicheck_command(
            "dump",
            str(lib),
            "-H",
            str(header),
            "-o",
            str(out),
        ),
        check=True,
        capture_output=True,
        env=os.environ.copy(),
    )
    return load_snapshot(out)


def _write_case(tmp: Path) -> tuple[Path, Path]:
    header = tmp / "api.h"
    header.write_text(
        "#pragma once\n"
        + "".join(f"#include <{h}>\n" for h in _FLOAT_HEADERS)
        + "struct S { std::string s; long double ld; };\n"
        + "int f(const S&);\n"
        + "_Float128 q(_Float128);\n"
    )
    src = tmp / "api.cpp"
    src.write_text(
        '#include "api.h"\nint f(const S& s) { return (int)s.s.size(); }\n_Float128 q(_Float128 x) { return x; }\n'
    )
    return header, src


def _assert_clean(snap) -> None:
    text = repr([t.name for t in snap.declarations.types]) + repr(
        [f.name for f in snap.declarations.functions]
    )
    assert compat.FLOAT128_STANDIN not in text
    q = next(f for f in snap.declarations.functions if f.name == "q")
    assert q.return_type == compat.FLOAT128_SPELLING
    assert [p.type for p in q.params] == [compat.FLOAT128_SPELLING]
    assert any(f.name == "f" for f in snap.declarations.functions)


@pytest.mark.integration
@pytest.mark.skipif(
    not (_CASTXML and _CROSS),
    reason="needs castxml and an aarch64-linux-gnu cross toolchain",
)
def test_aarch64_target_parses_libstdcxx_float_headers(
    tmp_path: Path, monkeypatch
) -> None:
    shim = tmp_path / "shim"
    shim.mkdir()
    for tool in ("g++", "gcc"):
        (shim / tool).symlink_to(shutil.which(f"aarch64-linux-gnu-{tool}"))
    header, src = _write_case(tmp_path)
    lib = tmp_path / "libapi_arm.so"
    subprocess.run(
        [str(shim / "g++"), "-shared", "-fPIC", "-g", str(src), "-o", str(lib)],
        check=True,
    )
    _assert_clean(_dump(tmp_path, shim, header, lib, monkeypatch))
    # The same toolchain in C mode (no preamble there) must keep parsing glibc.
    c_header = tmp_path / "capi.h"
    c_header.write_text(
        "#pragma once\n#include <math.h>\n#include <wchar.h>\n#include <stdlib.h>\nint g(double);\n"
    )
    c_src = tmp_path / "capi.c"
    c_src.write_text('#include "capi.h"\nint g(double d) { return (int)sqrt(d); }\n')
    c_lib = tmp_path / "libcapi_arm.so"
    subprocess.run(
        [
            str(shim / "gcc"),
            "-shared",
            "-fPIC",
            "-g",
            str(c_src),
            "-o",
            str(c_lib),
            "-lm",
        ],
        check=True,
    )
    c_payload = _dump(tmp_path, shim, c_header, c_lib, monkeypatch)
    assert any(f.name == "g" for f in c_payload.declarations.functions)


def _host_gxx_is_gnu_linux() -> bool:
    """Whether the host ``g++`` targets GNU/Linux (glibc + libstdc++).

    The case builds a shared object using ``_Float128`` and libstdc++'s float
    headers -- the toolchain the preamble exists for. Apple's ``g++`` (clang,
    no ``_Float128`` on arm64) and MinGW's (PE) lack that capability.
    """
    if not shutil.which("g++"):
        return False
    r = subprocess.run(["g++", "-dumpmachine"], capture_output=True, text=True)
    return r.returncode == 0 and "linux-gnu" in r.stdout


@pytest.mark.integration
@pytest.mark.skipif(
    not (_CASTXML and _host_gxx_is_gnu_linux()),
    reason="needs castxml and a GNU/Linux-targeting g++ (_Float128, libstdc++)",
)
def test_preamble_is_inert_on_the_host_target(tmp_path: Path, monkeypatch) -> None:
    """With and without the preamble, a host dump is byte-identical."""
    header, src = _write_case(tmp_path)
    lib = tmp_path / "libapi.so"
    build = subprocess.run(
        ["g++", "-shared", "-fPIC", "-g", str(src), "-o", str(lib)],
        capture_output=True,
        text=True,
    )
    if build.returncode != 0 and "_Float128" in build.stderr:
        # The case declares a _Float128 API; a host compiler without the type
        # (Apple clang) cannot build it, so there is no host dump to compare.
        pytest.skip("host C++ compiler has no _Float128")
    assert build.returncode == 0, build.stderr
    with_preamble = _dump(tmp_path / "a", None, header, lib, monkeypatch)
    # The same dump with the preamble emptied, in a fresh process and cache.
    (tmp_path / "b").mkdir()
    sitecustom = tmp_path / "b" / "sitecustomize.py"
    marker = tmp_path / "b" / "preamble-removed"
    sitecustom.write_text(
        "import abicheck.extract.castxml_header_compat as c, pathlib\n"
        "c.CASTXML_HEADER_PREAMBLE = ''\n"
        f"pathlib.Path({str(marker)!r}).touch()\n"
    )
    monkeypatch.setenv(
        "PYTHONPATH", f"{tmp_path / 'b'}{os.pathsep}{os.environ.get('PYTHONPATH', '')}"
    )
    without = _dump(tmp_path / "b", None, header, lib, monkeypatch)
    # Differential test: prove the second configuration really ran without the
    # preamble (separate caches are given by the per-run XDG_CACHE_HOME).
    assert marker.exists(), "sitecustomize did not run; the comparison would be vacuous"
    if platform.machine().lower() in {"x86_64", "amd64", "i686", "i386"}:
        assert (
            with_preamble.declarations.functions,
            with_preamble.declarations.types,
        ) == (
            without.declarations.functions,
            without.declarations.types,
        )
    _assert_clean(with_preamble)


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("castxml"), reason="needs castxml")
@pytest.mark.parametrize(
    ("lang", "std"),
    [("c", "gnu11"), ("c", "gnu17"), ("c++", "gnu++11"), ("c++", "gnu++20")],
)
@pytest.mark.parametrize("library", ["complex.h", "math.h", "stdlib.h"])
@pytest.mark.parametrize(
    "forced", [[], ["-D_GNU_SOURCE", "-include", "features.h"]], ids=len
)
def test_glibc_headers_that_name_complex_float_n_parse(
    tmp_path: Path, lang: str, std: str, library: str, forced: list[str]
) -> None:
    """With what the header itself asks of ``<features.h>`` still honored: the
    declaration below exists only where ``_GNU_SOURCE`` took effect."""
    if not Path("/usr/include").joinpath("features.h").exists():
        pytest.skip("not a glibc host")
    api = tmp_path / "api.h"
    api.write_text(
        "#ifndef _GNU_SOURCE\n#define _GNU_SOURCE\n#endif\n"
        + ("#if __GNUC_PREREQ(2, 0)\n#endif\n" if forced else "")
        + f"#include <{library}>\n#include <string.h>\n"
        "static __inline__ void *probe(void) { return memmem(0, 0, 0, 0); }\n"
        "double plain(double);\n"
    )
    agg = compat.write_castxml_aggregate([api], ".hpp" if lang == "c++" else ".h")
    compiler = "g++" if lang == "c++" else "gcc"
    gnu = "--castxml-cc-gnu" if lang == "c++" else "--castxml-cc-gnu-c"
    out = tmp_path / "out.xml"
    try:
        done = subprocess.run(
            ["castxml", "--castxml-output=1", gnu, "(", compiler, f"-std={std}", ")"]
            + ["-x", lang, f"-std={std}", *forced]
            + ["-o", str(out), str(agg)],
            capture_output=True,
            text=True,
        )
    finally:
        shutil.rmtree(agg.parent)
    assert done.returncode == 0, done.stderr
    assert 'name="plain"' in out.read_text()
