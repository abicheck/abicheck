"""Read the Linux coverage map's Markdown obligation and interaction tables."""

import re
from pathlib import Path

MAP_FILE = (
    Path(__file__).resolve().parents[2] / "research/standard-space/coverage-map.md"
)
_ID = re.compile(r"[A-Z]+[0-9]+(?:×[A-Z]+[0-9]+)*")


def obligations(path: Path = MAP_FILE) -> dict[str, tuple[str, str]]:
    rows = {}
    active = False
    for line in path.read_text().splitlines():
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
