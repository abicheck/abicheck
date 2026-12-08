# SPDX-License-Identifier: Apache-2.0
"""Report unread kernel arguments from stored and live SYCL image evidence."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from ._unobserved_finding import Side, UnobservedFinding

if TYPE_CHECKING:
    from ...model import AbiSnapshot

SYCL_ARGUMENT_GAP_DIMENSION = "SYCL kernel argument signatures"


def sycl_argument_findings(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[UnobservedFinding]:
    findings: list[UnobservedFinding] = []
    sides: tuple[tuple[Side, AbiSnapshot | None], ...] = (("old", old), ("new", new))
    for side, snap in sides:
        if snap is None or snap.elf is None:
            continue
        unread: defaultdict[str, set[str]] = defaultdict(set)
        for row in snap.elf.sycl_kernel_requirements or ():
            image = row.get("kernel_arguments")
            if not isinstance(image, dict) or "arguments" not in image:
                continue
            recorded_target = image.get("target")
            target = (
                recorded_target
                if isinstance(recorded_target, str) and recorded_target
                else "unidentified target"
            )
            arguments = image["arguments"]
            names = row.get("kernels")
            if arguments is None and isinstance(names, list):
                unread[target].update(name for name in names if isinstance(name, str))
            elif isinstance(arguments, dict):
                unread[target].update(
                    name for name, shape in arguments.items() if shape is None
                )
        for target, kernels in sorted(unread.items()):
            if kernels:
                findings.append(
                    UnobservedFinding(
                        SYCL_ARGUMENT_GAP_DIMENSION,
                        side,
                        f"{SYCL_ARGUMENT_GAP_DIMENSION} unavailable on the {side} side "
                        f"({target}: {', '.join(sorted(kernels))})",
                    )
                )
    return findings
