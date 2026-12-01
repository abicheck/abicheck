"""List a minimum selection of registered single-factor edits for N3337."""

import argparse
import csv
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from abiforge.model.single_factors import HEADERS, PARAMETERS, applies_in  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        type=Path,
        metavar="JSON",
        help="run the selected C++11 pairs and save observations",
    )
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    with Path(__file__).with_name("grammar.csv").open() as source:
        heads = sorted(
            row["production"] for row in csv.DictReader(source) if row["n3337"] == "1"
        )

    representatives = {}
    for edit in PARAMETERS + HEADERS:
        if applies_in(edit, 2011):
            representatives.setdefault(edit.grammar, edit.name)

    observations = {}
    if args.replay:
        from abiforge.run.single_factors import header_campaign, parameter_campaign

        selected = {representatives[head] for head in heads if head in representatives}
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            parameters = parameter_campaign(
                root,
                args.cc,
                "c++11",
                args.backend,
                edits=tuple(e for e in PARAMETERS if e.name in selected),
            )
            headers = header_campaign(
                root,
                args.cc,
                "c++11",
                args.backend,
                edits=tuple(e for e in HEADERS if e.name in selected),
            )
        receipt = dict(
            draft="n3337",
            compiler=args.cc,
            backend=args.backend,
            parameters=parameters,
            header_edits=headers,
        )
        args.replay.write_text(json.dumps(receipt, indent=2) + "\n")
        for row in parameters:
            observations[row["name"]] = (
                row["old_typed_client_compiles"],
                row["frozen_object_links"],
                row["checker"]["verdict"],
            )
        for row in headers:
            observations[row["name"]] = (
                row["old_client_compiles"],
                "",
                row["checker"]["verdict"],
            )

    writer = csv.writer(sys.stdout, lineterminator="\n")
    columns = ["production", "representative_edit"]
    if args.replay:
        columns.extend(
            ("old_client_compiles", "frozen_object_links", "checker_verdict")
        )
    writer.writerow(columns)
    for head in heads:
        name = representatives.get(head, "")
        row = [head, name]
        if args.replay:
            row.extend(observations[name] if name else ("", "", ""))
        writer.writerow(row)


if __name__ == "__main__":
    main()
