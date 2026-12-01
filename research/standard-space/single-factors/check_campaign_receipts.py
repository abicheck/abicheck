"""Kernel-check finite replay projections from the upper-bound ledger."""

import argparse
import csv
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def csv_rows(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def certificate(directory):
    statements = ["set_option maxRecDepth 8192", "set_option maxHeartbeats 8000000"]

    def cover(name, full, selected, counts):
        # Rows are (concrete cell, observable signature). Interning is injective
        # across BOTH lists, including nested, ordered JSON observations.
        symbols = {}

        def encode(rows):
            pairs = []
            for row in rows:
                pair = []
                for value in row:
                    token = json.dumps(value, sort_keys=True)
                    pair.append(symbols.setdefault(token, len(symbols)))
                pairs.append(tuple(pair))
            return str(pairs)

        for suffix, rows in (("Full", full), ("Selected", selected)):
            statements.append(
                f"def {name}{suffix} : List (Nat × Nat) := {encode(rows)}"
            )
        f, s = name + "Full", name + "Selected"
        statements.append(f"""example : {f}.length = {counts[0]} ∧ {s}.length = {counts[1]}
          ∧ ({f}.map Prod.fst).Nodup ∧ ({s}.map Prod.fst).Nodup
          ∧ {s}.all (fun r => {f}.contains r) = true
          ∧ {f}.all (fun c => {s}.any (fun r => r.2 == c.2)) = true := by decide +kernel""")

    def m1(mode):
        rows = [
            line.split()
            for line in (directory / f"work-m1-{mode}").read_text().splitlines()
        ]
        return [(r[:2], r[2:]) for r in rows]

    cover("mOne", m1("full"), m1("compact"), (16, 2))

    options = csv_rows(HERE / "provider-replay.csv")

    def option(r):
        return r["flag"], (r["replay_sha256"], r["observed"])

    by_flag = {r["flag"]: r for r in options}
    for r in options:
        if (
            option(r)[1] != option(by_flag[r["representative"]])[1]
            or r["matches_reference"] != "1"
        ):
            raise ValueError(r["flag"])
    cover(
        "options",
        list(map(option, options)),
        [option(r) for r in options if r["flag"] == r["representative"]],
        (253, 20),
    )

    axes = ("dialect", "opt", "enum", "pack", "rtti", "character")
    fields = ("layout", "joint_symbol", "dialect_symbol")

    def grid(mode, columns):
        return [
            (tuple(r[k] for k in axes), tuple(r[k] for k in columns))
            for r in csv_rows(directory / f"work-{mode}.csv")
        ]

    cover("joint", grid("full", fields), grid("joint", fields), (64, 32))
    statements.append(
        "example : (jointSelected.map Prod.snd).Nodup := by decide +kernel"
    )
    statements.append("example : 64 * 64 = 4096 ∧ 32 * 32 = 1024 := by decide")
    for field, active in zip(
        fields,
        [("enum", "pack", "character"), ("opt", "rtti"), ("dialect",)],
        strict=True,
    ):
        columns = (*active, field)
        cover(
            field.replace("_", ""),
            grid("full", columns),
            grid("separate", columns),
            (64, 8),
        )

    for std, name in (("c17", "arrayC"), ("c++17", "arrayCpp")):

        def load(mode):
            return json.loads(
                (directory / f"work-layout-{std}-{mode}.json").read_text()
            )["results"]

        full, compact = load("full"), load("compact")
        rows, selected = [], []
        if len(full) != len(compact):
            raise ValueError(std)
        for a, b in zip(full, compact, strict=True):
            rep = b.pop("client_provider")
            if a != b:
                raise ValueError((std, a, b))
            row = ((a["old"], a["new"]), (a["old"], rep, a["actual"]))
            rows.append(row)
            if rep == a["new"]:
                selected.append(row)
        cover(name, rows, selected, (144, 72))

    audit = json.loads((directory / "option-input-final.json").read_text())[
        "option_trials"
    ]
    flags = [r["flag"] or "(baseline)" for r in audit]
    if set(flags) != set(by_flag) or any(
        sum(k in r for k in ("header_snapshot_sha256", "dwarf_snapshot_sha256")) != 1
        for r in audit
    ):
        raise ValueError("option inventory or acquisition lane changed")
    if len(audit) != 253:
        raise ValueError("incomplete option audit")
    for lane, n in (("header", 94), ("dwarf", 159)):
        key = lane + "_snapshot_sha256"
        digests = [r[key] for r in audit if key in r]
        ids = {v: i for i, v in enumerate(sorted(set(digests)))}
        statements.append(f"def {lane} : List Nat := {[ids[v] for v in digests]}")
        statements.append(
            f"example : {lane}.length = {n} ∧ {lane}.Nodup := by decide +kernel"
        )

    # Four source bases denote the same fixed int template argument in the
    # language model. Compiler correspondence is measured by literal_reduction.py.
    statements.append("""def literalKey (cell : Fin 4 × Fin 256) := cell.2
example (c : Fin 4 × Fin 256) : literalKey (0, c.2) = literalKey c := rfl
example : 4 * 256 = 1024 := rfl""")
    return "\n".join(statements)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "Ledger.lean"
        source.write_text(certificate(args.directory))
        subprocess.run(
            ["lake", "env", "lean", str(source)],
            cwd=HERE.parents[2] / "formal/lean",
            check=True,
        )
