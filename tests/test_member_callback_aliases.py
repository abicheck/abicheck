# SPDX-License-Identifier: Apache-2.0
"""Public aliases to callback fields retain their exact compiler type."""

import json
import shutil

import pytest

from abicheck.checker import compare
from abicheck.storage.snapshot_codec import decode_snapshot
from abiforge.run.nested_callable_aliases import (
    _alias_replay_snapshots,
    replay_member_callback_aliases,
)
from tests._callable_alias_reports import (
    assert_callable_alias_reports,
    require_modern_clang,
)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_public_member_callback_aliases(tmp_path, monkeypatch, backend):
    require_modern_clang(tmp_path, monkeypatch)
    if not all(shutil.which(tool) for tool in ("g++", "nm", backend)):
        pytest.skip(f"requires GCC, nm and {backend}")

    compact = tmp_path / "compact"
    compact.mkdir()
    complete = replay_member_callback_aliases(
        tmp_path, "g++", "c++20", backend, reduced=False
    )
    reduced = replay_member_callback_aliases(
        compact, "g++", "c++20", backend, reduced=True
    )
    assert len(complete["rows"]) == 256
    assert len(reduced["rows"]) == 64

    def observations(rows):
        return {
            (
                row["form"],
                row["qualified_pointer"],
                row["old_type"],
                row["new_type"],
                tuple(row["finding"]) if row["finding"] else None,
            )
            for row in rows
        }

    assert observations(complete["rows"]) == observations(reduced["rows"])
    assert_callable_alias_reports(
        tmp_path,
        backend,
        {row["alias"] for row in complete["rows"] if row["finding"]},
        {row["alias"] for row in complete["rows"]},
        standard="c++20",
        castxml_compiler=shutil.which("g++"),
        public_headers=(tmp_path / "owners.hpp",),
    )

    old = json.loads((tmp_path / "old/snapshot.json").read_text(encoding="utf-8"))
    new = json.loads((tmp_path / "new/snapshot.json").read_text(encoding="utf-8"))
    entries = old["sections"]["semantic_ir"]["payload"]["semantic_ir"]["occurrences"]
    for entry in entries:
        entry["entity"].pop("nested_callable_alias_signature", None)
    # A dump of that age has no resolved slot types either.
    old["sections"]["debug"]["extensions"].pop("abicheck.resolved_slot_types")
    older, _ = decode_snapshot(old)
    current, _ = decode_snapshot(new)
    retargeted = {
        row["alias"]
        for row in complete["rows"]
        if row["old"].named
        and row["new"].named
        and row["old"].inner == row["new"].inner
        and row["old"].outer != row["new"].outer
    }
    assert retargeted
    assert not retargeted.intersection(
        change.symbol
        for change in compare(older, current).changes
        if change.kind.name == "TYPEDEF_BASE_CHANGED"
    )


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_member_callback_alias_through_named_prototype(tmp_path, monkeypatch, backend):
    require_modern_clang(tmp_path, monkeypatch)
    if not all(shutil.which(tool) for tool in ("g++", "nm", backend)):
        pytest.skip(f"requires GCC, nm and {backend}")
    owners = tmp_path / "owners.hpp"
    owners.write_text(
        "#pragma once\nstruct Owner {};\n"
        "namespace first { struct Item {}; }\n"
        "namespace second { struct Item {}; }\n",
        encoding="utf-8",
    )
    old, new = _alias_replay_snapshots(
        tmp_path,
        "g++",
        "-std=c++20",
        backend,
        *(
            [
                f"namespace Selected = ::{target};",
                "using Prototype = int(Selected::Item) noexcept;",
                "using Field = Prototype* Owner::*;",
            ]
            for target in ("first", "second")
        ),
        {"Field": True},
        castxml_compiler=shutil.which("g++"),
        public_headers=(owners,),
    )
    (finding,) = [
        change for change in compare(old, new).changes if change.symbol == "Field"
    ]
    assert finding.kind.name == "TYPEDEF_BASE_CHANGED"
    assert (finding.old_value, finding.new_value) == (
        "int (*Owner::*)(first::Item) noexcept",
        "int (*Owner::*)(second::Item) noexcept",
    )
