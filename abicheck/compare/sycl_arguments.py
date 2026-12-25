# SPDX-License-Identifier: Apache-2.0
"""Compare what a client passes to a named kernel with what the kernel reads."""

from __future__ import annotations

from itertools import zip_longest
from typing import Any

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.sycl_facts import UNREAD_ARGUMENT

__all__ = ["compare_sycl_arguments", "nameable"]

# A kernel a consumer can name: ``get_kernel_id<Name>()`` needs a type the
# consumer can spell. A local type (``_ZTSZ…``: a lambda or class declared in
# a function, the unnamed-lambda kernels ``-fsycl-unnamed-lambda`` names after
# their enclosing function, and a named kernel declared inside a function
# body) and the runtime's own ``sycl::_V1::detail``
# wrappers around one cannot be spelled outside the library, so their
# disappearance — a rename whenever the enclosing function's signature
# changes — loses nothing a consumer reached.
_UNNAMEABLE = (
    # AdaptiveCpp names every kernel after its lambda, never a name type.
    "_Z18__acpp_sscp_kernel",
    "_ZTSZ",
    "_ZTSN4sycl3_V16detail",
    "_ZN4sycl3_V16detail",
    "_ZNK4sycl3_V16detail",
)


def nameable(kernel: str) -> bool:
    return not kernel.startswith(_UNNAMEABLE)


def _argument_shapes(
    rows: list[dict[str, Any]],
) -> dict[tuple[str, str, str], list[str] | None]:
    shapes: dict[tuple[str, str, str], list[str] | None] = {}
    unknown_targets = set()
    for row in rows:
        if (image := row.get("kernel_arguments")) is None:
            continue
        target, arguments = image["target"], image["arguments"]
        encoding = image.get("format", "spirv")
        if encoding not in ("spirv", "zebin", "opencl-cpu-aot", "cubin"):
            continue
        if arguments is None:
            unknown_targets.add((encoding, target))
            continue
        for kernel, signature in arguments.items():
            key = (target, kernel, encoding)
            # Conflicting alternate images cannot be matched by target alone.
            shapes[key] = signature if shapes.get(key, signature) == signature else None
    # A native image whose product note could not be read might be an
    # alternate image for any product under the same DPC++ target.
    return {
        (target, kernel, encoding): shape
        for (target, kernel, encoding), shape in shapes.items()
        if (encoding, target) not in unknown_targets
        and (encoding, target.partition("@")[0]) not in unknown_targets
    }


def _positioned(rows: list[dict[str, Any]], key: tuple[str, str, str]) -> bool:
    """Every image that holds the kernel numbers its arguments as a client does."""
    target, kernel, encoding = key
    return all(
        image.get("positions_observed") is True
        for row in rows
        if (image := row.get("kernel_arguments")) is not None
        and image["target"] == target
        and image.get("format", "spirv") == encoding
        and kernel in (image["arguments"] or ())
    )


def _launch_changed(old: list[str], new: list[str]) -> bool:
    """Whether a launch that gives the old arguments fails or is misread.

    The runtime skips the value for an argument that the kernel never reads, and
    refuses a position past the last argument. The old image does not say which
    type a client gives for an argument that the old kernel never read, so a new
    read of it proves nothing.
    """
    if len(old) > len(new):
        return True
    return any(
        now != UNREAD_ARGUMENT and was not in (now, UNREAD_ARGUMENT)
        for was, now in zip_longest(old, new)
    )


def _given(
    signature: list[str], rows: list[dict[str, Any]], key: tuple[str, str, str]
) -> list[str]:
    """*signature* without the argument that no client gives.

    A kernel that takes a ``kernel_handler`` gets one more argument at the end, for
    the values of its specialization constants. A JIT image does not read it.
    """
    target, kernel, _encoding = key
    handled = any(
        any(row.get("spec_constant_count") or ())
        for row in rows
        if (image := row.get("kernel_arguments")) is not None
        and image["target"] == target
        and kernel in (image["arguments"] or ())
    )
    if handled and signature and signature[-1] == UNREAD_ARGUMENT:
        return signature[:-1]
    return signature


def _read(signature: list[str]) -> list[str]:
    return [shape for shape in signature if shape != UNREAD_ARGUMENT]


def compare_sycl_arguments(
    old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[Change]:
    before, after = _argument_shapes(old), _argument_shapes(new)
    changes = []
    for key in sorted(before.keys() & after.keys()):
        target, kernel, _encoding = key
        left, right = before[key], after[key]
        if left is None or right is None or not nameable(kernel):
            continue
        if _positioned(old, key) and _positioned(new, key):
            changed = _launch_changed(_given(left, old, key), right)
        else:
            # An older snapshot numbers only the arguments that the kernel reads.
            left, right = _read(left), _read(right)
            changed = left != right
        if changed:
            changes.append(
                make_change(
                    ChangeKind.SYCL_KERNEL_ARGUMENT_ABI_CHANGED,
                    symbol=kernel,
                    detail=target,
                    field_name=target,
                    old=f"({', '.join(left)})",
                    new=f"({', '.join(right)})",
                )
            )
    return changes
