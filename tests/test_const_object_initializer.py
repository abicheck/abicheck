# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, Fact, Variable
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.serialization import load_snapshot, save_snapshot


@pytest.mark.parametrize(
    ("type_name", "identity", "before", "after"),
    [
        (
            "const std::map<int, int>",
            None,
            "expr:1234567890abcdef",
            "expr:abcdef1234567890",
        ),
        ("map<int, int> const", "std::map<int, int>", "{{1, 2}}", "{{1, 2}, {3, 4}}"),
    ],
)
def test_stored_associative_container_initializer_is_a_variable_change(
    tmp_path: Path, type_name: str, identity: str | None, before: str, after: str
) -> None:
    def stored(label: str, value: str) -> AbiSnapshot:
        snapshot = AbiSnapshot(
            library="lib.so",
            version=label,
            from_headers=True,
            constants={"api::lookup": value},
            variables=[
                Variable(
                    "lookup",
                    "_ZN3api6lookupB5cxx11E",
                    type_name,
                    is_const=True,
                    value=value if identity else None,
                    type_identities_fact=Fact.present((identity,))
                    if identity
                    else None,
                )
            ],
        )
        path = tmp_path / f"{label}.json"
        save_snapshot(snapshot, path)
        return load_snapshot(path)

    result = compare(stored("before", before), stored("after", after))
    changes = [change for change in result.changes if "lookup" in change.symbol]
    assert [change.kind for change in changes] == [ChangeKind.VAR_VALUE_CHANGED]
    assert (changes[0].old_value, changes[0].new_value) == (before, after)
    assert "initializer" in changes[0].description
    assert result.verdict is Verdict.COMPATIBLE


def test_constexpr_scalar_fingerprint_change_keeps_its_api_classification() -> None:
    def snapshot(value: str) -> AbiSnapshot:
        return AbiSnapshot(
            library="lib.so",
            version="1",
            from_headers=True,
            constants={"api::size": value},
            variables=[Variable("size", "_ZN3api4sizeE", "const int", is_const=True)],
        )

    result = compare(
        snapshot("expr:1234567890abcdef"), snapshot("expr:abcdef1234567890")
    )
    assert any(change.kind is ChangeKind.CONSTANT_CHANGED for change in result.changes)
    assert result.verdict is Verdict.API_BREAK
