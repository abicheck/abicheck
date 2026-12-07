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

"""F1 evidence ablation of stored snapshot sections through the CLI."""

from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.model.snapshot import AbiSnapshot

# ``storage.wire_extension_dropped_or_refused`` (ADR-062 D14/D15): a stored
# section this build cannot use -- an unknown must-understand name, a newer
# section version, or a ``failed`` availability entry -- is section-level
# evidence ablation. Oracles (a)-(c) above, read from the public CLI's JSON
# report: a blocked section never adds a break, never makes a breaking run
# clean without a stated gap, and never breaks the identical pair.
_WIRE_SECTIONS = ("types", "declarations", "debug")


def _wire_block(document: dict, section: str, cause: str) -> None:
    if cause == "must_understand":
        document["sections"][section]["must_understand"] = ["x_future_ext"]
    elif cause == "newer_version":
        document["sections"][section]["section_schema_version"] += 1
        document["section_schema_versions"][section] += 1
    else:
        document["sections"].pop(section, None)
        document["section_availability"][section] = {
            "diagnostics": ["extractor crashed"],
            "status": "failed",
        }


def _wire_compare(tmp_path: Path, old: str, new: str, block=None) -> dict:
    import json as _json

    from click.testing import CliRunner

    from abicheck.cli import main

    old_p, new_p, out = tmp_path / "o.json", tmp_path / "n.json", tmp_path / "r.json"
    old_p.write_text(old, encoding="utf-8")
    document = _json.loads(new)
    if block is not None:
        _wire_block(document, *block)
    new_p.write_text(_json.dumps(document), encoding="utf-8")
    CliRunner().invoke(main, ["compare", str(old_p), str(new_p), "-o", f"json={out}"])
    return _json.loads(out.read_text())


@pytest.mark.parametrize("cause", ["must_understand", "newer_version", "failed"])
@pytest.mark.parametrize("section", _WIRE_SECTIONS)
def test_wire_section_ablation_oracles(
    tmp_path: Path, section: str, cause: str
) -> None:
    from abicheck.checker_policy import BREAKING_KINDS
    from abicheck.elf_metadata import ElfMetadata, ElfSymbol
    from abicheck.model import Function, RecordType, TypeField
    from abicheck.serialization import snapshot_to_json

    def snap(version: str, names: list[str], bits: int) -> str:
        return snapshot_to_json(
            AbiSnapshot(
                library="libx.so.1",
                version=version,
                functions=[
                    Function(name=n, mangled=n, return_type="int") for n in names
                ],
                types=[
                    RecordType(
                        name="T",
                        kind="struct",
                        size_bits=bits,
                        fields=[TypeField(name="a", type="int", offset_bits=0)],
                    )
                ],
                elf=ElfMetadata(
                    soname="libx.so.1", symbols=[ElfSymbol(name=n) for n in names]
                ),
            )
        )

    old, new = snap("1", ["f", "g"], 32), snap("2", ["f"], 64)
    breaking = {k.value for k in BREAKING_KINDS}
    full = _wire_compare(tmp_path, old, new)
    ablated = _wire_compare(tmp_path, old, new, (section, cause))
    full_breaks = {c["kind"] for c in full["changes"]} & breaking
    ablated_breaks = {c["kind"] for c in ablated["changes"]} & breaking
    assert full_breaks, "corpus pair must carry a real break"
    assert ablated_breaks <= full_breaks  # (b)
    if not ablated_breaks:  # (a): cleaner only with a stated gap
        assert ablated["analysis_assurance"]["status"] != "complete"
    # ``compare.blocked_section_hides_presence``: a removal established by
    # sections that were not blocked survives the ablation, exactly once.
    if section not in ("binary", "declarations"):
        assert [c["kind"] for c in ablated["changes"]].count("func_removed") == 1
    identical = _wire_compare(tmp_path, old, old, (section, cause))
    assert not {c["kind"] for c in identical["changes"]} & breaking  # (c)
