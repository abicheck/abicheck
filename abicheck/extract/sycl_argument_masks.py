# SPDX-License-Identifier: Apache-2.0
"""Give each native kernel argument the position that a client uses.

DPC++ removes an argument that a kernel never reads and records its position in
the kernel's ``SYCL/kernel param opt`` property: a bit count, then one bit for
each argument, set when the device code lacks it. The runtime skips the value
that a client gives for such a position. The device image alone numbers only the
arguments that are left, so the same position can mean two arguments.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..model.sycl_facts import UNREAD_ARGUMENT

_MAX_ARGUMENTS = 4096


def decode_argument_mask(value: bytes | None) -> tuple[bool, ...] | None:
    """The removed positions, or None for a value that does not describe them."""
    if value is None or len(value) < 8:
        return None
    count = int.from_bytes(value[:8], "little")
    bits = value[8:]
    if count > _MAX_ARGUMENTS or len(bits) < (count + 7) // 8:
        return None
    return tuple(bool(bits[i // 8] >> (i % 8) & 1) for i in range(count))


def place_arguments(
    image: dict[str, Any], masks: Mapping[str, tuple[bool, ...] | None]
) -> None:
    """Number *image*'s signatures as a client does.

    ``positions_observed`` says that every signature is so numbered. It is left out
    when a mask does not fit its signature: the numbers are then the device's own.
    """
    signatures = image.get("arguments")
    if not isinstance(signatures, dict):
        return
    placed: dict[str, list[str] | None] = {}
    for kernel, signature in signatures.items():
        mask = masks.get(kernel, ())
        if signature is None or mask == ():
            placed[kernel] = signature
            continue
        if mask is None or mask.count(False) != len(signature):
            return
        live = iter(signature)
        placed[kernel] = [UNREAD_ARGUMENT if gone else next(live) for gone in mask]
    image["arguments"] = placed
    image["positions_observed"] = True
