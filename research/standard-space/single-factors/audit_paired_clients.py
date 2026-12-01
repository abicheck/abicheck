"""Measure default checker verdicts with and without paired compiler probes."""

import argparse
import csv
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from abicheck.diff_build_config import diff_matrix
from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.workflows.compare_policy import compare_snapshots
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.consumer_witnesses import probe_manifest
from abiforge.model.single_factor_edits import ParameterEdit
from abiforge.model.single_factors import HEADERS, PARAMETERS, TYPES, applies_in
from abiforge.run.single_factors import DRAFT, inspect, run


def release(root, edit, std, replacement):
    root.mkdir()
    decl = edit.after if replacement else edit.before
    param = isinstance(edit, ParameterEdit)
    if param:
        header = TYPES + f"\nvoid probe({decl});"
        body = f"void probe({decl}) {{}}"
    else:
        header = decl + '\nextern "C" int anchor();'
        body = "int anchor(){return 0;}"
        for name, contents in edit.include_files:
            (root / name).write_text(contents)
    api = root / "api.hpp"
    api.write_text(header + "\n")
    so = root / "libprobe.so"
    flags = [f"-std={std}", f"-I{root}"]
    run(
        ["g++", *flags, "-shared", "-fPIC", "-s", "-x", "c++", "-", "-o", so],
        root,
        '#include "api.hpp"\n' + body,
    )
    spec = parse_probe_spec(probe_manifest(edit, root, standard=std))
    matrix = run_probe_matrix(
        spec,
        library_name="probe",
        version=root.name,
        work_dir=root / "objects",
        snapshot=False,
    )
    return inspect(so, api, "castxml", flags), matrix


def measure(root, edit, std):
    a, old = release(root / "old", edit, std, False)
    b, new = release(root / "new", edit, std, True)
    for result in old.results:
        if result.error or not result.object_path:
            raise RuntimeError((std, edit.name, "baseline", result.error))
    rejected = []
    for r in new.results:
        if r.error:
            if (
                not r.error.startswith("compilation failed (rc=1):")
                or r.probe_id != "client"
            ):
                raise RuntimeError((std, edit.name, r.probe_id, r.error))
            rejected.append(r.configuration_id)
        elif not r.object_path:
            raise RuntimeError((std, edit.name, "missing compiler observation"))
    expected_rejections = [] if edit.compatible else ["clang", "gcc"]
    if sorted(rejected) != expected_rejections:
        raise ValueError((std, edit.name, rejected, expected_rejections))
    link = ""
    if isinstance(edit, ParameterEdit):
        obj = next(r.object_path for r in old.results if r.configuration_id == "gcc")
        for side in ("old", "new"):
            proc = run(
                ["g++", obj, "-L.", "-lprobe", "-o", "linked"], root / side, check=False
            )
            if proc.returncode and (
                side == "old" or "undefined reference" not in proc.stderr
            ):
                raise RuntimeError(proc.stderr)
        link = "rejected" if proc.returncode else "passed"
    l2 = compare_snapshots(a, b)
    combined = compare_snapshots(a, b, extra_changes=diff_matrix(old, new))
    found = sorted(
        c.symbol for c in combined.changes if c.kind.value == "consumer_probe_rejected"
    )
    return dict(
        standard=std,
        family="parameter" if isinstance(edit, ParameterEdit) else "header",
        edit=edit.name,
        rejected_clients=" ".join(sorted(rejected)),
        frozen_link=link,
        l2=l2.verdict.name,
        with_probes=combined.verdict.name,
        attributed_probes=" ".join(found),
        production=edit.grammar,
        l2_kinds=" ".join(sorted({c.kind.value for c in l2.changes})),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--std", choices=DRAFT, required=True)
    parser.add_argument(
        "--edit", action="append", help="restrict to named registered edits"
    )
    args = parser.parse_args()
    edits = [
        e
        for e in (*PARAMETERS, *HEADERS)
        if applies_in(e, STANDARD_BY_NAME[args.std].year)
    ]
    if args.edit:
        names = set(args.edit)
        edits = [e for e in edits if e.name in names]
        missing = names - {e.name for e in edits}
        if missing:
            parser.error(f"unavailable edits for {args.std}: {sorted(missing)}")
    writer = None
    mismatches = []
    for edit in edits:
        with TemporaryDirectory() as tmp:
            row = measure(Path(tmp), edit, args.std)
        if writer is None:
            writer = csv.DictWriter(
                sys.stdout, fieldnames=list(row), lineterminator="\n"
            )
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()
        rejected = row["rejected_clients"].split()
        if (
            row["attributed_probes"].split() != [f"{name}/client" for name in rejected]
            or (rejected and row["with_probes"] not in {"API_BREAK", "BREAKING"})
            or (row["frozen_link"] == "rejected" and row["with_probes"] != "BREAKING")
            or (
                row["frozen_link"]
                and ((row["frozen_link"] == "passed") != edit.compatible)
            )
        ):
            mismatches.append(edit.name)
    if mismatches:
        raise SystemExit(f"unexplained client outcomes: {mismatches}")


if __name__ == "__main__":
    main()
