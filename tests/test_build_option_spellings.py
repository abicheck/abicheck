# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Popular build options, in every spelling a compile command gives them.

Two commands that set the same thing must compare equal whatever they are
spelled with, and a changed option must be reported by what it can do to a
consumer. The expected effects below are the compilers' own, measured with
icpx 2026.2, GCC 13 and clang-cl 18, not read from the module under test.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
import warnings
from pathlib import Path

import pytest
from _abicheck_subprocess import abicheck_command

from abicheck.buildsource import build_diff_link_options
from abicheck.buildsource.adapters.adapter_shared import (
    derive_build_options,
    effective_language,
    extract_abi_relevant_flags,
    sources_from_argv,
)
from abicheck.buildsource.adapters.link_commands import output_from_argv
from abicheck.buildsource.build_diff import (
    check_header_parse_drift,
    diff_build_evidence,
)
from abicheck.buildsource.build_evidence import (
    BuildEvidence,
    BuildOption,
    CompileUnit,
    LinkUnit,
)
from abicheck.buildsource.header_compile_context import resolve_header_compile_context
from abicheck.buildsource.per_file_options import settle_per_file_options
from abicheck.buildsource.recaptured_options import recaptured
from abicheck.buildsource.source_extractors.compile_action import parse_gnu_operands
from abicheck.buildsource.source_extractors.compile_invocation import strip_launchers
from abicheck.errors import HeaderCompileContextAmbiguousError
from abicheck.extract import openmp_header, target_cpu
from abicheck.extract.target_cpu import known_target_cpu
from abicheck.model.execution_cache import clear_all_caches
from abicheck.model.intel_options import (
    COMPILER_LAUNCHERS,
    gnu_target_argv,
    intel_isa_flags,
    openmp_option,
    openmp_parse_flags,
)
from abicheck.model.target_isa import parse_producer_target_isa

ICPX = shutil.which("icpx")


def _evidence(*commands: list[str], captured: bool = True) -> BuildEvidence:
    units = [
        CompileUnit(id=f"cu://{i}", source="a.cpp", language="CXX", argv=argv)
        for i, argv in enumerate(commands)
    ]
    for unit in units if captured else []:
        unit.abi_relevant_flags = extract_abi_relevant_flags(unit.argv)
    return BuildEvidence(compile_units=units, build_options=derive_build_options(units))


def _compile(*flags: str, cc: str = "icpx", captured: bool = True) -> BuildEvidence:
    stop = "/c" if cc.endswith("cl") else "-c"
    return _evidence([cc, *flags, stop, "a.cpp"], captured=captured)


def _link(*flags: str, linker: str = "icpx", out: str = "libx.so") -> BuildEvidence:
    argv = [linker, "-shared", *flags, "a.o", "-o", out]
    if linker == "link.exe":
        argv = [linker, "/DLL", *flags, "a.obj", f"/OUT:{out}"]
    return BuildEvidence(
        link_units=[LinkUnit(id=f"link://{out}", output=out, linker_argv=argv)]
    )


def _findings(old: BuildEvidence, new: BuildEvidence) -> set[tuple[str, str]]:
    return {(c.kind.name, c.symbol) for c in diff_build_evidence(old, new)}


RISK = "ABI_RELEVANT_BUILD_FLAG_CHANGED"
NOTE = "BUILD_CONTEXT_CHANGED"


# -- Intel target options ----------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "msvc", "expected"),
    [
        (["-xCORE-AVX512"], False, ["-march=skylake-avx512"]),
        (["-x", "CORE-AVX512"], False, ["-march=skylake-avx512"]),
        (["-xcore-avx512"], False, ["-march=skylake-avx512"]),
        (["-xHost"], False, ["-march=native"]),
        (["-xSAPPHIRERAPIDS"], False, ["-march=sapphirerapids"]),
        (["-xNEWCPU9000"], False, ["-march=newcpu9000"]),
        (["/QxCORE-AVX512"], True, ["-march=skylake-avx512"]),
        (["-QxHost"], True, ["-march=native"]),
        (["/arch:CORE-AVX512"], True, ["-march=skylake-avx512"]),
        (["-arch:AVX2"], True, ["/arch:AVX2"]),
        (["/arch:AVX512"], True, ["/arch:AVX512"]),
        (["-axCORE-AVX512"], False, ["-axCORE-AVX512"]),
        (["-xAVX2"], False, ["-march=haswell"]),
        (["-xavx2"], False, ["-march=haswell"]),
        (["-xx86-64-v3"], False, ["-march=x86-64-v3"]),
        # -fast means -xHost and -ipo, whatever the order.
        (["-fast"], False, ["-fast", "-flto", "-march=native"]),
        (["-march=haswell", "-fast"], False, ["-fast", "-flto", "-march=native"]),
        (["-fast", "-march=haswell"], False, ["-fast", "-flto", "-march=native"]),
        (
            ["-xAVX2", "-fast", "-no-ipo"],
            False,
            ["-fast", "-fno-lto", "-march=haswell"],
        ),
        (["/fast"], True, ["/fast", "-flto", "-march=native"]),
        # A feature flag holds over a CPU spelled as features, on either side.
        (
            ["-mno-avx512f", "-xCOMMON-AVX512"],
            False,
            [*intel_isa_flags("COMMON-AVX512"), "-mno-avx512f"],
        ),
        # An operand is not an option.
        (["-MF", "-xHOST"], False, ["-MF", "-xHOST"]),
    ],
)
def test_intel_target_reads_as_its_gnu_spelling(flags, msvc, expected):
    assert gnu_target_argv(flags, msvc=msvc) == expected


#: Token to the CPU it selects; ``None`` leaves the CPU alone.
_CPU_TOKENS = {
    "-xCORE-AVX512": "skylake-avx512",
    "-xCORE-AVX2": "haswell",
    "-march=haswell": "haswell",
    "-march=x86-64": "x86-64",
    "-axCORE-AVX512": None,
    "-mno-avx512f": None,
    "-O2": None,
}


@pytest.mark.parametrize("length", [1, 2, 3])
def test_last_cpu_option_wins_and_features_survive(length):
    for argv in itertools.product(_CPU_TOKENS, repeat=length):
        if not any(a.startswith("-x") for a in argv):
            continue  # commands with no Intel option are left as they are
        chosen = [cpu for a in argv if (cpu := _CPU_TOKENS[a])]
        got = gnu_target_argv(list(argv))
        assert [g for g in got if g.startswith("-march=")] == [f"-march={chosen[-1]}"]
        rest = [a for a in argv if _CPU_TOKENS[a] is None]
        assert [g for g in got if not g.startswith("-march=")] == rest


@pytest.mark.parametrize(
    "language", ["c", "c++", "c++-header", "objective-c++", "assembler", "ir", "none"]
)
def test_a_language_is_not_a_cpu(language):
    assert intel_isa_flags(language) is None
    assert gnu_target_argv(["-x", language]) == ["-x", language]


@pytest.mark.parametrize("option", [["-xCORE-AVX512"], ["-x", "CORE-AVX512"]])
def test_a_cpu_is_not_a_language(option):
    argv = ["icpx", *option, "-c", "a.c", "b.o"]
    assert effective_language(argv, "a.c") == "C"
    assert sources_from_argv(argv, accept_forced_language=True) == ["a.c"]
    link = parse_gnu_operands([*option, "a.c", "b.o", "-shared", "-o", "x.so"])
    assert [(o.source, o.language) for o in link.operands] == [("a.c", "c")]
    assert link.link_inputs == ("b.o",)
    # The language in force before the option stays in force after it.
    forced = ["icpx", "-x", "c++", *option, "-c", "generated"]
    assert effective_language(forced, "generated") == "CXX"
    assert sources_from_argv(forced, accept_forced_language=True) == ["generated"]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ([], ["-xCORE-AVX512"], {(RISK, "build-option:-march")}),
        (["-march=skylake-avx512"], ["-xCORE-AVX512"], set()),
        (["-xCORE-AVX512"], ["-march=haswell", "-xCORE-AVX512"], set()),
        ([], ["-axCORE-AVX512"], {(NOTE, "build-option:-ax")}),
        ([], ["-ipo"], {("LTO_MODE_CHANGED", "build-option:lto")}),
        ([], ["-qopenmp"], {(NOTE, "build-option:-fopenmp")}),
        (["-fopenmp"], ["-qopenmp"], set()),
        ([], ["-qopenmp", "-qno-openmp"], set()),
        ([], ["-qopenmp", "-fno-openmp"], {(NOTE, "build-option:-fopenmp")}),
        ([], ["-fopenmp=libgomp"], set()),
        (["-xAVX2"], ["-xCORE-AVX2"], set()),
        (["-march=haswell"], ["-xCORE-AVX2"], set()),
        (["-xAVX10.1"], ["-xAVX10.2"], {(RISK, "build-option:-march")}),
        ([], ["-fp-model=precise"], {(NOTE, "build-option:-fp-model")}),
        (["-fp-model", "strict"], ["-fp-model=strict"], set()),
        ([], ["-qopt-zmm-usage=high"], {(NOTE, "build-option:-qopt-zmm-usage")}),
        ([], ["-qopt-report=3"], set()),
    ],
)
def test_intel_option_change(old, new, expected):
    assert _findings(_compile(*old), _compile(*new)) == expected


def test_a_baseline_captured_before_the_option_was_known_is_not_a_change():
    old = _compile("-xCORE-AVX512", captured=False)
    assert old.build_options == []
    assert _findings(old, _compile("-xCORE-AVX512")) == set()
    assert _findings(old, _compile("-xCORE-AVX2")) == {(RISK, "build-option:-march")}


def test_recorded_command_line_names_the_intel_target():
    producer = "Intel(R) oneAPI DPC++/C++ Compiler clang --intel -x {} -O2 a.cpp"
    isa = parse_producer_target_isa(producer.format("CORE-AVX512"))
    assert isa is not None and isa.arch == "skylake-avx512"
    assert parse_producer_target_isa(producer.format("c++")) is None


# -- MSVC-style options ------------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (["/QxCORE-AVX512"], {(RISK, "build-option:-march")}),
        (["/QaxCORE-AVX512"], {(NOTE, "build-option:/Qax")}),
        (["/GL"], {("LTO_MODE_CHANGED", "build-option:lto")}),
        (["/GL", "/GL-"], set()),
        (["/openmp"], {(NOTE, "build-option:-fopenmp")}),
        (["/Qopenmp", "/Qopenmp-"], set()),
        (["/fp:precise"], {(NOTE, "build-option:/fp")}),
        (["/volatile:iso"], {(NOTE, "build-option:/volatile")}),
        (["/guard:cf"], {(NOTE, "build-option:/guard:cf")}),
        (["-guard:cf"], {(NOTE, "build-option:/guard:cf")}),
        (["/Qspectre"], {(NOTE, "build-option:/Qspectre")}),
        (["/GS-"], {(NOTE, "build-option:/GS")}),
        (["/W4", "/nologo", "/Foa.obj"], set()),
        (["/openmp:llvm"], set()),
        (["/Qopt-zmm-usage:high"], {(NOTE, "build-option:/Qopt-zmm-usage")}),
        (["/Qopt-prefetch-"], {(NOTE, "build-option:/Qopt-prefetch")}),
        (["/Qopt-report:3", "/Qpar-report:1"], set()),
        (["-fprofile-generate"], {(NOTE, "build-option:-fprofile-generate")}),
    ],
)
def test_msvc_option_change(flags, expected):
    old, new = _compile(cc="clang-cl"), _compile(*flags, cc="clang-cl")
    assert _findings(old, new) == expected


def test_msvc_words_mean_nothing_to_a_gnu_driver():
    assert _findings(_compile(cc="g++"), _compile("/GS-", "/fp:x", cc="g++")) == set()


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (["/LTCG"], {"/LTCG"}),
        (["/ltcg:incremental"], {"/LTCG"}),
        (["/LTCG:OFF"], set()),
        (["/GUARD:CF"], {"/GUARD:CF"}),
        (["/GUARD:NO"], set()),
        (["/CETCOMPAT"], {"/CETCOMPAT"}),
        # On unless turned off.
        (["/DYNAMICBASE"], set()),
        (["/DYNAMICBASE:NO"], {"/DYNAMICBASE"}),
        (["-nxcompat:no"], {"/NXCOMPAT"}),
        (["/OPT:REF,ICF"], {"/OPT:REF", "/OPT:ICF"}),
        (["/HIGHENTROPYVA", "/LARGEADDRESSAWARE"], set()),
        (["/MACHINE:X86", "/LARGEADDRESSAWARE"], {"/LARGEADDRESSAWARE"}),
        (["/HIGHENTROPYVA:NO"], {"/HIGHENTROPYVA"}),
    ],
)
def test_msvc_link_option_change(flags, expected):
    old = _link(linker="link.exe", out="x.dll")
    new = _link(*flags, linker="link.exe", out="x.dll")
    assert _findings(old, new) == {(NOTE, f"link-option:{k}") for k in expected}


# -- link options ------------------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (["-static-libstdc++"], {(NOTE, "-static-libstdc++")}),
        (["-static-libgcc"], {(NOTE, "-static-libgcc")}),
        (["-static-libgcc", "-shared-libgcc"], set()),
        (["-static-intel"], {(NOTE, "-static-intel")}),
        (["-Wl,--exclude-libs,ALL"], {(NOTE, "--exclude-libs")}),
        (["-Wl,--exclude-libs=ALL"], {(NOTE, "--exclude-libs")}),
        (["-Xlinker", "--exclude-libs", "-Xlinker", "ALL"], {(NOTE, "--exclude-libs")}),
        (["-Wl,-Bsymbolic-functions"], {(RISK, "-Bsymbolic")}),
        (["-Wl,-Bsymbolic"], {(RISK, "-Bsymbolic")}),
        (["-Wl,-Bsymbolic,-Bno-symbolic"], set()),
        (["-Wl,--gc-sections"], {(NOTE, "--gc-sections")}),
        # The linker takes one dash or two, and joins -z to its keyword.
        (["-Wl,--Bsymbolic-functions"], {(RISK, "-Bsymbolic")}),
        (["-Wl,-exclude-libs,ALL"], {(NOTE, "--exclude-libs")}),
        (["-Wl,-hash-style=sysv"], {(NOTE, "--hash-style")}),
        (["-Wl,-znow"], {(NOTE, "-z now")}),
        # A driver reads this as -B <dir>.
        (["-Bsymbolic"], set()),
        (["-Xlinker", "-Bsymbolic"], {(RISK, "-Bsymbolic")}),
        (["-shared-intel", "-qopenmp-link=dynamic"], set()),
        (["-static-openmp", "-qopenmp-link=dynamic"], {(NOTE, "-qopenmp-link")}),
        (["-Wl,-z,now"], {(NOTE, "-z now")}),
        (["-Wl,-z,relro,-z,now"], {(NOTE, "-z now"), (NOTE, "-z relro")}),
        (["-L/opt/lib", "-lfoo", "-Wl,-rpath,/x"], set()),
    ],
)
def test_link_option_change(flags, expected):
    want = {(kind, f"link-option:{key}") for kind, key in expected}
    assert _findings(_link(), _link(*flags)) == want
    assert _findings(_link(*flags), _link()) == want


def test_link_option_in_a_command_that_also_compiles():
    def one_step(*flags: str) -> BuildEvidence:
        return _evidence(["g++", "-shared", *flags, "a.cpp", "-o", "libx.so"])

    assert _findings(one_step(), one_step("-static-libstdc++")) == {
        (NOTE, "link-option:-static-libstdc++")
    }


def test_a_side_without_link_evidence_establishes_nothing():
    linked = _link("-static-libstdc++", "-Wl,-Bsymbolic")
    assert _findings(BuildEvidence(), linked) == set()
    assert _findings(linked, BuildEvidence()) == set()


def test_link_options_are_compared_library_by_library():
    def build(a: list[str], b: list[str]) -> BuildEvidence:
        both = _link(*a, out="liba.so")
        both.link_units += _link(*b, out="libb.so").link_units
        return both

    static = ["-static-libgcc"]
    # The same set of options overall, moved from one library to the other.
    assert _findings(build(static, []), build([], static)) == {
        (NOTE, "link-option:-static-libgcc@liba.so"),
        (NOTE, "link-option:-static-libgcc@libb.so"),
    }


def test_a_version_in_the_name_is_not_another_library():
    old, new = _link(out="libx.so.1"), _link("-static-intel", out="libx.so.2")
    assert _findings(old, new) == {(NOTE, "link-option:-static-intel")}
    assert _findings(old, _link("-static-intel", out="liby.so")) == set()


@pytest.mark.parametrize("one_step", [False, True])
def test_libraries_with_one_name_are_told_apart_by_directory(one_step):
    """Neither the order of the build nor an added sibling is a change."""

    def build(root: str, *libraries: tuple[str, str]) -> BuildEvidence:
        ev = BuildEvidence()
        for folder, flag in libraries:
            out = f"{root}/{folder}/plugin.so"
            argv = ["g++", "-shared", *([flag] if flag else []), "p.cpp", "-o", out]
            if one_step:
                ev.compile_units.append(CompileUnit(id=out, source="p.cpp", argv=argv))
            else:
                ev.link_units += [LinkUnit(id=out, output=out, linker_argv=argv)]
        return ev

    a, b = ("a", ""), ("b", "-Wl,-Bsymbolic")
    for libraries in ([a, b], [b, a], [b], [a]):
        for others in ([a, b], [b, a]):
            assert _findings(build("/old", *others), build("/new", *libraries)) == set()
    changed = build("/new", a, ("b", ""))
    assert _findings(build("/old", b, a), changed) == {
        (RISK, "link-option:-Bsymbolic@b/plugin.so")
    }


def test_a_target_recorded_twice_is_reported_once():
    def build(*flags: str) -> BuildEvidence:
        whole = ["g++", "-shared", *flags, "a.o", "-o", "libp.so.1.2"]
        return BuildEvidence(
            link_units=[
                LinkUnit(id="1", target_id="p", output="libp.so", linker_argv=[*flags]),
                LinkUnit(
                    id="2", target_id="p", output="libp.so.1.2", linker_argv=whole
                ),
            ]
        )

    assert _findings(build(), build("-static-libgcc")) == {
        (NOTE, "link-option:-static-libgcc")
    }


# -- a baseline from a release that read fewer options -----------------------


@pytest.mark.parametrize(
    ("argv", "stored"),
    [
        (["icpx", "-xCORE-AVX512", "-c"], []),
        (["icpx", "-march=haswell", "-xCORE-AVX512", "-c"], ["-march=haswell"]),
        (["icx-cl", "/arch:CORE-AVX2", "/c"], ["/arch:CORE-AVX2"]),
    ],
)
def test_one_build_captured_by_two_releases_is_one_build(argv, stored):
    old, new = _evidence([*argv, "a.cpp"]), _evidence([*argv, "a.cpp"])
    old.compile_units[0].abi_relevant_flags = stored
    old.build_options = derive_build_options(old.compile_units)
    assert _findings(old, new) == _findings(new, old) == set()
    # Its headers were read for another processor, and that is said.
    said = check_header_parse_drift(new, headers_parsed_with_context=True, old=old)
    assert [c.symbol for c in said] == ["header-parse:context@old"]
    assert not check_header_parse_drift(new, headers_parsed_with_context=True, old=new)
    # A real change is still seen through the old capture.
    moved = _evidence(["icpx", "-xSSE4.2", "-c", "a.cpp"])
    assert (RISK, "build-option:-march") in _findings(old, moved)


# -- options that change no ABI ----------------------------------------------


@pytest.mark.parametrize(
    "flag",
    [
        "-mtune=haswell",
        "-fomit-frame-pointer",
        "-fno-omit-frame-pointer",
        "-mprefer-vector-width=256",
        "-mno-red-zone",
    ],
)
def test_tuning_is_recorded_as_a_compatible_change(flag):
    kinds = {k for k, _ in _findings(_compile(), _compile(flag))}
    assert kinds == {NOTE}
    option = BuildOption(flag.partition("=")[0], flag, abi_relevant=True)
    evidence = BuildEvidence(build_options=[option])
    assert not check_header_parse_drift(evidence, headers_parsed_with_context=False)


@pytest.mark.parametrize("flag", ["-march=haswell", "-mavx2", "-m32", "-mcmodel=large"])
def test_target_options_stay_a_risk(flag):
    assert {k for k, _ in _findings(_compile(), _compile(flag))} == {RISK}


# -- _OPENMP in the header parse ---------------------------------------------


def _openmp_context(tmp_path: Path, *commands: list[str]) -> tuple[str, ...]:
    header = tmp_path / "p.h"
    header.write_text("struct P { int a; };\n")
    units = []
    for i, argv in enumerate(commands):
        source = tmp_path / f"{i}.cpp"
        source.write_text('#include "p.h"\n')
        units.append(
            CompileUnit(
                id=f"cu://{i}",
                source=str(source),
                directory=str(tmp_path),
                language="CXX",
                argv=[*argv, str(source)],
                abi_relevant_flags=extract_abi_relevant_flags(argv),
            )
        )
    context = resolve_header_compile_context(
        BuildEvidence(compile_units=units), [header]
    ).context
    assert context is not None
    return context.gcc_option_tokens


def test_openmp_reaches_the_header_parse(tmp_path):
    openmp, plain = ["icpx", "-qopenmp", "-c"], ["icpx", "-c"]
    assert "-D_OPENMP=202011" in _openmp_context(tmp_path, openmp)
    assert not any("OPENMP" in t for t in _openmp_context(tmp_path, plain))
    gnu = _openmp_context(tmp_path, ["g++", "-fopenmp", "-c"])
    assert "-D_OPENMP=201511" in gnu
    # The macro only: Clang rejects some pragmas that GCC accepts.
    assert "-fopenmp" not in gnu
    # Sources that disagree do not make the header ambiguous.
    mixed = _openmp_context(tmp_path, openmp, plain)
    assert not any("OPENMP" in t for t in mixed)


def test_a_header_that_tests_openmp_under_mixed_sources_is_named(tmp_path):
    header = tmp_path / "q.h"
    header.write_text("#ifdef _OPENMP\n#endif\n")
    units = [
        CompileUnit(id=f"cu://{i}", source="x.cpp", argv=argv)
        for i, argv in enumerate((["g++", "-fopenmp"], ["g++"]))
    ]
    with pytest.warns(UserWarning, match="disagree on OpenMP"):
        settle_per_file_options(units, [header])


@pytest.mark.parametrize(
    ("per_file", "warns"),
    [
        ([["-flto"], []], False),
        ([["-mtune=haswell"], ["-mtune=skylake"]], False),
        ([["-xCORE-AVX512"], ["-xCORE-AVX2"], []], True),
        ([["-mavx2"], ["-mno-avx512f", "-march=haswell"]], True),
    ],
)
def test_options_set_per_file_leave_one_header_context(tmp_path, per_file, warns):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        tokens = _openmp_context(
            tmp_path, *(["icpx", "-m64", *flags, "-c"] for flags in per_file)
        )
    assert "-m64" in tokens
    assert not any(f in tokens for flags in per_file for f in flags)
    assert not any(t.startswith("-march=") for t in tokens)
    assert [("different processors" in str(w.message)) for w in caught] == [
        True
    ] * warns


def test_an_abi_option_set_per_file_is_still_ambiguous(tmp_path):
    with pytest.raises(HeaderCompileContextAmbiguousError):
        _openmp_context(tmp_path, ["g++", "-m32", "-c"], ["g++", "-m64", "-c"])


def test_a_header_that_tests_the_processor_has_no_single_context(tmp_path):
    header = tmp_path / "isa.h"
    header.write_text("#ifdef __AVX512F__\n#endif\n")
    units = [
        CompileUnit(id=f, source="x.cpp", argv=["g++", f], abi_relevant_flags=[f])
        for f in ("-mavx2", "-march=skylake-avx512")
    ]
    settled, _ = settle_per_file_options(units, [header])
    assert [u.abi_relevant_flags for u in settled] == [
        ["-mavx2"],
        ["-march=skylake-avx512"],
    ]


def test_a_parse_without_omp_h_drops_the_macro_and_says_so(monkeypatch):
    monkeypatch.setattr(openmp_header, "_omp_header_directory", lambda compiler: None)
    with pytest.warns(UserWarning, match=r"no omp\.h was found"):
        got = openmp_header.with_omp_header(["clang", "-D_OPENMP=201511"], "clang")
    assert got == ["clang"]
    assert openmp_header.with_omp_header(["clang", "-O2"], "clang") == ["clang", "-O2"]


# -- against the compilers themselves ----------------------------------------


def _macros(cc: str, *flags: str) -> set[str]:
    run = subprocess.run(
        [cc, *flags, "-dM", "-E", "-xc++", "/dev/null"],
        capture_output=True,
        text=True,
        check=True,
    )
    return {
        line
        for line in run.stdout.splitlines()
        if not any(w in line for w in ("__tune", "INTEL", "__corei7"))
    }


@pytest.mark.integration
@pytest.mark.skipif(ICPX is None, reason="needs icpx")
@pytest.mark.parametrize(
    "code",
    ["HOST", "CORE-AVX512", "CORE-AVX2", "AVX", "SSE4.2", "SSE4.1", "SSSE3", "SSE3"]
    + [
        "AVX2",
        "avx2",
        "COMMON-AVX512",
        "HASWELL",
        "x86-64-v3",
        "AVX10.1",
        "ATOM_SSE4.2",
    ]
    + ["ICELAKE", "KABYLAKE", "SAPPHIRERAPIDS", "ALDERLAKE"],
)
def test_translation_defines_what_icpx_defines(code):
    flags = intel_isa_flags(code)
    assert flags is not None
    assert _macros("icpx", f"-x{code}") == _macros("icpx", *flags)


@pytest.mark.integration
@pytest.mark.skipif(ICPX is None, reason="needs icpx")
def test_openmp_state_matches_icpx():
    switches = ["-qopenmp", "-qno-openmp", "-fopenmp", "-fno-openmp", "-fno-iopenmp"]
    switches += ["-fopenmp=libgomp", "-fopenmp=libomp"]
    for argv in itertools.product(switches, repeat=2):
        defined = any("define _OPENMP " in m for m in _macros("icpx", *argv))
        assert (openmp_option(argv) is not None) is defined, argv


@pytest.mark.integration
@pytest.mark.parametrize(
    "cpu", ["arrowlake", "diamondrapids", "novalake", "core-avx10-2"]
)
def test_a_cpu_newer_than_the_header_compiler_keeps_its_vector_width(cpu):
    """The stand-in is accepted, and defines nothing the real processor lacks."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        command = known_target_cpu([f"-march={cpu}", "-mno-avx512vnni"], "g++")
    macros = _macros("g++", *command)
    if command[0] != f"-march={cpu}":
        assert [f"-march={cpu}" in str(w.message) for w in caught] == [True]
    has = {m.split()[1] for m in macros}
    assert ("__AVX512F__" in has) is (cpu != "arrowlake")
    assert "__AVX2__" in has and "__AVX512VNNI__" not in has


def test_a_known_cpu_is_never_replaced():
    command = ["-O2", "-march=haswell", "-mno-avx"]
    assert known_target_cpu(command, "no-such-compiler") == command
    # A compiler that does not run says nothing about the processor.
    assert known_target_cpu(["-march=novalake"], "no-such-compiler") == [
        "-march=novalake"
    ]


_GATED_HEADER = """
#ifdef _OPENMP
#include <omp.h>
#endif
struct Packet {
  int head;
#ifdef __AVX2__
  alignas(32)
#endif
  int lane[8];
#ifdef _OPENMP
  omp_lock_t lock;
#endif
};
extern "C" unsigned long packet_size(const Packet *);
"""


@pytest.mark.integration
@pytest.mark.parametrize(
    ("flags", "verdict", "option"),
    [
        (["-fopenmp"], "BREAKING", "build-option:-fopenmp"),
        (["-mavx2"], "BREAKING", "build-option:-mavx2"),
        (["-static-libstdc++"], "COMPATIBLE", "link-option:-static-libstdc++"),
        (["-mtune=haswell"], "COMPATIBLE", "build-option:-mtune"),
    ],
)
def test_layout_behind_a_build_option_is_compared(tmp_path, flags, verdict, option):
    """The public workflow: two real builds of one source, compared with build data."""
    for side, extra in (("old", []), ("new", flags)):
        root = tmp_path / side
        root.mkdir()
        (root / "p.h").write_text(_GATED_HEADER)
        (root / "p.cpp").write_text(
            '#include "p.h"\n'
            "unsigned long packet_size(const Packet *p) { return sizeof *p; }\n"
        )
        command = ["g++", "-shared", "-fPIC", *extra, "p.cpp", "-o", "libp.so"]
        subprocess.run(command, cwd=root, check=True)
        entry = {"directory": str(root), "file": "p.cpp", "arguments": command}
        (root / "compile_commands.json").write_text(json.dumps([entry]))
        dump = "dump libp.so -H p.h --build-info . --depth build -o s.json"
        subprocess.run(
            abicheck_command(*dump.split()), cwd=root, check=True, capture_output=True
        )
    snapshots = [tmp_path / "old" / "s.json", tmp_path / "new" / "s.json"]
    run = subprocess.run(
        abicheck_command("compare", *snapshots, "-o", "json=-"),
        capture_output=True,
        text=True,
    )
    report = json.loads(run.stdout)
    assert report["verdict"] == verdict
    assert option in {c["symbol"] for c in report["changes"]}


# -- defects a review reproduced --------------------------------------------


@pytest.mark.parametrize(
    ("argv", "macro"),
    [
        (["mpicxx", "-fopenmp"], ["-D_OPENMP=201511"]),
        (["/usr/bin/x86_64-linux-gnu-g++", "-fopenmp"], ["-D_OPENMP=201511"]),
        (["mpiicpx", "-qopenmp"], ["-D_OPENMP=202011"]),
        (["ccache", "clang++-18", "-fopenmp"], ["-D_OPENMP=202011"]),
        (["env", "A=1", "/opt/bin/icpx", "-qopenmp"], ["-D_OPENMP=202011"]),
        (["clang++", "-fopenmp", "-fopenmp-version=45"], ["-D_OPENMP=201511"]),
        (["clang++", "-fopenmp", "-fopenmp-version=50"], ["-D_OPENMP=201811"]),
        (["g++", "-fopenmp", "-U_OPENMP"], []),
    ],
)
def test_the_openmp_macro_is_the_one_the_build_compiler_defines(argv, macro):
    assert openmp_parse_flags(argv, msvc=False) == macro


@pytest.mark.parametrize(
    "text",
    [
        "#ifndef __SHAPE_H__\n#define __SHAPE_H__\n#endif",
        "#ifndef __AVX_UTILS_H__\n#endif",
        "// never through __AVX512F__",
        "/* __AVX2__\n   __AVX512F__ */",
        "#ifdef __ARM_NEON\n#endif",
    ],
)
def test_a_name_that_only_looks_like_a_processor_macro_is_no_ambiguity(tmp_path, text):
    (tmp_path / "p.h").write_text(text)
    units = [
        CompileUnit(id=str(f), source="x.cpp", abi_relevant_flags=f)
        for f in ([], ["-march=skylake-avx512"])
    ]
    with pytest.warns(UserWarning, match="different processors"):
        settled, _ = settle_per_file_options(units, [tmp_path / "p.h"])
    assert [u.abi_relevant_flags for u in settled] == [[], []]


@pytest.mark.parametrize("macro", ["__AVX512F__", "__BIGGEST_ALIGNMENT__"])
def test_a_macro_used_in_a_declaration_keeps_the_ambiguity(tmp_path, macro):
    (tmp_path / "p.h").write_text(f"struct alignas({macro}) P {{ int a; }};")
    units = [
        CompileUnit(id=f, source="x.cpp", abi_relevant_flags=[f])
        for f in ("-mavx2", "-mavx512f")
    ]
    settled, _ = settle_per_file_options(units, [tmp_path / "p.h"])
    assert [u.abi_relevant_flags for u in settled] == [["-mavx2"], ["-mavx512f"]]


def test_one_processor_spelled_in_two_orders_is_kept(tmp_path):
    spellings = (["-mavx2", "-mfma"], ["-mfma", "-mavx2"], ["-mfma", "-mavx2", "-mfma"])
    units = [
        CompileUnit(id=str(f), source="x.cpp", abi_relevant_flags=["-fPIC", *f])
        for f in spellings
    ]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        settled, _ = settle_per_file_options(units, [])
    flags = [u.abi_relevant_flags for u in settled]
    assert flags == [["-fPIC", "-mavx2", "-mfma"]] * 3
    # The order matters between a feature and its negation.
    clash = [
        CompileUnit(id=str(f), source="x.cpp", abi_relevant_flags=f)
        for f in (["-mavx2", "-mno-avx2"], ["-mno-avx2", "-mavx2"])
    ]
    with pytest.warns(UserWarning, match="different processors"):
        settle_per_file_options(clash, [])


def test_mixed_openmp_is_named_when_a_nested_header_tests_it(tmp_path):
    (tmp_path / "inc").mkdir()
    (tmp_path / "p.h").write_text('#include "a.h"\n#include <b.h>\n')
    (tmp_path / "a.h").write_text('#include "p.h"\n')
    (tmp_path / "inc" / "b.h").write_text("#ifdef _OPENMP\n#endif\n")
    units = [
        CompileUnit(id=str(i), source="x.cpp", argv=argv, include_paths=["inc"])
        for i, argv in enumerate((["g++", "-fopenmp"], ["g++"]))
    ]
    for unit in units:
        unit.directory = str(tmp_path)
    with pytest.warns(UserWarning, match="disagree on OpenMP"):
        settle_per_file_options(units, [tmp_path / "p.h"])
    (tmp_path / "inc" / "b.h").write_text("// _OPENMP\n")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        settle_per_file_options(units, [tmp_path / "p.h"])


def _parser(monkeypatch, *known: str, cross: bool = False) -> list[tuple[str, ...]]:
    """A stand-in x86 compiler that knows only the *known* processors."""
    asked: list[tuple[str, ...]] = []

    def reads(compiler, *flags):
        asked.append(flags)
        cpus = [f[7:] for f in flags if f.startswith("-march=")]
        native = not cross or "--target=x86_64-linux-gnu" in flags or not cpus
        return native and all(cpu in known for cpu in cpus)

    monkeypatch.setattr(target_cpu, "compiler_reads", reads)
    clear_all_caches()
    return asked


def test_a_processor_nobody_has_a_stand_in_for_is_left_out(monkeypatch):
    _parser(monkeypatch, "haswell")
    with pytest.warns(UserWarning, match="march=futurelake"):
        got = known_target_cpu(["-O2", "-march=futurelake", "-mavx2"], "cxx")
    assert got == ["-O2", "-mavx2"]
    # The wrong architecture must still fail in the parser.
    arm = ["-march=armv8-a"]
    assert known_target_cpu(arm, "cxx") == arm


def test_a_cross_compiler_is_asked_about_its_target(monkeypatch):
    _parser(monkeypatch, "sierraforest", cross=True)
    command = ["--target=x86_64-linux-gnu", "-march=sierraforest"]
    assert known_target_cpu(command, "aarch64-clang++") == command


@pytest.mark.integration
@pytest.mark.skipif(ICPX is None, reason="needs icpx")
@pytest.mark.parametrize("cpu", ["pantherlake", "wildcatlake", "clearwaterforest"])
def test_a_stand_in_defines_nothing_the_real_processor_lacks(cpu):
    def names(command):
        return {m.split()[1] for m in _macros("icpx", *command)}

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        stand_in = known_target_cpu([f"-march={cpu}"], "g++")
    extra = names(stand_in) - names([f"-march={cpu}"])
    tuning = re.compile(r"__(?:tune_)?\w*(?:lake|mont|forest|core)\w*__", re.I)
    assert {m for m in extra if not tuning.fullmatch(m)} == set()


def test_libraries_with_one_relative_name_are_told_apart_by_directory():
    def build(*sides: tuple[str, list[str]]) -> BuildEvidence:
        return BuildEvidence(
            compile_units=[
                CompileUnit(
                    id=folder,
                    source="p.cpp",
                    directory=f"/x/{folder}",
                    argv=["g++", "-shared", *flags, "p.cpp", "-o", "plugin.so"],
                )
                for folder, flags in sides
            ]
        )

    a, b, plain = ("a", []), ("b", ["-Wl,-Bsymbolic"]), ("b", [])
    assert _findings(build(a, b), build(b, a)) == set()
    assert _findings(build(a, plain), build(a, b)) == {
        (RISK, "link-option:-Bsymbolic@b/plugin.so")
    }


@pytest.mark.parametrize(
    ("before", "after", "same"),
    [
        ("libx-1.2.so", "libx-1.3.so", True),
        ("libx.1.dylib", "libx.2.dylib", True),
        ("x-1.dll", "x-2.dll", True),
        ("libx-1.2.so", "liby-1.2.so", False),
    ],
)
def test_a_version_inside_the_name_is_not_another_library(before, after, same):
    found = _findings(_link(out=before), _link("-Wl,-Bsymbolic", out=after))
    assert found == ({(RISK, "link-option:-Bsymbolic")} if same else set())


def test_an_exact_name_is_paired_before_one_without_its_version():
    def build(flag: str, *names: str) -> BuildEvidence:
        return BuildEvidence(
            link_units=[
                LinkUnit(
                    id=n,
                    output=f"/o/{n}",
                    linker_argv=["g++", "-shared", *([flag] * n.startswith("libg-2"))],
                )
                for n in names
            ]
        )

    names = ("libg-1.0.so", "libg-2.0.so")
    flag = "-static-libgcc"
    assert _findings(build(flag, *names), build(flag, *reversed(names))) == set()


def test_msvc_link_fragments_are_read_without_the_linker():
    """The CMake File API records the fragments of a link step alone."""

    def build(*flags: str) -> BuildEvidence:
        unit = LinkUnit(id="x", output="x.dll", target_id="x")
        unit.linker_argv = ["/machine:x64", *flags, "kernel32.lib"]
        return BuildEvidence(link_units=[unit])

    found = _findings(build(), build("/LTCG", "/GUARD:CF", "/DYNAMICBASE:NO"))
    assert found == {
        (NOTE, f"link-option:{k}") for k in ("/LTCG", "/GUARD:CF", "/DYNAMICBASE")
    }


@pytest.mark.parametrize(
    ("before", "after", "key"),
    [
        (["g++"], ["g++", "-fopenmp-simd"], "-fopenmp-simd"),
        (
            ["clang++", "-fopenmp"],
            ["clang++", "-fopenmp", "-fopenmp-targets=nvptx64"],
            "-fopenmp-targets",
        ),
        (
            ["cl", "/c", "/fp:precise", "/fp:except-"],
            ["cl", "/c", "/fp:fast", "/fp:except-"],
            "/fp",
        ),
    ],
)
def test_a_switch_beside_another_is_not_hidden_by_it(before, after, key):
    old, new = _evidence([*before, "a.cpp"]), _evidence([*after, "a.cpp"])
    assert _findings(old, new) == {(NOTE, f"build-option:{key}")}


def _as_captured_before(ev: BuildEvidence, stored: list[list[str]]) -> BuildEvidence:
    for unit, flags in zip(ev.compile_units, stored, strict=True):
        unit.abi_relevant_flags = flags
    ev.build_options = derive_build_options(ev.compile_units)
    return ev


@pytest.mark.parametrize(
    ("argv", "stored", "after", "symbol"),
    [
        (
            ["-march=haswell", "-xCORE-AVX512"],
            ["-march=haswell"],
            ["-march=haswell"],
            "-march",
        ),
        (["-xCORE-AVX512"], [], [], "-march"),
        (["-ipo"], [], [], "lto"),
    ],
)
def test_a_dropped_option_an_old_baseline_missed_is_seen(argv, stored, after, symbol):
    old = _as_captured_before(_evidence(["icpx", *argv, "-c", "a.cpp"]), [stored])
    new = _evidence(["icpx", *after, "-c", "a.cpp"])
    assert f"build-option:{symbol}" in {s for _, s in _findings(old, new)}


def test_another_targets_unread_option_is_no_change():
    def build() -> BuildEvidence:
        units = [
            CompileUnit(id=t, source="a.cpp", target_id=f"target://{t}", argv=argv)
            for t, argv in (
                ("lib", ["icpx", "-c", "a.cpp"]),
                ("bench", ["icpx", "-xCORE-AVX512", "-ipo", "-c", "b.cpp"]),
            )
        ]
        return BuildEvidence(compile_units=units, library_targets=["target://lib"])

    new = recaptured(_as_captured_before(build(), [[], []]))
    old = _as_captured_before(build(), [[], []])
    assert {o.scope for o in new.build_options} == {"other-targets"}
    assert _findings(old, new) == _findings(new, old) == set()
    # The library's headers were never parsed for the bench's processor.
    assert not check_header_parse_drift(new, headers_parsed_with_context=True, old=old)


def test_a_kernel_for_one_processor_does_not_ask_for_a_new_dump():
    def build() -> BuildEvidence:
        return _evidence(
            ["icpx", "-c", "a.cpp"], ["icpx", "-xCORE-AVX512", "-c", "b.cpp"]
        )

    old = _as_captured_before(build(), [[], []])
    assert not check_header_parse_drift(
        build(), headers_parsed_with_context=True, old=old
    )


def test_options_that_no_command_carries_stay_compared():
    def build(*extra: BuildOption) -> BuildEvidence:
        ev = _evidence(["icpx", "-xCORE-AVX2", "-c", "a.cpp"])
        ev.build_options += extra
        return ev

    option = BuildOption("-mfma", "-mfma", True)
    assert (RISK, "build-option:-mfma") in _findings(build(), build(option))


def test_many_libraries_are_paired_in_one_pass(monkeypatch):
    """Pairing 1000 libraries by comparing every two took 20 seconds."""
    calls = 0
    real = build_diff_link_options._path

    def counted(unit):
        nonlocal calls
        calls += 1
        return real(unit)

    monkeypatch.setattr(build_diff_link_options, "_path", counted)

    def build(root: str, n: int) -> BuildEvidence:
        argv = ["g++", "-shared", "p.cpp"]
        return BuildEvidence(
            link_units=[
                LinkUnit(id=str(i), output=f"{root}/{i}/p.so", linker_argv=argv)
                for i in range(n)
            ]
        )

    counts = []
    for n in (20, 40):
        calls = 0
        assert _findings(build("/a", n), build("/b", n)) == set()
        counts.append(calls)
    assert counts[1] <= 2 * counts[0]


@pytest.mark.parametrize(
    ("named", "after_link", "library"),
    [
        (["/Fex.dll"], [], "x.dll"),
        (["/Fe:x.dll"], [], "x.dll"),
        (["/Fe:", "x.dll"], [], "x.dll"),
        (["-Fex"], [], "x.dll"),
        (["/Fex.dll"], ["/OUT:bin\\y.dll"], "y.dll"),
        (["/Foobj\\a.obj"], ["/out:y.dll"], "y.dll"),
        (["/Foobj\\a.obj"], [], "a.dll"),
        ([], [], "a.dll"),
    ],
)
def test_msvc_command_that_compiles_and_links_names_its_library(
    named, after_link, library
):
    """``cl /LD a.cpp /link …`` is the only record of the link step."""

    def build(*flags: str) -> BuildEvidence:
        argv = ["cl", "/LD", "a.cpp", *named, "/link", *after_link, *flags]
        other = ["cl", "/LD", "b.cpp", "/Feother.dll", "/link"]
        return BuildEvidence(
            compile_units=[
                CompileUnit(
                    id=argv[2], source=argv[2], argv=argv, output=output_from_argv(argv)
                )
                for argv in (argv, other)
            ]
        )

    found = _findings(build(), build("/GUARD:CF", "/CETCOMPAT", "/DYNAMICBASE:NO"))
    assert found == {
        (NOTE, f"link-option:{k}@{library}")
        for k in ("/GUARD:CF", "/CETCOMPAT", "/DYNAMICBASE")
    }


def test_gnu_command_without_an_output_still_pairs_its_library():
    def build(*flags: str) -> BuildEvidence:
        return _evidence(["g++", "-shared", *flags, "a.cpp"])

    assert _findings(build(), build("-static-libstdc++")) == {
        (NOTE, "link-option:-static-libstdc++")
    }


# -- options that only look like another one ---------------------------------


@pytest.mark.parametrize("option", ["-I", "-isystem", "-iquote", "-idirafter", "-L"])
def test_the_operand_of_a_path_option_is_no_processor(option):
    argv = ["g++", option, "-xHost", "-c", "a.cpp"]
    assert gnu_target_argv(argv) == argv
    assert extract_abi_relevant_flags(argv) == []


def test_the_static_runtime_of_cl_has_no_operand():
    argv = ["icx-cl", "-MT", "/QxCORE-AVX2", "/c", "a.cpp"]
    assert "-march=haswell" in gnu_target_argv(argv, msvc=True)


@pytest.mark.parametrize(
    "prefix",
    [
        ["env", "-C", "/build"],
        ["env", "--chdir", "/build"],
        ["env", "-i", "-u", "CC", "A=b"],
        ["env", "--chdir=/build", "ccache"],
        *([name] for name in sorted(COMPILER_LAUNCHERS)),
        ["/usr/bin/env", "/opt/buildcache.exe"],
    ],
)
def test_a_launcher_does_not_hide_the_compiler(prefix):
    command = ["clang++", "-fopenmp", "-c", "a.cpp"]
    # Source replay reads the same prefix with its own parser.
    assert Path(strip_launchers([*prefix, *command])[0]).name == "clang++"
    expected = openmp_parse_flags(command, msvc=False)
    assert expected == ["-D_OPENMP=202011"]
    assert openmp_parse_flags([*prefix, *command], msvc=False) == expected


@pytest.mark.parametrize(
    "own",
    [
        ["-U_OPENMP"],
        ["-U", "_OPENMP"],
        ["-D_OPENMP=200203"],
        ["-D", "_OPENMP=200203"],
        ["-D_OPENMP"],
    ],
)
def test_the_macro_a_build_sets_itself_is_not_replaced(own):
    for argv in (["g++", "-fopenmp", *own], ["g++", *own, "-fopenmp"]):
        assert openmp_parse_flags(argv, msvc=False) == []
    other = ["g++", "-fopenmp", "-D", "MY_OPENMP=1", "-U_OPENMP_X"]
    assert openmp_parse_flags(other, msvc=False) == ["-D_OPENMP=201511"]


@pytest.mark.parametrize("order", [(45, 51), (51, 45)])
def test_two_openmp_versions_give_the_older_one_in_any_order(tmp_path, order):
    header = tmp_path / "v.h"
    units = [
        CompileUnit(
            id=str(v),
            source="x.cpp",
            argv=["clang++", "-fopenmp", f"-fopenmp-version={v}"],
        )
        for v in order
    ]
    header.write_text("#if _OPENMP >= 202011\n#endif\n")
    with pytest.warns(UserWarning, match="different OpenMP versions"):
        _, macro = settle_per_file_options(units, [header])
    assert macro == ["-D_OPENMP=201511"]
    header.write_text("int f();\n")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert settle_per_file_options(units, [header])[1] == macro


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("-mno-avx -mavx2", "-mavx2 -mno-avx", False),
        ("-mno-sse4.1 -mavx", "-mavx -mno-sse4.1", False),
        ("-mno-avx512f -mavx512bw", "-mavx512bw -mno-avx512f", False),
        ("-mno-avx512f -mavx2", "-mavx2 -mno-avx512f", True),
        ("-mavx2 -mno-amx-tile -mfma", "-mfma -mavx2 -mno-amx-tile", True),
        ("-mno-avx -mno-fma", "-mno-fma -mno-avx", True),
    ],
)
def test_only_harmless_orders_of_features_are_one_processor(tmp_path, one, other, same):
    if shutil.which("g++"):
        assert (_macros("g++", *one.split()) == _macros("g++", *other.split())) is same
    header = tmp_path / "s.h"
    header.write_text("#ifdef __AVX2__\n#endif\n")
    units = [
        CompileUnit(id=f, source="x.cpp", abi_relevant_flags=f.split())
        for f in (one, other)
    ]
    settled, _ = settle_per_file_options(units, [header])
    flags = [u.abi_relevant_flags for u in settled]
    assert flags == ([one.split()] * 2 if same else [one.split(), other.split()])


def test_omp_h_of_the_library_compiler_is_used_when_no_other_is_found(monkeypatch):
    monkeypatch.setattr(
        openmp_header,
        "_omp_header_directory",
        lambda compiler: "/opt/own" if compiler == "/opt/g++-14" else None,
    )
    command = ["castxml", "-D_OPENMP=201511"]
    got = openmp_header.with_omp_header(command, "castxml", "/opt/g++-14")
    assert got == [*command, "-idirafter", "/opt/own"]


@pytest.mark.parametrize("dash", ["/", "-"])
@pytest.mark.parametrize("make", ["LD", "LDd"])
def test_cl_options_may_start_with_a_dash(dash, make):
    argv = f"cl {dash}{make} a.cpp {dash}Fex.dll {dash}link {dash}DYNAMICBASE:NO"
    unit = CompileUnit(id="a", source="a.cpp", argv=argv.split())
    assert build_diff_link_options._links_itself(unit)
    assert build_diff_link_options._linked_file(unit) == "x.dll"
    assert build_diff_link_options.link_options(unit.argv) == {"/DYNAMICBASE": "off"}
    # For a GNU driver this is a library directory.
    gnu = CompileUnit(id="a", source="a.cpp", argv=["g++", f"-{make}", "a.cpp"])
    assert not build_diff_link_options._links_itself(gnu)


def test_guessed_header_provenance_is_no_header_parse():
    from abicheck.buildsource.coverage_confidence import read_headers
    from abicheck.model import AbiSnapshot

    snap = AbiSnapshot(library="l", version="1", from_headers=True)
    assert read_headers(snap)
    snap.from_headers_inferred = True
    assert not read_headers(snap)
    assert not read_headers(None)
