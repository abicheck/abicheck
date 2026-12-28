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
"""Compile options that only look like another one, or that undo one.

A path may be spelled like a processor, a launcher may stand where the compiler
is expected, and the order of two options can decide what is in effect.
"""

from __future__ import annotations

import itertools
import shutil
import subprocess
import warnings
from pathlib import Path

import pytest

from abicheck.buildsource import build_diff_link_options
from abicheck.buildsource.adapters.adapter_shared import (
    extract_abi_relevant_flags,
)
from abicheck.buildsource.adapters.unit_from_argv import compile_unit_from_argv
from abicheck.buildsource.build_evidence import (
    CompileUnit,
)
from abicheck.buildsource.per_file_options import settle_per_file_options
from abicheck.buildsource.redaction import RedactionPolicy
from abicheck.buildsource.source_extractors.compile_invocation import strip_launchers
from abicheck.extract import openmp_header
from abicheck.model.intel_options import (
    COMPILER_LAUNCHERS,
    gnu_target_argv,
    openmp_parse_flags,
)
from abicheck.model.option_macros import option_macros


def _macros(cc: str, *flags: str) -> set[str]:
    command = [cc, *flags, "-dM", "-E", "-xc++", "-"]
    run = subprocess.run(command, input="", capture_output=True, text=True, check=True)
    return set(run.stdout.splitlines())


def _is_x86_gcc(cc: str) -> bool:
    """Whether *cc* can witness an x86 option: macOS calls Clang for Arm g++."""
    return shutil.which(cc) is not None and any(
        m.startswith("#define __x86_64__") for m in _macros(cc)
    )


@pytest.mark.parametrize("option", ["-I", "-isystem", "-iquote", "-idirafter", "-L"])
def test_the_operand_of_a_path_option_is_no_processor(option):
    argv = ["g++", option, "-xHost", "-c", "a.cpp"]
    assert gnu_target_argv(argv) == argv
    assert extract_abi_relevant_flags(argv) == []


@pytest.mark.parametrize("operand", ["-march=native", "-mavx2", "-ipo", "/arch:AVX"])
def test_an_operand_stays_with_its_option_when_the_processor_is_replaced(operand):
    argv = ["icpx", "-I", operand, "-march=haswell", "-xCORE-AVX512", "-c", "a.cpp"]
    got = gnu_target_argv(argv)
    assert got[1:3] == ["-I", operand]
    assert sorted(got[3:]) == ["-c", "-march=skylake-avx512", "a.cpp"]


@pytest.mark.parametrize(
    "words", list(itertools.permutations(("-DM=1", "-UM", "-DM=2")))
)
@pytest.mark.parametrize("split", [False, True])
def test_the_last_word_on_a_macro_counts(words, split):
    argv = [t for w in words for t in ([w[:2], w[2:]] if split else [w])]
    unit = compile_unit_from_argv(
        ["g++", *argv, "-c", "a.cpp"], "a.cpp", Path("/src"), RedactionPolicy()
    )
    last = words[-1]
    defined = {"M": last[4:]} if last.startswith("-D") else {}
    assert (unit.defines, unit.undefines) == (defined, [] if defined else ["M"])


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
        _, macro, _ = settle_per_file_options(units, [header])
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
    if _is_x86_gcc("g++"):  # an empty source, so no toolchain marker
        assert (_macros("g++", *one.split()) == _macros("g++", *other.split())) is same
    header = tmp_path / "s.h"
    header.write_text("#ifdef __AVX2__\n#endif\n")
    units = [
        CompileUnit(id=f, source="x.cpp", abi_relevant_flags=f.split())
        for f in (one, other)
    ]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        settled, _, options = settle_per_file_options(units, [header])
    flags = [u.abi_relevant_flags for u in settled]
    assert flags[0] == flags[1]
    if same:
        assert flags[0] == one.split()
        assert options is None
    else:
        assert options is not None
        assert set(options[1]) == {tuple(one.split()), tuple(other.split())}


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


@pytest.mark.parametrize("quiet", ["/E", "/EP", "/P", "/Zs", "-EP"])
def test_a_cl_command_that_only_preprocesses_links_no_library(quiet):
    def links(*extra: str) -> bool:
        argv = ["cl", "/LD", *extra, "a.cpp", "/link", "/DYNAMICBASE:NO"]
        unit = CompileUnit(id="a", source="a.cpp", argv=argv)
        return build_diff_link_options._links_itself(unit)

    assert links() and not links(quiet)


@pytest.mark.parametrize("option", ["-I", "-isystem", "-L", "-include", "-o"])
@pytest.mark.parametrize("operand", ["-D_OPENMP=0", "-U_OPENMP", "-fno-openmp"])
def test_the_operand_of_an_option_is_no_openmp_choice(option, operand):
    argv = ["g++", "-fopenmp", option, operand, "-c", "a.cpp"]
    plain = openmp_parse_flags(["g++", "-fopenmp", "-c", "a.cpp"], msvc=False)
    assert plain and openmp_parse_flags(argv, msvc=False) == plain
    assert openmp_parse_flags(["g++", option, "-fopenmp", "a.cpp"], msvc=False) == []


@pytest.mark.parametrize("own", [["-D_OPENMP=0"], ["-D", "_OPENMP"], ["-U", "_OPENMP"]])
def test_a_macro_the_command_sets_itself_beats_the_option(own):
    assert openmp_parse_flags(["g++", "-fopenmp", *own, "a.cpp"], msvc=False) == []


@pytest.mark.parametrize("operand", ["-Os", "-O0", "-pthread", "-D__OPTIMIZE__=7"])
def test_the_operand_of_an_option_sets_no_macro(operand):
    plain = ["g++", "-O2", "-c", "a.cpp"]
    assert option_macros([*plain, "-I", operand]) == option_macros(plain)


def test_a_header_that_includes_itself_by_a_longer_path_is_read_once(tmp_path):
    folder = tmp_path / "inc"
    folder.mkdir()
    header = folder / "a.h"
    header.write_text('#ifdef _OPENMP\n#endif\n#include "../inc/a.h"\n')
    argvs = (["g++", "-fopenmp"], ["clang++", "-fopenmp"])
    units = [
        compile_unit_from_argv(
            [*argv, "-c", "a.cpp"], "a.cpp", tmp_path, RedactionPolicy()
        )
        for argv in argvs
    ]
    with pytest.warns(UserWarning, match="different OpenMP versions"):
        _, flags, _ = settle_per_file_options(units, [header])
    assert len(flags) == 1
