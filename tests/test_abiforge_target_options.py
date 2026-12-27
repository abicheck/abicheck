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

import shutil

import pytest

from abiforge.model.target_options import TARGETS
from abiforge.run import target_options as runner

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


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize(("target", "backend"), READERS)
def test_the_checker_reads_every_option(tmp_path, target, backend):
    report = runner.audit(tmp_path, target, backend=backend, jobs=2)
    if report is None:
        pytest.skip(f"needs {target.driver} (and ld.lld for clang++)")
    assert report["problems"] == []


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("aarch64-linux-gnu-g++") is None, reason="needs it")
def test_no_code_generation_switch_changes_an_aarch64_macro():
    import subprocess

    from abicheck.model.gcc_switches import AARCH64_CODEGEN_SWITCHES

    def macros(*flags):
        command = ["aarch64-linux-gnu-g++", *flags, "-dM", "-E", "-x", "c++"]
        run = subprocess.run([*command, "/dev/null"], capture_output=True, text=True)
        return run.stdout if run.returncode == 0 else None

    plain = macros()
    assert all(macros(s) in (None, plain) for s in AARCH64_CODEGEN_SWITCHES)
