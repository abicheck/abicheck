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
from abicheck.buildsource.build_evidence import BuildEvidence, Toolchain
from abicheck.buildsource.effective_flags import effective_sanitizers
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
    ("-fsanitize=undefined -fno-sanitize=vptr", "undefined"),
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
    parts = ("address", "undefined", "leak", "vptr", "all")
    words = [f"-fsanitize={p}" for p in parts[:3]]
    words += [f"-fno-sanitize={p}" for p in parts]
    for flags in itertools.chain(
        *(itertools.product(words, repeat=n) for n in (1, 2, 3))
    ):
        command = ["clang++", *flags, "-###", "-c", "-xc++", "/dev/null"]
        text = subprocess.run(command, capture_output=True, text=True).stderr
        real = set(",".join(re.findall(r'"-fsanitize=([^"]*)"', text)).split(","))
        found = effective_sanitizers(flags)
        assert found is not None
        said = set(found[0].split(","))
        # Clang spells the group out; ``null`` is in it and ``vptr`` may be off.
        assert ("undefined" in said) == ("null" in real), (flags, real)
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
    assert found == (f"/bin/{name}" if cross and installed else None)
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
