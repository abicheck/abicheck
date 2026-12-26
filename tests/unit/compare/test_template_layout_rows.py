# SPDX-License-Identifier: Apache-2.0
"""Rows of the same header read by several translation units."""

from __future__ import annotations

import itertools
import json

import pytest

from abicheck.compare.template_layouts import same_layout_templates
from abicheck.model import source_name_table as keys
from abicheck.model.source_name_table import merge_disagreeing
from abicheck.tu_fragment import merge_public_tables

_LAYOUT = f"{keys.TEMPLATE_LAYOUT}X"
_DEFINED = f"{keys.TEMPLATE_DEFINED}f"


def _merged(key: str, values: tuple[str, ...]) -> dict[str, str] | None:
    return merge_public_tables([{key: v} for v in values], merge_disagreeing)


def test_a_layout_is_known_only_where_the_units_agree() -> None:
    tables = [{"": "a", "int": "b"}, {"": "a", "int": "c"}, {"": "a", "int": "b"}]
    for order in itertools.permutations(map(json.dumps, tables)):
        merged = _merged(_LAYOUT, order)
        assert merged is not None
        assert json.loads(merged[_LAYOUT]) == {"": "a"}


def test_an_unknown_layout_stays_unknown() -> None:
    merged = _merged(_LAYOUT, (json.dumps({"": "a"}), "{}"))
    assert merged is not None
    assert json.loads(merged[_LAYOUT]) == {}
    assert not same_layout_templates(merged, merged)


@pytest.mark.parametrize(
    ("values", "defined"), [(("1", ""), "1"), (("", "1"), "1"), (("", ""), "")]
)
def test_one_definition_is_enough(values: tuple[str, ...], defined: str) -> None:
    assert _merged(_DEFINED, values) == {_DEFINED: defined}


def test_other_rows_have_to_agree() -> None:
    assert _merged(f"{keys.TEMPLATE_ALIAS}V", ("int", "long")) is None
