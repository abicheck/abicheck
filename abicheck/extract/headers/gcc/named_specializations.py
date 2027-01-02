# SPDX-License-Identifier: Apache-2.0
"""Complete the class-template specializations the headers only name.

The native GCC side of ``extract/headers/castxml/specialization_completion``:
GCC reads the aggregate again with one ``static_assert(sizeof(X) > 0)`` per
specialization the first pass left incomplete. A line GCC rejects (a template
that is only declared, a private one, an ill-formed instantiation) is dropped
and the rest is tried again.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from ..completion_rejections import rejected_driver_lines
from ..specialization_nesting import followed_names

__all__ = ["acquire_completed", "named_specializations"]

#: GCC reruns allowed per header set, rejected-line retries included.
_MAX_ROUNDS = 6

_UNSPELLABLE = re.compile(r"[{`]|<(?:lambda|unnamed|anonymous)")
_Rows = list[dict[str, Any]]


def named_specializations(rows: _Rows, headers: Iterable[Path]) -> tuple[str, ...]:
    """Spellings of the scanned headers' specializations *rows* leave incomplete."""
    local = tuple(
        os.path.dirname(os.path.realpath(header)) + os.sep for header in headers
    )
    return tuple(
        sorted(
            {
                "::" + row["name"]
                for row in rows
                if row.get("kind") in ("record_type", "union_type")
                and row.get("complete") is False
                and row.get("dependent") is False
                and row["name"].endswith(">")
                and not _UNSPELLABLE.search(row["name"])
                and os.path.realpath(row.get("source") or "").startswith(local)
            }
        )
    )


def acquire_completed(
    wrapper: Path, headers: Iterable[Path], acquire: Callable[[], _Rows]
) -> _Rows:
    """The rows of *wrapper*, with the specializations it only names complete."""
    headers = tuple(headers)
    text = wrapper.read_text(encoding="utf-8")
    first = text.count("\n") + 1
    location = re.compile(re.escape(str(wrapper)) + r":(\d+):")
    rows = acquire()
    accepted: tuple[str, ...] = ()
    refused: set[str] = set()
    for _ in range(_MAX_ROUNDS):
        found = [
            name
            for name in followed_names(
                named_specializations(rows, headers), first_parse=not accepted
            )
            if name not in refused and name not in accepted
        ]
        if not found:
            break
        wanted = (*accepted, *found)
        wrapper.write_text(
            text + "".join(f'static_assert(sizeof({n}) > 0, "");\n' for n in wanted),
            encoding="utf-8",
        )
        try:
            rows = acquire()
        except RuntimeError as exc:
            lines = {
                number - first for number in rejected_driver_lines(str(exc), location)
            }
            rejected = {wanted[i] for i in lines if 0 <= i < len(wanted)}
            if not rejected:
                break
            refused |= rejected
        else:
            accepted = wanted
    return rows
