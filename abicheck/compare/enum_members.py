# SPDX-License-Identifier: Apache-2.0
"""Match removed and added enumerators by value when both names are unique."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping


def enum_renames(old: Mapping[str, int], new: Mapping[str, int]) -> dict[str, str]:
    def unmatched(
        side: Mapping[str, int], other: Mapping[str, int]
    ) -> dict[int, list[str]]:
        groups: dict[int, list[str]] = defaultdict(list)
        for name, value in side.items():
            if name not in other:
                groups[value].append(name)
        return groups

    removed = unmatched(old, new)
    added = unmatched(new, old)
    return {
        names[0]: added[value][0]
        for value, names in removed.items()
        if len(names) == 1 and len(added.get(value, ())) == 1
    }
