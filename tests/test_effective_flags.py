# SPDX-License-Identifier: Apache-2.0
"""Several options about one thing on one command line, and what the build diff
says about them."""

from __future__ import annotations

import itertools
import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.buildsource import header_compiler
from abicheck.buildsource.adapters.adapter_shared import derive_build_options
from abicheck.buildsource.adapters.unit_from_argv import compile_unit_from_argv
from abicheck.buildsource.build_diff import diff_build_evidence
from abicheck.buildsource.build_evidence import BuildEvidence, BuildOption, Toolchain
from abicheck.buildsource.effective_flags import effective_sanitizers
from abicheck.buildsource.effective_modes import effective_modes, mode_changed
from abicheck.buildsource.redaction import RedactionPolicy
from abicheck.extract.headers.clang import abi_target


def _unit(command: str):
    argv = [*command.split(), "-c", "a.cpp"]
    return compile_unit_from_argv(argv, "a.cpp", Path("/b"), RedactionPolicy())


def _build(command: str, clang: str = "") -> BuildEvidence:
    unit = _unit(command)
    build = BuildEvidence(compile_units=[unit])
    build.build_options = derive_build_options([unit])
    if clang:
        build.toolchains = [Toolchain("t", compiler_id="Clang", version=clang)]
    return build


def _changes(old: BuildEvidence, new: BuildEvidence) -> dict[str, tuple]:
    return {
        c.symbol.partition(":")[2]: (c.old_value, c.new_value)
        for c in diff_build_evidence(old, new)
    }


SANITIZERS = [
    ("-fsanitize=address", "address"),
    ("-fsanitize=address -fsanitize=undefined", "address,undefined"),
    ("-fsanitize=undefined,address", "address,undefined"),
    ("-fsanitize=undefined -fno-sanitize=vptr", "undefined,-vptr"),
    ("-fsanitize=undefined -fno-sanitize=null,address", "undefined,-null"),
    ("-fsanitize=undefined -fno-sanitize=bounds", "undefined,-bounds"),
    (
        "-fsanitize=undefined -fno-sanitize=vptr -fsanitize=integer",
        "integer,undefined,-vptr",
    ),
    ("-fsanitize=undefined -fno-sanitize=null -fsanitize=null", "undefined"),
    ("-fno-sanitize=null -fsanitize=undefined", "undefined"),
    ("-fsanitize=address,undefined -fno-sanitize=address", "undefined"),
    ("-fsanitize=address -fno-sanitize=address", "none"),
    ("-fsanitize=address,undefined -fno-sanitize=all", "none"),
    ("-fno-sanitize=all -fsanitize=leak", "leak"),
    ("-fno-sanitize=address", "none"),
    ("-O2", "none"),
]


@pytest.mark.parametrize(
    ("old", "new"), itertools.product(range(len(SANITIZERS)), repeat=2)
)
def test_sanitizers_add_up(old, new):
    (before, was), (after, now) = SANITIZERS[old], SANITIZERS[new]
    found = _changes(_build(f"g++ {before}"), _build(f"g++ {after}"))
    assert found.get("sanitizer") == (None if was == now else (was, now))


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang++") is None, reason="needs clang++")
def test_clang_adds_them_up_the_same_way():
    # The frontend's group definition changed. Measure it independently
    # before checking cancellation and option order against the driver.
    base = subprocess.run(
        [
            "clang++",
            "--target=x86_64-linux-gnu",
            "-fsanitize=undefined",
            "-###",
            "-c",
            "-xc++",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    group = set(re.search(r'"-fsanitize=([^"]*)"', base.stderr)[1].split(","))
    assert "null" in group
    parts = ("address", "undefined", "leak", "vptr", "all")
    words = [f"-fsanitize={p}" for p in parts[:3]]
    words += [f"-fno-sanitize={p}" for p in parts]
    for flags in itertools.chain(
        *(itertools.product(words, repeat=n) for n in (1, 2, 3))
    ):
        command = [
            "clang++",
            "--target=x86_64-linux-gnu",
            *flags,
            "-###",
            "-c",
            "-xc++",
            "-",
        ]
        text = subprocess.run(command, capture_output=True, text=True).stderr
        real = set(",".join(re.findall(r'"-fsanitize=([^"]*)"', text)).split(","))
        found = effective_sanitizers(flags, separate_vptr="vptr" not in group)
        assert found is not None
        said = set(found[0].split(","))
        # Clang spells the group out; ``null`` is in it and ``vptr`` may be off.
        assert ("undefined" in said) == ("null" in real), (flags, real)
        if "undefined" in said and "alignment" in real:
            assert ("-vptr" in said) == ("vptr" not in real), (flags, real)
        for name in ("address", "leak"):
            assert (name in said) == (name in real), (flags, real)


@pytest.mark.parametrize(
    ("before", "after", "key"),
    [
        ("-march=haswell -march=nehalem", "-march=nehalem", None),
        ("-march=haswell -march=nehalem", "-march=haswell", "-march"),
        ("-fvisibility=default -fvisibility=hidden", "-fvisibility=hidden", None),
        ("-fstack-protector -fstack-protector-all", "-fstack-protector-all", None),
        ("-fstack-protector-all -fno-stack-protector", "-fno-stack-protector", None),
        ("-ftrapv -fwrapv", "-fwrapv", None),
        ("-ftrapv -fno-wrapv", "-fno-wrapv", "-ftrapv"),
        ("-ftrapv -fwrapv -fno-wrapv", "-fno-wrapv", "-ftrapv"),
        ("-ftrapv -fwrapv -fno-wrapv", "-ftrapv -fno-wrapv", None),
        ("-fwrapv -ftrapv -fno-trapv", "-fwrapv -fno-trapv", None),
        ("-mavx2 -mno-avx2", "-mno-avx2", None),
        ("-mavx2 -mfma", "-mfma", "-mavx2"),
        ("-fno-omit-frame-pointer -fomit-frame-pointer", "-fomit-frame-pointer", None),
        ("-fpack-struct=4 -fno-pack-struct", "-fno-pack-struct", "struct_packing"),
    ],
)
def test_the_last_option_counts(before, after, key):
    assert list(_changes(_build(f"g++ {before}"), _build(f"g++ {after}"))) == (
        [key] if key else []
    )


@pytest.mark.parametrize(
    ("old", "new", "clang", "changed"),
    [
        # Clang had it off in every standard before release 19.
        ("clang++ -std=c++11 -fsized-deallocation", "clang++ -std=c++17", "18.1", True),
        ("clang++ -std=c++17 -fsized-deallocation", "clang++ -std=c++17", "18.1", True),
        ("clang++-18 -std=c++17 -fsized-deallocation", "clang++-18 -std=c++17", "", True),
        ("clang++ -std=c++17 -fsized-deallocation", "clang++ -std=c++17", "", True),
        ("clang++ -std=c++17 -fsized-deallocation", "clang++ -std=c++17", "19.1", False),
        ("clang++-20 -std=c++17 -fsized-deallocation", "clang++-20 -std=c++17", "", False),
        ("clang++ -std=c++17", "clang++ -std=c++17", "18.1", False),
        ("g++ -std=c++17 -fsized-deallocation", "g++ -std=c++17", "", False),
        ("g++ -std=c++11 -fsized-deallocation", "g++ -std=c++17", "", False),
        ("icpx -std=c++17 -fsized-deallocation", "icpx -std=c++17", "", False),
        ("g++ -std=c++11 -fsized-deallocation", "g++ -std=c++11", "", True),
    ],
)  # fmt: skip
def test_the_default_of_sized_deallocation(old, new, clang, changed):
    found = _changes(_build(old, clang), _build(new, clang))
    assert ("sized_deallocation" in found) is changed


@pytest.mark.parametrize(
    ("driver", "machine", "cross"),
    [
        ("aarch64-linux-gnu-g++", "x86_64", True),
        ("/opt/tools/riscv64-unknown-linux-musl-gcc-13", "x86_64", True),
        ("ccache aarch64-linux-gnu-g++", "x86_64", True),
        ("x86_64-linux-gnu-g++", "x86_64", False),
        ("x86_64-linux-gnu-g++", "aarch64", True),
        ("x86_64-conda-linux-gnu-c++", "x86_64", False),
        ("g++", "x86_64", False),
        ("arm-none-eabi-g++", "x86_64", False),
        ("aarch64-linux-gnu-ld", "x86_64", False),
    ],
)
@pytest.mark.parametrize("installed", [True, False])
def test_the_cross_compiler_of_the_build(
    monkeypatch, caplog, driver, machine, cross, installed
):
    monkeypatch.setattr(platform, "machine", lambda: machine)
    monkeypatch.setattr(
        shutil, "which", lambda name, **_: f"/bin/{name}" if installed else None
    )
    found = header_compiler.installed_cross_driver(_unit(driver))
    name = driver.split()[-1].rpartition("/")[2]
    assert found == (
        str(Path("/bin", name).absolute()) if cross and installed else None
    )
    assert ("not installed" in caplog.text) is (cross and not installed)


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang++") is None, reason="needs clang++")
@pytest.mark.parametrize(
    ("triple", "known"), [("i686-linux-gnu", True), ("sh4-linux-gnu", False)]
)
def test_a_processor_without_a_backend_leaves_the_parse_alone(caplog, triple, known):
    clang = shutil.which("clang++")
    assert abi_target._supports(clang, "digest", triple) is known
    assert ("cannot read headers" in caplog.text) is not known


def test_clang_traps_wherever_the_option_stands():
    assert _changes(_build("clang++ -ftrapv -fwrapv"), _build("clang++ -ftrapv")) == {}


def _sources(*commands: str, tools: tuple[Toolchain, ...] = ()) -> BuildEvidence:
    units = [_unit(command) for command in commands]
    build = BuildEvidence(compile_units=units, toolchains=list(tools))
    build.build_options = derive_build_options(units)
    return build


@pytest.mark.parametrize(
    ("old", "new", "changed"),
    [
        # One source changes, and the other makes the values of both builds alike.
        (("-std=c++11 -fno-char8_t",), ("-std=c++11 -fchar8_t",), True),
        (("-std=c++11 -fchar8_t",), ("-std=c++20",), False),
        (("-std=c++20 -fno-char8_t",), ("-std=c++11",), False),
    ],
)
@pytest.mark.parametrize("other", ["", "-std=c++20 -fno-char8_t"])
def test_a_default_belongs_to_the_standard_of_its_source(old, new, changed, other):
    rest = (f"g++ {other}",) if other else ()
    sides = [_sources(*(f"g++ {c}" for c in side), *rest) for side in (old, new)]
    assert ("char8_t" in _changes(*sides)) is changed


def test_an_objective_cxx_source_has_a_standard_too():
    def build(flags: str) -> BuildEvidence:
        argv = ["clang++", "-std=c++11", *flags.split(), "-c", "a.mm"]
        unit = compile_unit_from_argv(argv, "a.mm", Path("/b"), RedactionPolicy())
        assert unit.language == "OBJCXX"
        evidence = BuildEvidence(compile_units=[unit])
        evidence.build_options = derive_build_options([unit])
        return evidence

    assert "aligned_new" in _changes(build("-faligned-new"), build(""))


def test_another_target_does_not_choose_the_default():
    """A tool built with an old Clang beside a library built with a new one."""

    def build(flags: str) -> BuildEvidence:
        evidence = _sources(f"clang++-20 -std=c++17 {flags}", "clang++-18 -std=c++17")
        for unit, target in zip(evidence.compile_units, ("lib", "tool")):
            unit.target_id = target
        evidence.library_targets = ["lib"]
        return evidence

    found = _changes(build("-fno-sized-deallocation"), build(""))
    assert "sized_deallocation" in found
    assert "sized_deallocation" not in _changes(
        build("-fsized-deallocation"), build("")
    )


@pytest.mark.parametrize(
    ("command", "older", "real"),
    [
        (
            "-fsanitize=undefined,address",
            [("sanitizer", "undefined,address")],
            "-fsanitize=address",
        ),
        (
            "-march=haswell -march=nehalem",
            [("-march", "-march=haswell"), ("-march", "-march=nehalem")],
            "-march=haswell",
        ),
        (
            "-fsanitize=address -fsanitize=undefined",
            [("sanitizer", "undefined")],
            "-fsanitize=undefined",
        ),
    ],
)
def test_a_baseline_of_an_older_release_reads_the_same(command, older, real):
    stored = _build(f"g++ {command}")
    stored.build_options = [BuildOption(k, v, abi_relevant=True) for k, v in older]
    assert _changes(stored, _build(f"g++ {command}")) == {}
    assert _changes(_build(f"g++ {command}"), stored) == {}
    assert len(_changes(stored, _build(f"g++ {real}"))) == 1


@pytest.mark.parametrize(
    ("key", "newer", "older", "switch"),
    [
        ("char8_t", "c++20", "c++17", "-fno-char8_t"),
        ("aligned_new", "c++17", "c++11", "-fno-aligned-new"),
        ("sized_deallocation", "c++14", "c++11", "-fno-sized-deallocation"),
    ],
)
@pytest.mark.parametrize("folders", [("", ""), ("/v1/src/", "/v2/src/")])
@pytest.mark.parametrize("added", [[], ["z.cpp"], ["/opt/dep/fmt.cc"]])
def test_a_source_that_joins_an_older_one_is_seen(
    key, newer, older, switch, folders, added
):
    """``off`` is among the modes of both builds, and one more source has it."""

    def build(folder: str, flags: str, more: list[str]) -> BuildEvidence:
        lines = [f"-std={newer}", f"-std={older}", f"-std={newer} {flags}"]
        lines += [f"-std={newer}"] * (len(more) + 1)
        evidence = _sources(*(f"g++ {line}" for line in lines))
        names = [f"{folder}{n}.cpp" for n in "abc"] + ["/opt/dep/same.cc", *more]
        for unit, name in zip(evidence.compile_units, names, strict=True):
            unit.source = name
        return evidence

    old = build(folders[0], "", [])
    assert key in _changes(old, build(folders[1], switch, added))
    assert _changes(old, build(folders[1], "", added)) == {}


@pytest.mark.parametrize(
    ("versions", "changed"),
    [(("20.1",), False), (("20.1", "19.1"), False), (("18.1", "17.0"), True),
     (("20.1", "18.1"), True)],
)  # fmt: skip
def test_the_clang_of_another_target_is_not_the_one_of_the_library(versions, changed):
    """``clang++`` without a version: the toolchains answer only if they agree."""

    def build(flags: str) -> BuildEvidence:
        evidence = _build(f"clang++ -std=c++17 {flags}")
        evidence.toolchains = [
            Toolchain(f"t{v}", compiler_id="Clang", version=v) for v in versions
        ]
        return evidence

    found = _changes(build("-fsized-deallocation"), build(""))
    assert ("sized_deallocation" in found) is changed
    found = _changes(build("-fno-sized-deallocation"), build(""))
    assert ("sized_deallocation" in found) is (versions != ("18.1", "17.0"))


def test_sources_of_one_name_are_told_apart():
    def build(root: str, *folders: str) -> BuildEvidence:
        evidence = _sources("g++ -std=c++20", "g++ -std=c++20 -fno-char8_t")
        for unit, folder in zip(evidence.compile_units, folders, strict=True):
            unit.source = f"{root}/{folder}/util.cpp"
        return evidence

    modes = [
        effective_modes("char8_t", build(root, *folders).compile_units, [])
        for root, folders in (("/v1", "ab"), ("/v2", "ab"), ("/v2", "ba"))
    ]
    assert not mode_changed(modes[0], modes[1])
    assert mode_changed(modes[0], modes[2])


def test_a_cxx_switch_does_nothing_to_a_c_library():
    def build(flags: str) -> BuildEvidence:
        argv = ["gcc", *flags.split(), "-c", "a.c"]
        unit = compile_unit_from_argv(argv, "a.c", Path("/b"), RedactionPolicy())
        evidence = BuildEvidence(compile_units=[unit])
        evidence.build_options = derive_build_options([unit])
        return evidence

    for switch in ("-fno-sized-deallocation", "-fno-aligned-new"):
        assert _changes(build(""), build(switch)) == {}


@pytest.mark.parametrize(
    ("before", "after", "changed"),
    [
        ("-std=c++20 -fno-char8_t", "-std=c++20 -fchar8_t", True),
        ("-std=c++20 -fno-char8_t", "-std=c++17 -fno-char8_t", False),
        ("-std=c++20 -fno-char8_t", "-std=c++20 -fno-char8_t", False),
    ],
)
def test_a_switch_the_older_release_did_not_read_is_in_the_command(
    before, after, changed
):
    old = _build(f"g++ {before}")
    old.compile_units[0].abi_relevant_flags = []
    old.build_options = [o for o in old.build_options if o.key != "char8_t"]
    assert ("char8_t" in _changes(old, _build(f"g++ {after}"))) is changed


@pytest.mark.parametrize(
    ("before", "after", "changed"),
    [
        ("/std:c++20", "/std:c++20 /Zc:char8_t-", {"char8_t"}),
        ("/std:c++14", "/std:c++14 /Zc:alignedNew", {"aligned_new"}),
        ("/std:c++20", "/std:c++20 /Zc:char8_t", set()),
        ("/std:c++17", "/std:c++17 /Zc:char8_t-", set()),
    ],
)
def test_a_msvc_switch_is_read_against_its_standard(before, after, changed):
    assert _changes(_build(f"cl {before}"), _build(f"cl {after}")).keys() == changed


@pytest.mark.parametrize(
    ("before", "after", "changed"),
    [
        ("-std=c++20", "-std=c++20 -fno-char8_t", True),
        ("-std=c++11 -fchar8_t", "-std=c++20", False),
        ("-std=c++20 -fno-char8_t", "-std=c++17", False),
    ],
)
def test_options_without_sources_are_compared_too(before, after, changed):
    old, new = _build(f"g++ {before}"), _build(f"g++ {after}")
    old.compile_units, new.compile_units = [], []
    assert ("char8_t" in _changes(old, new)) is changed


@pytest.mark.parametrize("language", ["std", "std:CXX", "std:OBJCXX"])
def test_the_standard_without_sources_is_that_of_any_cxx_language(language):
    def build(standard: str, *more: BuildOption) -> BuildEvidence:
        option = BuildOption(language, standard, abi_relevant=True)
        return BuildEvidence(build_options=[option, *more])

    on = BuildOption("aligned_new", "on", abi_relevant=True)
    assert "aligned_new" in _changes(build("c++11", on), build("c++11"))
    assert "aligned_new" not in _changes(build("c++17", on), build("c++17"))


def test_an_older_value_of_one_source_that_is_right_for_another():
    commands = "g++ -fsanitize=undefined -fsanitize=address", "g++ -fsanitize=address"
    old, new = _sources(*commands), _sources(*commands)
    old.build_options = [BuildOption("sanitizer", "address", abi_relevant=True)]
    assert _changes(old, new) == {}


def test_clang22_vptr_is_separate_from_undefined():
    before = _build("clang++-19 -fsanitize=undefined")
    after = _build("clang++-22 -fsanitize=undefined")
    assert _changes(before, after)["sanitizer"] == ("undefined", "undefined,-vptr")
    for flags in ("-fsanitize=undefined,vptr", "-fsanitize=vptr -fsanitize=undefined"):
        assert "sanitizer" not in _changes(before, _build(f"clang++-22 {flags}"))
    assert "sanitizer" not in _changes(
        after, _build("clang++-22 -fsanitize=undefined -fno-sanitize=vptr")
    )
