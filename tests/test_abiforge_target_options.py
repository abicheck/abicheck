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
"""Processor options of ARM, MIPS, RISC-V and POWER, built by cross compilers."""

from __future__ import annotations

import os
import shutil

import pytest

from abiforge.model.finding import Finding
from abiforge.model.target_options import TARGETS
from abiforge.run import switch_options as campaign, target_options as runner

READERS = [
    pytest.param(target, backend, id=f"{target.name}-{backend}")
    for target in TARGETS
    for backend in (("clang", "castxml") if target.clang_adds else ("clang",))
]


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t.name)
def test_the_table_is_well_formed(target):
    tested = {build[-1].text for build in target.builds}
    assert target.clang_adds.keys() <= tested
    gates = {gate for build in target.builds for o in build for gate in o.gates}
    assert gates | set(target.clang_adds.values()) == target.gates.keys()


def test_arm_architecture_and_fpu_are_independent():
    arm = next(target for target in TARGETS if target.name == "arm-clang")
    assert [flag for flag in arm.base if flag.startswith("-mfpu=")] == [
        "-mfpu=vfpv3-d16"
    ]
    cases = {
        tuple(option.text for option in build): {
            gate for option in build for gate in option.gates
        }
        for build in arm.builds
    }
    arch, fpu = "-march=armv8-a", "-mfpu=neon-vfpv4"
    assert cases[arch,] == {"arch8"}
    assert cases[fpu,] == {"neon", "fma"}
    assert cases[arch, fpu] == {"arch8", "neon", "fma"}


@pytest.mark.parametrize("reverse", [False, True])
def test_arm_requires_the_exact_released_fpu(reverse):
    arm = next(target for target in TARGETS if target.name == "arm-clang")
    for build in arm.builds:
        for option in build:
            if not option.text.startswith("-mfpu="):
                continue
            for released in ("-mfpu=vfpv3-d16", "-mfpu=vfpv3", None):
                old, new = released, option.text
                if reverse:
                    old, new = new, old
                finding = Finding(
                    campaign.KINDS["risk"],
                    "build-option:-mfpu",
                    old_value=old,
                    new_value=new,
                )
                assert campaign._names(finding, option, reverse=reverse) == (
                    released == "-mfpu=vfpv3-d16"
                )


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize(("target", "backend"), READERS)
def test_the_checker_reads_every_option(tmp_path, target, backend):
    report = runner.audit(tmp_path, target, backend=backend, jobs=2)
    if report is None:
        pytest.skip(
            f"needs {target.driver} for {target.machine} (and ld.lld for clang++)"
        )
    assert report["problems"] == []


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("aarch64-linux-gnu-g++") is None, reason="needs it")
def test_no_code_generation_switch_changes_an_aarch64_macro():
    import subprocess

    from abicheck.model.gcc_switches import AARCH64_CODEGEN_SWITCHES

    def preprocess(*flags):
        command = ["aarch64-linux-gnu-g++", *flags, "-dM", "-E", "-x", "c++"]
        env = {**os.environ, "LC_ALL": "C"}
        return subprocess.run(
            [*command, "/dev/null"], capture_output=True, text=True, env=env
        )

    plain = preprocess()
    assert plain.returncode == 0, plain.stderr
    read = 0
    for switch in AARCH64_CODEGEN_SWITCHES:
        run = preprocess(switch)
        if run.returncode:
            # An older compiler does not know a newer switch.
            assert "unrecognized command-line option" in run.stderr, (
                switch,
                run.stderr,
            )
            continue
        read += 1
        assert run.stdout == plain.stdout, switch
    assert read
