"""Validate the pilot crosswalk and list the remaining work from any directory."""
import json
from pathlib import Path

root = Path(__file__).resolve().parent
rows = json.loads((root / "cpp17-obligations.json").read_text())["obligations"]
ids = [row["id"] for row in rows]
if len(ids) != len(set(ids)):
    raise ValueError("duplicate obligation ID")
for row in rows:
    status = row["status"]
    if status == "open" and row["evidence"] is None:
        print(row["id"], row["obligation"])
    elif status not in {"measured", "proved-model"} or not (root / row["evidence"]).is_file():
        raise ValueError(row)
