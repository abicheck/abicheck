"""Read the Linux coverage map's Markdown obligation and interaction tables."""

import itertools
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

MAP_FILE = (
    Path(__file__).resolve().parents[2] / "research/standard-space/coverage-map.md"
)
_ID = re.compile(r"[A-Z]+[0-9]+(?:×[A-Z]+[0-9]+)*")


def obligations(path: Path = MAP_FILE) -> dict[str, tuple[str, str]]:
    rows = {}
    active = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            active = False
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if cells[0] in {"ID", "Candidate"}:
            active = True
            continue
        if not active or cells[0].startswith("---"):
            continue
        if len(cells) != 3 or not _ID.fullmatch(cells[0]) or not all(cells):
            raise ValueError(f"Malformed coverage-map row in {path}: {line}")
        label, operation, control = cells
        if label in rows:
            raise ValueError(f"Duplicate coverage-map ID {label}")
        rows[label] = (operation, control)
    if not rows:
        raise ValueError(f"No coverage-map obligations in {path}")
    return rows


# A Linux x86-64 Row has a one-byte tag and sibling, optionally followed
# by one or two tail bytes. The exported array has seven elements.
LAYOUT_AXES = {
    "signed_tag": (False, True),
    "tag_at_offset_one": (False, True),
    "stride_bytes": (2, 3, 4),
}


def layout_transition_coverage(
    results: Iterable[Mapping[str, Any]],
) -> dict[str, object]:
    """Require one receipt per directed transition, including identities."""
    states = tuple(itertools.product(*LAYOUT_AXES.values()))
    missing = set(itertools.product(states, repeat=2))
    seen = set()
    for row in results:
        key = tuple(row["old"]), tuple(row["new"])
        if key in seen:
            raise ValueError(f"duplicate layout transition: {key}")
        if key not in missing:
            raise ValueError(f"unexpected layout transition: {key}")
        seen.add(key)
        missing.remove(key)
    if missing:
        raise ValueError(
            f"missing {len(missing)} layout transitions, first: {min(missing)}"
        )
    partitions = {"preserved": 0, "offset_only": 0, "stride_only": 0, "both": 0}
    for old, new in seen:
        offset_changed = old[1] != new[1]
        stride_changed = old[2] != new[2]
        if offset_changed:
            name = "both" if stride_changed else "offset_only"
        else:
            name = "stride_only" if stride_changed else "preserved"
        partitions[name] += 1
    return {
        "address_partition": partitions,
        "axes": LAYOUT_AXES,
        "map_obligations": ["A2", "A3"],
        "observation": "tag byte address relative to array base",
        "indices": [0, 1, 2, 3],
        "states": len(states),
        "directed_transitions": len(seen),
        "identity_controls": len(states),
    }
