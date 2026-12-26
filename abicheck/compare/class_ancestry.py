# SPDX-License-Identifier: Apache-2.0
"""Which class another one derives from, by its records."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..model.entities import RecordType

__all__ = ["derives", "left_base"]


def derives(types: Mapping[str, RecordType], derived: str, base: str) -> bool:
    """Whether *derived* reaches *base* through its base-class records."""
    return _reaches(types, derived, base)[0]


def left_base(types: Mapping[str, RecordType], derived: str, base: str) -> bool:
    """Whether *derived* provably does not have *base*: every class on the way
    up is recorded and none is it."""
    reached, unknown = _reaches(types, derived, base)
    return not reached and not unknown


def _reaches(
    types: Mapping[str, RecordType], derived: str, base: str
) -> tuple[bool, bool]:
    """Whether *base* was found, and whether a class above has no record."""
    leaf = base.partition("<")[0].rsplit("::", 1)[-1]
    seen: set[str] = set()
    pending, unknown = [derived], False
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
            unknown = True
            continue
        facts = (record.bases_fact, record.virtual_bases_fact)
        unknown |= any(f is None or not f.is_present for f in facts)
        for spelled in [b for f in facts if f is not None for b in f.value or ()]:
            bare = spelled.partition("<")[0]
            if bare.rsplit("::", 1)[-1] == leaf:
                return True, unknown
            pending.append(spelled)
    return False, unknown
