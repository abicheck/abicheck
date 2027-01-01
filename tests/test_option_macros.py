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
"""Macros a compiler option implies reach the header parse as the build saw them.

The oracle is the compiler itself: what it predefines for the same options.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
import warnings
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck._compiler_options import replays_into_parse
from abicheck.buildsource.adapters.unit_from_argv import compile_unit_from_argv
from abicheck.buildsource.build_diff_link_options import link_options
from abicheck.buildsource.codegen_options import is_codegen_only_key
from abicheck.buildsource.per_file_options import settle_per_file_options
from abicheck.buildsource.redaction import RedactionPolicy
from abicheck.buildsource.source_extractors.compile_invocation import (
    parse_compile_invocation,
)
from abicheck.extract import compiler_driver
from abicheck.model.gcc_switches import GCC_CODEGEN_SWITCHES, machine_switch
from abicheck.model.intel_options import openmp_parse_flags
from abicheck.model.macro_options import own_macros, without_macros
from abicheck.model.option_macros import OPTION_MACROS, macro_flag, option_macros

COMPILERS = ("g++", "clang++", "icpx")

#: Options that define one of the macros, cancel another option, or stay out of it.
WORDS = (
    "-O0 -O -O2 -O3 -Os -Oz -Og -Ofast -fno-inline -finline -ffreestanding -fhosted "
    "-fno-hosted -fno-freestanding "
    "-pthread -fopenmp -fopenmp-simd -fsanitize=address -fsanitize=thread "
    "-fsanitize=undefined,leak -fno-sanitize=address -fno-sanitize=all "
    "-fsized-deallocation -fno-sized-deallocation -std=c++11 -std=c++17 "
    "-U__OPTIMIZE__ -D_REENTRANT=1 -mavx2 -mavx512f -mavx512bw -mfma -mno-fma "
    "-march=haswell -march=x86-64"
).split()


_REFUSED = re.compile(
    r"not allowed with|incompatible|not compatible|not supported|unsupported|"
    r"unknown argument|unrecognized|not valid|invalid|requires"
)


def _predefined(cc: str, words: tuple[str, ...]) -> dict[str, str] | None:
    command = [cc, *words, "-dM", "-E", "-xc++", "-"]
    run = subprocess.run(command, input="", capture_output=True, text=True)
    if run.returncode:
        # Options that cannot stand together, or that this compiler does not have.
        seh = (
            words == ("-mcall-ms2sysv-xlogues",)
            and "sorry, unimplemented:" in run.stderr
            and "-mcall-ms2sysv-xlogues" in run.stderr
            and "supported with SEH" in run.stderr
        )
        assert words and (_REFUSED.search(run.stderr) or seh), (command, run.stderr)
        return None
    lines = (line.split(maxsplit=2) for line in run.stdout.splitlines())
    return {parts[1]: parts[2] if len(parts) > 2 else "" for parts in lines}


def _mingw_thread_profile(cc: str) -> tuple[str, str | None]:
    # The effective driver may load additional specs after its built-ins.
    # Probe the driver independently of the -dM oracle used for every pair.
    source = "#ifdef _REENTRANT\nthread_mode _REENTRANT\n#else\nno_threads\n#endif\n"
    profile = []
    for options in ([], ["-pthread"], ["-fopenmp"]):
        run = subprocess.run(
            [cc, *options, "-E", "-P", "-xc++", "-"],
            input=source,
            text=True,
            capture_output=True,
            check=True,
        )
        tokens = run.stdout.split()
        assert tokens in (["thread_mode", "1"], ["no_threads"]), (cc, options, tokens)
        profile.append(tokens[0] == "thread_mode")
    return _thread_driver(cc, tuple(profile))


def _thread_driver(cc: str, profile: tuple[bool, ...]) -> tuple[str, str | None]:
    # Bare MinGW g++ on windows-latest defines _REENTRANT by default
    # and drops it under -pthread and -fopenmp. Neither named driver
    # represents that policy. The comparison still checks all option pairs.
    return {
        (True, False, False): (cc, None),
        (True, True, True): (cc + "-posix", "1"),
        (False, True, True): (cc + "-win32", "1"),
        (False, False, False): (cc, None),
    }[tuple(profile)]


def test_mingw_driver_that_drops_reentrant_on_thread_flags():
    driver, value = _thread_driver("g++", (True, False, False))
    assert driver == "g++" and value is None
    for flag in ("-pthread", "-fopenmp"):
        assert "_REENTRANT" not in option_macros(
            [driver, flag], target_triple="x86_64-w64-mingw32"
        )


def _check(
    cc: str, words: tuple[str, ...], target: str, driver: str, thread_value: str | None
) -> None:
    real = _predefined(cc, words)
    if real is None:  # options that cannot stand together
        return
    said = option_macros([driver, *words, "-c", "a.cpp"], target_triple=target)
    if cc == "g++" and "mingw" in target and "-D_REENTRANT=1" not in words:
        if "-pthread" in words or "-fopenmp" in words:
            assert real.get("_REENTRANT") == thread_value, (target, driver, words)
            if driver == cc:
                assert "_REENTRANT" not in said
            else:
                assert said["_REENTRANT"] == thread_value
    for name, value in said.items():
        assert real.get(name) == value, (cc, words, name)


@pytest.mark.integration
@pytest.mark.parametrize("cc", COMPILERS)
def test_one_and_two_options_agree_with_the_compiler(cc):
    if shutil.which(cc) is None:
        pytest.skip(f"{cc} not installed")
    target = subprocess.check_output([cc, "-dumpmachine"], text=True).strip()
    driver, thread_value = cc, None
    # On macOS /usr/bin/g++ is Apple's Clang driver. Confirm its family
    # independently before comparing the options with its predefined macros.
    if (
        cc == "g++"
        and "clang" in subprocess.check_output([cc, "--version"], text=True).lower()
    ):
        driver = "clang++"
    if cc == "g++" and "mingw" in target:
        driver, thread_value = _mingw_thread_profile(cc)
    pairs = itertools.permutations(WORDS, 2)
    for words in [(), *((w,) for w in WORDS), *itertools.islice(pairs, 0, None, 3)]:
        _check(cc, words, target, driver, thread_value)


@pytest.mark.parametrize(
    ("driver", "flags", "expected"),
    [
        ("x86_64-w64-mingw32-g++-posix", [], "1"),
        ("x86_64-w64-mingw32-g++-posix", ["-no-pthread", "-pthread"], None),
        ("x86_64-w64-mingw32-g++-win32.exe", ["-pthread"], "1"),
        ("x86_64-w64-mingw32-g++-win32", ["-fopenmp"], "1"),
        ("clang++", ["--target=x86_64-pc-windows-msvc", "-pthread"], None),
        ("clang++", ["-target", "x86_64-w64-mingw32", "-pthread"], None),
        ("clang++", ["--target=x86_64-linux-gnu", "-pthread"], "1"),
        ("x86_64-linux-gnu-g++", ["-pthread"], "1"),
    ],
)
@pytest.mark.parametrize("native_windows", [False, True])
def test_thread_macro_depends_on_target_and_specs(
    driver, flags, expected, native_windows
):
    argv = [driver, *flags]
    assert option_macros(argv, native_windows=native_windows)["_REENTRANT"] == expected
    assert "_REENTRANT" not in option_macros(
        [*argv, "-D_REENTRANT=7"], native_windows=native_windows
    )


def test_unnamed_mingw_thread_specs_are_unknown():
    for driver in ("g++", "x86_64-w64-mingw32-g++"):
        for flag in ("-pthread", "-fopenmp"):
            assert "_REENTRANT" not in option_macros(
                [driver, flag], native_windows=True
            )
    assert (
        option_macros(["clang++", "-pthread"], native_windows=True)["_REENTRANT"]
        is None
    )


@pytest.mark.parametrize(
    ("target", "flag"),
    [
        ("x86_64-w64-windows-gnu", "-U_REENTRANT"),
        ("x86_64-linux-gnu", "-D_REENTRANT=1"),
    ],
)
def test_recorded_target_reaches_both_parsers(tmp_path, target, flag):
    unit = replace(_unit(tmp_path, "clang++", "-pthread"), target_triple=target)
    api = _header(tmp_path, "_REENTRANT")
    assert flag in settle_per_file_options([unit], [api])[1]
    assert flag in [c.token for c in parse_compile_invocation(unit).carried]


def _unit(tmp_path: Path, cc: str, *flags: str, name: str = "a.cpp"):
    argv = [cc, *flags, "-c", name]
    return compile_unit_from_argv(argv, name, tmp_path, RedactionPolicy())


def _header(tmp_path: Path, macro: str) -> Path:
    inner = tmp_path / "inner.h"
    inner.write_text(f"#ifdef {macro}\nstruct A {{ int x; }};\n#endif\n")
    api = tmp_path / "api.h"
    api.write_text('#include "inner.h"\n')
    return api


CASES = [
    ("g++", "-Os", "__OPTIMIZE_SIZE__", "1"),
    ("g++", "-O2", "__NO_INLINE__", None),
    ("clang++", "-O1", "__OPTIMIZE__", "1"),
    ("x86_64-linux-gnu-g++", "-pthread", "_REENTRANT", "1"),
    ("x86_64-linux-gnu-g++", "-fopenmp", "_REENTRANT", "1"),
    ("icpx", "-ffreestanding", "__STDC_HOSTED__", "0"),
    ("g++", "-fsanitize=address", "__SANITIZE_ADDRESS__", "1"),
    ("g++", "-mavx512f", "__FMA__", None),
    ("g++", "-Wall", "__cpp_sized_deallocation", "201309L"),
]


@pytest.mark.parametrize(("cc", "flag", "macro", "value"), CASES)
def test_a_tested_macro_reaches_the_header_parse(tmp_path, cc, flag, macro, value):
    api = _header(tmp_path, macro)
    _units, extra, _ = settle_per_file_options([_unit(tmp_path, cc, flag)], [api])
    assert macro_flag(macro, value) in extra


@pytest.mark.parametrize(("cc", "flag", "macro", "value"), CASES)
def test_a_macro_no_header_tests_is_left_out(tmp_path, cc, flag, macro, value):
    api = _header(tmp_path, "OTHER")
    _units, extra, _ = settle_per_file_options([_unit(tmp_path, cc, flag)], [api])
    assert not [f for f in extra if macro in f]


@pytest.mark.parametrize(
    ("first", "second", "macro", "agree"),
    [
        ("-O2", "-O3", "__OPTIMIZE__", True),
        ("-O0", "-O3", "__OPTIMIZE__", False),
        ("-O2", "-Os", "__OPTIMIZE_SIZE__", False),
        ("-pthread", "-g", "_REENTRANT", False),
    ],
)
def test_files_that_disagree_on_a_tested_macro_are_reported(
    tmp_path, first, second, macro, agree
):
    api = _header(tmp_path, macro)
    units = [_unit(tmp_path, "x86_64-linux-gnu-g++", f) for f in (first, second)]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _units, extra, _ = settle_per_file_options(units, [api])
    assert bool([f for f in extra if macro in f]) is agree
    assert bool([w for w in caught if macro in str(w.message)]) is not agree


@pytest.mark.parametrize(
    ("words", "macro", "value"),
    [
        (("icpx",), "__OPTIMIZE__", "1"),
        (("icpx", "-g"), "__OPTIMIZE__", None),
        (("icpx", "-g", "-O1"), "__OPTIMIZE__", "1"),
        (("icpx",), "__cpp_sized_deallocation", "201309L"),
        (("icpx", "-std=c++11"), "__cpp_sized_deallocation", None),
        (("g++", "--std=c++11"), "__cpp_sized_deallocation", None),
        (("g++", "-ansi"), "__cpp_sized_deallocation", None),
        (("g++", "-ansi", "-std=c++20"), "__cpp_sized_deallocation", "201309L"),
    ],
)
def test_a_driver_default_is_stated(words, macro, value):
    assert option_macros([*words, "-c", "a.cpp"])[macro] == value


@pytest.mark.parametrize("own", ["-Wp,-U__OPTIMIZE__", "-Wp,-DX=1,-U__OPTIMIZE__"])
def test_a_macro_set_through_the_preprocessor_option_is_the_commands_own(own):
    assert "__OPTIMIZE__" not in option_macros(["g++", "-O2", own, "-c", "a.cpp"])


@pytest.mark.parametrize("folder_option", ["-I", "-isystem", "-iquote", "-idirafter"])
def test_a_header_is_found_through_every_search_option(tmp_path, folder_option):
    (tmp_path / "dep" / "sub").mkdir(parents=True)
    (tmp_path / "dep" / "sub" / "cfg.h").write_text(
        "#ifdef __OPTIMIZE_SIZE__\n#endif\n"
    )
    api = tmp_path / "api.h"
    api.write_text('#include "sub/cfg.h"\n')
    unit = _unit(tmp_path, "g++", "-Os", folder_option, "dep")
    assert "-D__OPTIMIZE_SIZE__=1" in settle_per_file_options([unit], [api])[1]


@pytest.mark.parametrize(
    ("first", "second", "agree"),
    [("-O0", "-Wall", True), ("-O2", "-Wall", False), ("-Wall", "-g", True)],
)
def test_a_missing_option_means_the_default(tmp_path, first, second, agree):
    api = _header(tmp_path, "__OPTIMIZE__")
    units = [_unit(tmp_path, "g++", f) for f in (first, second)]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        settle_per_file_options(units, [api])
    assert (not [w for w in caught if "__OPTIMIZE__" in str(w.message)]) is agree


def test_the_source_replay_gets_the_macros(tmp_path):
    carried = parse_compile_invocation(_unit(tmp_path, "g++", "-Os")).carried
    assert "-D__OPTIMIZE_SIZE__=1" in [c.token for c in carried]


def test_a_msvc_command_implies_none(tmp_path):
    unit = _unit(tmp_path, "cl", "/O2")
    api = _header(tmp_path, "__OPTIMIZE__")
    assert settle_per_file_options([unit], [api])[1] == []
    assert not [
        c
        for c in parse_compile_invocation(unit).carried
        if any(m in c.token for m in OPTION_MACROS)
    ]


@pytest.mark.parametrize("switch", sorted(GCC_CODEGEN_SWITCHES))
def test_a_gcc_code_generation_switch_is_a_note_and_not_replayed(switch):
    for flag in (switch, f"-mno-{switch[2:]}", f"{switch}=4"):
        assert machine_switch(flag) == switch
        assert not replays_into_parse(flag)
        assert is_codegen_only_key(flag.partition("=")[0])


@pytest.mark.parametrize("flag", ["-mavx2", "-mno-avx", "-m32", "-mabi=ms", "-mrtd"])
def test_an_option_that_changes_the_abi_still_reaches_the_parse(flag):
    assert replays_into_parse(flag)


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
def test_no_code_generation_switch_changes_a_gcc_macro():
    plain = _predefined("g++", ())
    for switch in GCC_CODEGEN_SWITCHES:
        got = _predefined("g++", (switch,))
        assert got is None or got == plain, switch


@pytest.mark.parametrize(
    ("standard", "sycl"),
    [
        ("c++98", False), ("c++0x", False), ("gnu++11", False), ("c++1y", False),
        ("gnu++14", False), ("c11", False), ("gnu17", False), ("c++17", True),
        ("gnu++17", True), ("c++1z", True), ("c++20", True), ("c++2b", True),
    ],
)  # fmt: skip
def test_sycl_is_off_for_a_standard_that_rules_it_out(monkeypatch, standard, sycl):
    monkeypatch.setattr(compiler_driver, "is_dpcpp_family_binary", lambda *a, **k: True)
    monkeypatch.setattr(
        compiler_driver, "_driver_host_only_is_single_pass", lambda *a: True
    )
    resolve = compiler_driver.resolve_dpcpp_acquisition
    flag = f"-std={standard}"
    assert any(resolve("icpx", "host", None, (flag,))) is sycl
    # The last standard counts, and an explicit request is the build's own.
    assert any(resolve("icpx", "host", None, (flag, "-std=c++20")))
    assert any(resolve("icpx", "host", None, ("-fsycl", flag)))


@pytest.mark.parametrize(
    ("flag", "key", "value"),
    [
        ("-static-libasan", "-static-libasan", "on"),
        ("-static-libtsan", "-static-libtsan", "on"),
        ("-static-libsan", "-static-libsan", "on"),
        ("-shared-libasan", "-static-libsan", "off"),
    ],
)
def test_the_sanitizer_runtime_choice_is_a_link_option(flag, key, value):
    assert link_options(["g++", "-shared", flag, "a.o"])[key] == value


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("icpx") is None, reason="needs icpx")
@pytest.mark.parametrize("standard", ["c++11", "c++14"])
def test_an_old_standard_compares_with_the_default_one(tmp_path, standard):
    from abicheck.checker import compare
    from abiforge.checkers.abicheck import snapshot

    snaps = []
    for name, flags in (("old", []), ("new", [f"-std={standard}"])):
        root = tmp_path / name
        root.mkdir()
        (root / "api.h").write_text("struct A { int x; };\nint f(A*);\n")
        (root / "a.cpp").write_text('#include "api.h"\nint f(A* a) { return a->x; }\n')
        command = ["icpx", *flags, "-fPIC", "-shared", "a.cpp", "-o", "liba.so"]
        subprocess.run(command, cwd=root, check=True)
        database = root / "compile_commands.json"
        entry = {"directory": str(root), "file": "a.cpp", "arguments": command}
        database.write_text(json.dumps([entry]))
        snaps.append(
            snapshot(
                root / "liba.so", [root / "api.h"], version=name, is_cxx=True,
                backend="clang", gcc_options=None, compiler=shutil.which("icpx"),
                public_dump=True, build_info=database,
            )
        )  # fmt: skip
    assert not [c for c in compare(*snaps).changes if c.symbol.startswith("A")]


@pytest.mark.parametrize("folder", [["-I", "inc"], ["-Iinc"], ["-isystem", "inc"], []])
def test_an_operand_does_not_hide_the_next_option(folder):
    assert option_macros(["g++", *folder, "-fopenmp", "-c", "a.cpp"])["_REENTRANT"]


@pytest.mark.parametrize("forward", ["-Xpreprocessor", "-Xclang"])
@pytest.mark.parametrize("setting", [["-U_OPENMP"], ["-D_OPENMP=1"]])
def test_a_forwarded_macro_is_the_commands_own(forward, setting):
    argv = ["g++", "-fopenmp", forward, *setting, "-c", "a.cpp"]
    assert own_macros(argv) == {"_OPENMP"}
    assert openmp_parse_flags(argv, msvc=False) == []
    linker = ["g++", "-fopenmp", "-Xlinker", *setting, "-c", "a.cpp"]
    assert openmp_parse_flags(linker, msvc=False) == ["-D_OPENMP=201511"]


def test_macros_are_taken_out_in_every_spelling():
    argv = "-O2 -DA=1 -D A -UA -U A -DAB -D B -I -DA -DC".split()
    assert without_macros(argv, {"A"}) == "-O2 -DAB -D B -I -DA -DC".split()
    argv = "-Wp,-DA=1,-DB -Wp,-UA -Xclang -DA -Xpreprocessor -DB -Xlinker -DA".split()
    kept = "-Wp,-DB -Xpreprocessor -DB -Xlinker -DA".split()
    assert without_macros(argv, {"A"}) == kept
    argv = "-Xclang -D -Xclang A=1 -Xclang -U -Xclang B -Xclang -include -Xclang -DA"
    kept = "-Xclang -U -Xclang B -Xclang -include -Xclang -DA".split()
    assert without_macros(argv.split(), {"A"}) == kept
    assert without_macros(["-Xclang", "-D"], {"A"}) == ["-Xclang", "-D"]


@pytest.mark.parametrize("first", [0, 1])
def test_a_program_does_not_choose_the_processor(tmp_path, first):
    api = _header(tmp_path, "__AVX2__")
    (tmp_path / "test.cpp").write_text("int main() {}\n")
    units = [
        _unit(tmp_path, "g++", "-msse2", name="test.cpp"),
        _unit(tmp_path, "g++", "-mavx2"),
    ]
    units = units[first:] + units[:first]
    settled = settle_per_file_options(units, [api])
    assert settled.unit_options is None
    assert [u.abi_relevant_flags for u in settled.units] == [["-mavx2"]] * 2


def test_a_program_does_not_choose_a_macro(tmp_path):
    api = _header(tmp_path, "__OPTIMIZE__")
    (tmp_path / "test.cpp").write_text("int main() {}\n")
    units = [
        _unit(tmp_path, "g++", "-O0", name="test.cpp"),
        _unit(tmp_path, "g++", "-O2"),
    ]
    assert settle_per_file_options(units, [api]).flags == ["-D__OPTIMIZE__=1"]
