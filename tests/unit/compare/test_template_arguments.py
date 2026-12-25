# SPDX-License-Identifier: Apache-2.0
"""Which old template arguments, and which instances, still mean the same.

``tests/test_template_use_variants_integration.py`` judges the rules against
compiled clients; here the domains are small enough to enumerate.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import pytest

from abicheck.compare.specialization_aliases import specialized_aliases
from abicheck.compare.template_heads import function_head_changes
from abicheck.compare.template_layouts import KeptLayouts
from abicheck.compare.template_parameters import holds_every_value
from abicheck.model import source_name_table as keys
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.template_argument_names import argument_names

_SIZES = {"char": 1, "short": 2, "int": 4, "long long": 8}


def _range(spelled: str, long_size: int, signed_char: bool) -> range:
    if spelled == "bool":
        return range(2)
    signed = not spelled.startswith("unsigned")
    base = spelled.removeprefix("unsigned ").removeprefix("signed ")
    if spelled == "char":
        signed = signed_char
    bits = 8 * (long_size if base == "long" else _SIZES[base])
    return range(-(2 ** (bits - 1)), 2 ** (bits - 1)) if signed else range(2**bits)


_TYPES = [
    "bool",
    *("signed char", "char", "short", "int", "long", "long long"),
    *(f"unsigned {t}" for t in ("char", "short", "int", "long", "long long")),
]


@pytest.mark.parametrize("old", _TYPES)
@pytest.mark.parametrize("new", _TYPES)
def test_a_constant_type_holds_what_every_data_model_says(old: str, new: str) -> None:
    fits = True
    for model in itertools.product((4, 8), (True, False)):
        was, now = _range(old, *model), _range(new, *model)
        fits &= was[0] in now and was[-1] in now
    assert holds_every_value(new, old) is fits


def test_an_unknown_constant_type_proves_nothing() -> None:
    assert not holds_every_value("Color", "int")
    assert not holds_every_value("int", "Color")
    assert holds_every_value("auto", "Color")


@pytest.mark.parametrize(
    ("spelled", "names"),
    [
        ("int, unsigned long", []),
        ("unsignedlong", []),
        ("n::Q, 3", [("n", "Q")]),
        ("std::vector<char>", [("std", "vector")]),
        ("Box<integer *>", [("Box",), ("integer",)]),
    ],
)
def test_the_names_in_an_argument_list(
    spelled: str, names: list[tuple[str, ...]]
) -> None:
    assert argument_names(spelled) == names


def _layouts(**types: str) -> dict[str, str]:
    rows = {keys.TYPE_LAYOUT + name: digest for name, digest in types.items()}
    return {keys.TEMPLATE_LAYOUT + "A": '{"": "same"}'} | rows


@pytest.mark.parametrize(
    ("instance", "old", "new", "kept"),
    [
        ("A<int>", {}, {}, True),
        ("A<std::vector<int>>", {}, {}, True),
        ("A<P>", {"P": "1"}, {"P": "1"}, True),
        ("A<n::P*>", {"P": "1"}, {"P": "1"}, True),
        ("A<P>", {"P": "1"}, {"P": "2"}, False),
        ("A<P>", {"P": "1"}, {}, False),
        ("A<P>", {}, {"P": "1"}, False),
        # The digest is there but says that nothing is known.
        ("A<P>", {"P": ""}, {"P": ""}, False),
        # No declaration of that name was read.
        ("A<P>", {}, {}, False),
        ("A<B<P>>", {"P": "1", "B": "1"}, {"P": "2", "B": "1"}, False),
        ("B<int>", {}, {}, False),
    ],
)
def test_an_instance_is_kept_only_with_its_arguments(
    instance: str, old: dict[str, str], new: dict[str, str], kept: bool
) -> None:
    assert KeptLayouts(_layouts(**old), _layouts(**new)).keeps(instance) is kept
    assert not KeptLayouts(_layouts(**old), None).keeps(instance)


def _tr(primary: str | None = "type-param-0", **written: list[Any]) -> dict[str, str]:
    table = {
        keys.TEMPLATE_PARAMETERS + "Tr": '["type", "type="]',
        keys.TEMPLATE_SPECIALIZATIONS + "Tr": json.dumps(
            {key.replace("_", ", "): json.dumps(body) for key, body in written.items()}
        ),
    }
    if primary is not None:
        table[keys.TEMPLATE_ALIAS + "Tr::V"] = primary
    return table


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (
            _tr(int_char=[["type", "V", "int"]]),
            _tr(int_char=[["type", "V", "long"]]),
            [("Tr<int, char>::V", "int", "long")],
        ),
        (_tr(), _tr(int_char=[["type", "V", "int"]]), []),
        (
            _tr("type-param-1"),
            _tr(int_char=[["type", "V", "int"]]),
            [("Tr<int, char>::V", "char", "int")],
        ),
        (
            _tr(int_char=[["type", "V", "long"]]),
            _tr(),
            [("Tr<int, char>::V", "long", "int")],
        ),
        (_tr(), _tr(int_char=[]), [("Tr<int, char>::V", "int", None)]),
        # A base can still have it, and the whole specialization has a finding.
        (_tr(), _tr(int_char=[["base", "", "B"]]), []),
        (_tr(int_char=[["type", "V", "int"]]), _tr(None), []),
        # An argument only the default of the parameter names.
        (_tr("type-param-1"), _tr(int=[["type", "V", "int"]]), []),
    ],
)
def test_the_aliases_of_written_specializations(
    old: dict[str, str], new: dict[str, str], expected: list[Any]
) -> None:
    assert list(specialized_aliases(old, new)) == expected


def _head(*heads: tuple[list[str], list[str]]) -> dict[str, str]:
    return {keys.TEMPLATE_HEAD + "f": json.dumps({"()": heads})}


@pytest.mark.parametrize(
    ("old", "new", "kind", "verdict"),
    [
        ([(["int"], [])], [(["long"], [])], "parameter", Verdict.COMPATIBLE_WITH_RISK),
        ([(["int"], [])], [(["char"], [])], "parameter", None),
        ([(["type"], [])], [(["type", "type"], [])], "parameter", None),
        ([(["type"], [])], [(["type", "type="], [])], None, None),
        ([(["type"], ["static"])], [(["type"], [])], "params", None),
        ([(["type"], [])], [(["type"], ["constrained"])], None, None),
        (
            [(["int"], [])],
            [(["int"], []), (["char"], [])],
            "overload",
            Verdict.API_BREAK,
        ),
        (
            [(["int"], [])],
            [(["int"], []), (["char"], ["constrained"])],
            "overload",
            None,
        ),
        # The template that keeps the old arguments counts.
        (
            [(["int"], []), (["type"], [])],
            [(["char"], []), (["long"], [])],
            "parameter",
            Verdict.COMPATIBLE_WITH_RISK,
        ),
    ],
)
def test_a_parameter_the_function_type_does_not_name(
    old: Any, new: Any, kind: str | None, verdict: Verdict | None
) -> None:
    kinds = {
        "parameter": "template_parameter_list_changed",
        "params": "header_only_function_params_changed",
        "overload": "overload_added",
    }
    changes = list(function_head_changes(_head(*old), _head(*new), frozenset()))
    if kind is None:
        assert changes == []
    else:
        assert (changes[0].kind.value, changes[0].effective_verdict) == (
            kinds[kind],
            verdict,
        )
