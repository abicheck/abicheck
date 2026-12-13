# SPDX-License-Identifier: Apache-2.0
"""VLA equivalence preserves part of the C expression's type contract."""

from abicheck.compare.c_vla_parameters import _bound_expression, _parameter_key


def test_vla_parentheses_and_parameter_rename_share_a_key() -> None:
    before = _parameter_key("int (*)[rows + (columns)]", {"rows": 0, "columns": 1})
    after = _parameter_key("int[height + width]*", {"height": 0, "width": 1})
    assert before is not None and before == after


def test_vla_literal_typing_and_operator_grouping_stay_distinct() -> None:
    assert _bound_expression("0x80000000 - rows", {"rows": 0}) != _bound_expression(
        "2147483648 - rows", {"rows": 0}
    )
    assert _bound_expression(
        "rows * (cols + 1)", {"rows": 0, "cols": 1}
    ) != _bound_expression("rows * cols + 1", {"rows": 0, "cols": 1})
    assert _bound_expression("rows++ + cols", {"rows": 0, "cols": 1}) is None


def test_unknown_name_cannot_establish_a_vla_bound() -> None:
    assert _parameter_key("int (*)[rows + global_size]", {"rows": 0}) is None
