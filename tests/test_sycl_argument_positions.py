# SPDX-License-Identifier: Apache-2.0
"""What a client's launch meets when a kernel's argument list changes."""

from __future__ import annotations

from typing import Any

import pytest

from abicheck.compare.sycl_arguments import compare_sycl_arguments
from abicheck.extract.sycl_argument_masks import decode_argument_mask, place_arguments
from abicheck.model.sycl_facts import UNREAD_ARGUMENT as DEAD

_KERNEL = "_ZTS1k"


def _row(arguments: list[str] | None, constants: int = 0, **image: Any) -> dict:
    return {
        "spec_constant_count": [constants],
        "kernel_arguments": {
            "target": "spir64",
            "arguments": None if arguments is None else {_KERNEL: arguments},
            "positions_observed": True,
            **image,
        },
    }


@pytest.mark.parametrize(
    ("old", "new", "broken"),
    [
        (["ptr"], ["ptr"], False),
        (["ptr"], ["i32"], True),
        # The runtime skips the value for an argument that the kernel never reads.
        (["ptr", "i32"], ["ptr", DEAD], False),
        (["ptr", DEAD], ["ptr", "i32"], False),
        # It refuses a position past the last argument.
        (["ptr", "i32"], ["ptr"], True),
        (["ptr", DEAD], ["ptr"], True),
        # The client leaves out an argument that the new kernel reads.
        (["ptr"], ["ptr", "i32"], True),
        (["ptr"], ["ptr", DEAD], False),
        ([DEAD, "i32"], ["i32", DEAD], False),
        (["i32", "f32"], ["f32", "i32"], True),
    ],
)
def test_a_launch_with_the_old_arguments(
    old: list[str], new: list[str], broken: bool
) -> None:
    changes = compare_sycl_arguments([_row(old)], [_row(new)])
    assert [c.kind.value for c in changes] == [
        "sycl_kernel_argument_abi_changed"
    ] * broken


@pytest.mark.parametrize(
    ("old", "constants", "new", "broken"),
    [
        (["ptr", DEAD], 1, ["ptr"], False),
        # Only the last argument is the compiler's own.
        (["ptr", DEAD, DEAD], 1, ["ptr"], True),
        (["ptr", "i32", DEAD], 1, ["ptr"], True),
        (["ptr", "i32"], 1, ["ptr"], True),
        (["ptr", DEAD], 0, ["ptr"], True),
        (["ptr", DEAD], 1, ["i32"], True),
    ],
)
def test_the_specialization_constant_argument_is_not_the_clients(
    old: list[str], constants: int, new: list[str], broken: bool
) -> None:
    assert bool(compare_sycl_arguments([_row(old, constants)], [_row(new)])) is broken


def test_only_read_arguments_are_compared_without_positions() -> None:
    old = [_row(["ptr"], positions_observed=False)]
    assert not compare_sycl_arguments(old, [_row(["ptr", DEAD])])
    assert compare_sycl_arguments(old, [_row(["ptr", "i32"])])


@pytest.mark.parametrize(
    "rows",
    [
        [_row(None)],
        [_row(["ptr"]), _row(["i32"])],
        [_row(["i32"], format="amdgcn")],
        [{}],
    ],
)
def test_an_unknown_signature_is_not_compared(rows: list[dict]) -> None:
    assert not compare_sycl_arguments(rows, [_row(["f32"])])


def _mask(*removed: bool) -> bytes:
    bits = sum(1 << i for i, gone in enumerate(removed) if gone)
    return len(removed).to_bytes(8, "little") + bits.to_bytes(
        (len(removed) + 7) // 8, "little"
    )


@pytest.mark.parametrize("count", [0, 1, 7, 8, 9, 17])
def test_a_mask_round_trips(count: int) -> None:
    removed = tuple(i % 3 == 1 for i in range(count))
    assert decode_argument_mask(_mask(*removed)) == removed


@pytest.mark.parametrize(
    "value", [None, b"\1", _mask(True)[:8], (1 << 40).to_bytes(8, "little") + b"\0"]
)
def test_a_damaged_mask_is_unknown(value: bytes | None) -> None:
    assert decode_argument_mask(value) is None


@pytest.mark.parametrize(
    ("mask", "expected", "observed"),
    [
        ((False, True, False), ["ptr", DEAD, "i32"], True),
        ((), ["ptr", "i32"], True),
        # A mask that is damaged or fits another signature places nothing.
        (None, ["ptr", "i32"], None),
        ((False, True), ["ptr", "i32"], None),
    ],
)
def test_arguments_take_the_positions_of_their_mask(
    mask: tuple[bool, ...] | None, expected: list[str], observed: bool | None
) -> None:
    image: dict[str, Any] = {"arguments": {"k": ["ptr", "i32"]}}
    place_arguments(image, {"k": mask})
    assert image["arguments"] == {"k": expected}
    assert image.get("positions_observed") is observed


def test_an_image_without_signatures_stays_unknown() -> None:
    image: dict[str, Any] = {"arguments": None}
    place_arguments(image, {})
    assert image == {"arguments": None}
