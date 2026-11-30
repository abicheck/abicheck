"""Generate and kernel-check a Lean certificate from fresh Forge replay CSVs."""

import argparse
import csv
import itertools
import subprocess
import tempfile
from pathlib import Path

from parameter_spelling_grid import FAMILIES, FLAGS, cases


def read_cells(path, family):
    with path.open() as stream:
        return [
            (
                family,
                r["canonical"],
                r["parameter"],
                r["flag"],
                int(r["source_exit"]),
                int(r["loader_exit"]),
            )
            for r in csv.DictReader(stream)
        ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        help="contains params-{family}-{full,compact,outcomes}.csv",
    )
    directory = parser.parse_args().directory
    full, selected, outcomes = [], [], []
    for family in FAMILIES:
        groups = cases(family)
        expected = [
            (family, g[0], p, f) for g in groups for p, f in itertools.product(g, FLAGS)
        ]
        for mode, rows, keys in (
            ("full", full, expected),
            (
                "outcomes",
                outcomes,
                [(family, g[0], g[0], FLAGS[0]) for g in groups[:2]],
            ),
            ("compact", selected, [(family, g[0], g[0], FLAGS[0]) for g in groups]),
        ):
            batch = read_cells(directory / f"params-{family}-{mode}.csv", family)
            if sorted(r[:4] for r in batch) != sorted(keys):
                raise ValueError(f"incomplete or unexpected {family} {mode} cells")
            rows.extend(batch)
    source = [
        "import AbiLean.ReplayCoverage",
        "set_option maxRecDepth 32768",
        "set_option maxHeartbeats 16000000",
        "abbrev Cell := Nat × Nat × Nat × Nat × Nat × Nat",
    ]
    # Intern text once across all modes so the kernel compares small exact IDs.
    labels = {}

    def lean_cell(row):
        ids = [labels.setdefault(field, len(labels)) for field in row[:4]]
        return str(tuple([*ids, *row[4:]]))

    for name, rows in (("full", full), ("selected", selected), ("outcomes", outcomes)):
        source.append(
            f"def {name} : List Cell := [" + ",\n".join(map(lean_cell, rows)) + "]"
        )
    source.append("""
def key (c : Cell) := (c.1, c.2.1)
def obs (c : Cell) := c.2.2.2.2
example : outcomes.length = 18 := by decide
example : outcomes.all (fun c => outcomes.any (fun r =>
    c.1 == r.1 && obs c != obs r)) = true := by decide +kernel
example : outcomes.all (fun r => selected.contains r) = true := by decide +kernel
example : selected.all (fun c => outcomes.any (fun r =>
    c.1 == r.1 && obs c == obs r)) = true := by decide +kernel
example : full.length = 1092 ∧ selected.length = 76 := by decide
example : selected.all (fun r => full.contains r) = true := by decide +kernel
example : full.all (fun c => selected.any (fun r =>
    key c == key r && obs c == obs r)) = true := by decide +kernel
""")
    project = Path(__file__).resolve().parents[3] / "formal/lean"
    subprocess.run(["lake", "build", "AbiLean.ReplayCoverage"], cwd=project, check=True)
    with tempfile.TemporaryDirectory() as tmp:
        cert = Path(tmp) / "Receipt.lean"
        cert.write_text("\n".join(source))
        subprocess.run(["lake", "env", "lean", str(cert)], cwd=project, check=True)


if __name__ == "__main__":
    main()
