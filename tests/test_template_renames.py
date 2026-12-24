# SPDX-License-Identifier: Apache-2.0
"""A rename of a template needs one to go or one to come."""

from __future__ import annotations

import itertools

import pytest

from abicheck.compare.template_renames import without_template_switches
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.snapshot import AbiSnapshot


def _snapshot(templates: set[str]) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so",
        version="1",
        class_template_defined=dict.fromkeys(templates, True),
    )


def _row(old: str, new: str, kind: ChangeKind = ChangeKind.DECLARATION_RENAMED):
    return Change(kind=kind, symbol=new, description="", old_value=old, new_value=new)


SETS = [set(), {"n::A"}, {"n::B"}, {"n::A", "n::B"}]


@pytest.mark.parametrize("before,after", list(itertools.product(SETS, SETS)))
def test_a_rename_stays_only_while_it_is_possible(before, after):
    rename = _row("n::A<int>", "n::B<int>")
    kept = without_template_switches([rename], _snapshot(before), _snapshot(after))
    possible = "n::A" not in after and "n::B" not in before
    assert kept == ([rename] if possible else [])


def test_other_rows_are_left_alone():
    rows = [
        _row("n::A<int>", "n::A<long>"),
        _row("n::A", "n::B"),
        _row("n::A<int>", "n::B<int>", ChangeKind.TYPE_REMOVED),
    ]
    both = _snapshot({"n::A", "n::B"})
    assert without_template_switches(rows, both, both) == rows
    assert without_template_switches(rows, None, _snapshot(set())) == rows
