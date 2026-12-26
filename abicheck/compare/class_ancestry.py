# SPDX-License-Identifier: Apache-2.0
"""Which class another one derives from, by its records."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..model.entities import RecordType

__all__ = ["derives"]


def derives(types: Mapping[str, RecordType], derived: str, base: str) -> bool:
    """Whether *derived* reaches *base* through its base-class records."""
    leaf, seen, pending = base.rsplit("::", 1)[-1], set(), [derived]
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        record = types.get(name)
        if record is None:
            scope = derived.rpartition("::")[0]
            record = types.get(f"{scope}::{name}" if scope else name)
        if record is None:
            continue
        facts = (record.bases_fact, record.virtual_bases_fact)
        for spelled in [b for f in facts if f is not None for b in f.value or ()]:
            bare = spelled.partition("<")[0]
            if bare.rsplit("::", 1)[-1] == leaf:
                return True
            pending.append(spelled)
    return False
