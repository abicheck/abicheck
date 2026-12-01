"""Compile lookup witnesses inferred from a baseline public header on both releases."""

import argparse
import csv
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from abicheck.diff_build_config import diff_matrix
from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.workflows.compare_policy import compare_snapshots
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.single_factors import HEADERS, applies_in
from abiforge.run.single_factors import DRAFT, inspect, run

# The replay targets the namespace-scope, inherited overload and repeated
# inclusion shapes of the single-factor corpus. Inspect the old header only.
EDITS = {
    "rename-namespace-alias",
    "retarget-namespace-alias",
    "remove-using-directive",
    "using-overload",
    "remove-header-guard",
}


def witnesses(header, std):
    tree = json.loads(
        run(
            [
                "clang++",
                "-x",
                "c++",
                "-std=" + std,
                "-fsyntax-only",
                "-Xclang",
                "-ast-dump=json",
                header,
            ],
            header.parent,
        ).stdout
    )
    nodes = tree["inner"]
    namespaces = {n["id"]: n for n in nodes if n["kind"] == "NamespaceDecl"}
    bodies = {"double-include": '#include "api.hpp"'}
    for node in nodes:
        kind = node["kind"]
        if kind in {"NamespaceAliasDecl", "UsingDirectiveDecl"}:
            alias = kind == "NamespaceAliasDecl"
            target = namespaces[
                node["aliasedNamespace" if alias else "nominatedNamespace"]["id"]
            ]
            prefix = node["name"] + "::" if alias else ""
            if alias:
                bodies["namespace-" + node["name"]] = (
                    "namespace Witness = ::" + node["name"] + ";"
                )
            for member in target.get("inner", ()):
                if member["kind"] == "CXXRecordDecl" and member.get(
                    "completeDefinition"
                ):
                    name = member["name"]
                    for qualified in {prefix + name, target["name"] + "::" + name}:
                        bodies["type-" + qualified] = (
                            "using Witness = ::" + qualified + ";"
                        )
        elif kind == "CXXRecordDecl" and node.get("completeDefinition"):
            for member in node.get("inner", ()):
                if member["kind"] != "UsingDecl":
                    continue
                qualified = member["name"]
                name = qualified.split("::")[-1]
                for method in (name, qualified):
                    bodies[node["name"] + "." + method] = (
                        f"void witness({node['name']}& x) {{ x.{method}(); }}"
                    )
    return bodies


def capture(header, std, bodies):
    root = header.parent
    so = root / "libprobe.so"
    flags = ["-std=" + std, "-I" + str(root)]
    run(
        ["g++", *flags, "-shared", "-fPIC", "-s", "-x", "c++", "-", "-o", so],
        root,
        '#include "api.hpp"\nextern "C" int anchor(){return 0;}',
    )
    snapshot = inspect(so, header, "castxml", flags)
    spec = parse_probe_spec(
        {
            "name": "header-lookup",
            "release_root": str(root),
            "configurations": [
                {
                    "id": name,
                    "compiler": compiler,
                    "flags": [flags[0], "-pedantic-errors"],
                    "include_dirs": [str(root)],
                }
                for name, compiler in (("gcc", "g++"), ("clang", "clang++"))
            ],
            "probes": [
                {"name": name.replace("::", "."), "headers": ["api.hpp"], "body": body}
                for name, body in sorted(bodies.items())
            ],
        }
    )
    matrix = run_probe_matrix(
        spec,
        library_name="probe",
        version=root.name,
        work_dir=root / "objects",
        snapshot=False,
    )
    outcomes = {}
    for row in matrix.results:
        if row.error and not row.error.startswith("compilation failed (rc=1):"):
            raise RuntimeError(row.error)
        if not row.error and not row.object_path:
            raise RuntimeError(("missing compiler result", row.probe_id))
        outcomes[row.configuration_id, row.probe_id] = bool(row.object_path)
    return snapshot, matrix, outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--std", choices=DRAFT, action="append")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        (
            "standard",
            "edit",
            "old_header_witness",
            "gcc",
            "clang",
            "l2",
            "with_header_probes",
        )
    )
    for std in args.std or DRAFT:
        for edit in HEADERS:
            if edit.name not in EDITS or not applies_in(
                edit, STANDARD_BY_NAME[std].year
            ):
                continue
            with TemporaryDirectory() as tmp:
                headers = []
                for side, source in (("old", edit.before), ("new", edit.after)):
                    path = Path(tmp) / side / "api.hpp"
                    path.parent.mkdir()
                    path.write_text(source + "\n")
                    headers.append(path)
                candidates = witnesses(headers[0], std)
                old, old_matrix, before = capture(headers[0], std, candidates)
                new, new_matrix, after = capture(headers[1], std, candidates)
                findings = diff_matrix(old_matrix, new_matrix)
                expected = {
                    f"{cc}/{name}"
                    for (cc, name), built in before.items()
                    if built and not after[cc, name]
                }
                observed = {
                    f.symbol
                    for f in findings
                    if f.kind.value == "consumer_probe_rejected"
                }
                l2 = compare_snapshots(old, new).verdict.name
                combined = compare_snapshots(
                    old, new, extra_changes=findings
                ).verdict.name
                if not expected or expected != observed or combined != "API_BREAK":
                    raise ValueError((std, edit.name, expected, observed, combined))
                for name in sorted(candidates):
                    probe = name.replace("::", ".")
                    outcomes = [
                        "invalid-baseline"
                        if not before[cc, probe]
                        else "accepted"
                        if after[cc, probe]
                        else "rejected"
                        for cc in ("gcc", "clang")
                    ]
                    if outcomes[0] != outcomes[1]:
                        raise ValueError((std, edit.name, name, outcomes))
                    writer.writerow((std, edit.name, name, *outcomes, l2, combined))


if __name__ == "__main__":
    main()
