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

"""``release.libraries`` is applied or named as not applied, never ignored.

Two live operands parse every member with the run's one header set. That run
used to accept the key and say nothing, so a member looked checked against
headers it never read.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.model import AbiSnapshot
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol
from abicheck.serialization import snapshot_to_json


def _warnings(tmp_path: Path, config: str, *extra: str) -> tuple[int, list[str], str]:
    for side in ("old", "new"):
        (tmp_path / side).mkdir()
        for name in ("libone.so", "libtwo.so"):
            elf = ElfMetadata(soname=name, symbols=[ElfSymbol(name="f")])
            snapshot = AbiSnapshot(library=name, version="1", elf=elf)
            (tmp_path / side / f"{name}.json").write_text(snapshot_to_json(snapshot))
    (tmp_path / "c.yml").write_text(config)
    report = tmp_path / "r.json"
    args = ["compare", str(tmp_path / "old"), str(tmp_path / "new")]
    args += ["--config", str(tmp_path / "c.yml"), *extra, "-o", f"json={report}"]
    result = CliRunner().invoke(main, args)
    found = json.loads(report.read_text()).get("warnings", [])
    return result.exit_code, found, result.output


_LIBRARIES = """\
release:
  libraries:
    libone.so: {headers: [include/one.h]}
    libtwo.so: {headers: [include/two.h], includes: [include]}
"""


@pytest.mark.known_gap_canary
def test_a_live_pair_says_the_key_is_not_applied(tmp_path: Path) -> None:
    # A primary Markdown export, so stderr carries the run's warnings too.
    extra = ("-o", f"markdown={tmp_path / 'r.md'}")
    _, found, output = _warnings(tmp_path, _LIBRARIES, *extra)
    named = [w for w in found if "release.libraries is not applied" in w]
    assert len(named) == 1
    assert "libone.so, libtwo.so" in named[0] and "--bundle-facts-out" in named[0]
    assert named[0] in output


@pytest.mark.parametrize(
    ("config", "extra"),
    [("release: {dso_only: false}\n", ()), (_LIBRARIES, ("--depth", "binary"))],
    ids=["key-absent", "no-headers-read"],
)
def test_no_warning_when_there_is_nothing_to_apply(
    tmp_path: Path, config: str, extra: tuple[str, ...]
) -> None:
    _, found, output = _warnings(tmp_path, config, *extra)
    assert "release.libraries" not in output + json.dumps(found)


def test_the_warning_does_not_change_the_exit_code(tmp_path: Path) -> None:
    with_key, without_key = tmp_path / "a", tmp_path / "b"
    with_key.mkdir()
    without_key.mkdir()
    assert _warnings(with_key, _LIBRARIES)[0] == _warnings(without_key, "{}\n")[0]
