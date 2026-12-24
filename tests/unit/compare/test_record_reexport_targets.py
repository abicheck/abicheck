"""Which records a public using-declaration publishes."""

from __future__ import annotations

import pytest

from abicheck.model.record_reexport_targets import reexported_records

RECORDS = {
    "lib::detail::Box",
    "lib::detail::Box<int>",
    "lib::detail::Box<lib::detail::Bag<int>, 2>",
    "lib::detail::Bag<int>",
    "lib::detail::Box<int>::Node",
    "lib::other::Box<int>",
}


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        (None, {}),
        ({"lib::Bag": "lib::detail::Missing"}, {}),
        ({"lib::impl::Box": "lib::detail::Box"}, {}),
        (
            {"lib::Box": "lib::detail::Box"},
            {
                "lib::detail::Box": "lib::Box",
                "lib::detail::Box<int>": "lib::Box<int>",
                "lib::detail::Box<lib::detail::Bag<int>, 2>": (
                    "lib::Box<lib::detail::Bag<int>, 2>"
                ),
            },
        ),
    ],
)
def test_a_published_template_publishes_its_specializations(
    table: dict[str, str] | None, expected: dict[str, str]
) -> None:
    assert reexported_records(table, RECORDS, lambda n: "::impl::" in n) == expected
