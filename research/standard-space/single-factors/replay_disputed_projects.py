"""Run the source-depth CLI on residual N3337 cases and later-edition headers."""

import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from abicheck.probe_harness import parse_probe_spec, run_probe_matrix
from abicheck.storage.snapshot_codec import write_snapshot
from abicheck.workflows.findings import write_matrix_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.consumer_witnesses import PROJECT_CONTROLS, probe_manifest
from abiforge.model.single_factors import HEADERS


def release(path, declarations, edit, expect_rejection, frontend, expose_record):
    dialect_flag = f"-std=c++{edit.since % 100}"
    include = path / "include"
    include.mkdir(parents=True)
    header = include / "api.hpp"
    exposure = 'extern "C" void expose(S*);\n' if expose_record else ""
    header.write_text(declarations + '\nextern "C" int anchor();\n' + exposure)
    for name, contents in edit.include_files:
        (include / name).write_text(contents)
    # No client body is part of the provider's compile database.
    src = path / "provider.cpp"
    definition = "void expose(S*){}\n" if expose_record else ""
    src.write_text('#include "api.hpp"\nint anchor(){return 0;}\n' + definition)
    args = [
        "g++",
        dialect_flag,
        "-Iinclude",
        "-fPIC",
        "-c",
        src.name,
        "-o",
        "provider.o",
    ]
    subprocess.run(args, cwd=path, check=True)
    library = path / "libprobe.so"
    subprocess.run(
        ["g++", "-shared", "-s", "provider.o", "-o", library], cwd=path, check=True
    )
    spec = parse_probe_spec(probe_manifest(edit, include))
    work = path / "probes"
    matrix = run_probe_matrix(
        spec, library_name="probe", version=path.name, work_dir=work, snapshot=False
    )
    write_matrix_snapshot(matrix, path / "probes.json")
    diagnostics = {}
    for result in matrix.results:
        if expect_rejection and result.probe_id == "client":
            message = result.error or ""
            if (
                not message.startswith("compilation failed (rc=1):")
                or ": error:" not in message
            ):
                raise ValueError((edit.name, result))
            diagnostics[result.configuration_id] = message.replace(str(path) + "/", "")
        elif result.error or not result.object_path:
            raise ValueError((edit.name, result))
    # Only the provider belongs to the project and its source replay.
    shutil.rmtree(work)
    db = path / "compile_commands.json"
    db.write_text(
        json.dumps(
            [
                dict(
                    directory=str(path),
                    file=str(src),
                    output="provider.o",
                    arguments=args,
                )
            ]
        )
    )
    snap = snapshot(
        library,
        [header],
        version="1",
        is_cxx=True,
        backend=frontend,
        gcc_options=dialect_flag,
        build_info=db,
        sources=path,
    )
    if not snap.build_source or snap.build_source.source_abi is None:
        raise RuntimeError(f"missing source surface for {path}")
    out = path / "provider.abi.json"
    write_snapshot(snap, out)
    producer = snap.build_source.source_abi.coverage["fact_set"]["producer"]
    return out, diagnostics, producer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument(
        "--expose-record",
        action="store_true",
        help="run designated-init with S also used by an exported function",
    )
    parser.add_argument(
        "--with-probes",
        action="store_true",
        help="compare with matched consumer compiler evidence",
    )
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        (
            "edit",
            "production",
            "standard",
            "frontend",
            "exported_record",
            "source_producer",
            "gcc_replacement_error",
            "clang_replacement_error",
            "sibling_control",
            "source_verdict",
            "cli_exit",
            "findings",
        )
    )
    with TemporaryDirectory() as tmp:
        for edit in HEADERS:
            if args.expose_record and edit.name != "designated-init":
                continue
            if edit.name not in PROJECT_CONTROLS:
                continue
            root = Path(tmp) / edit.name
            old, _, old_producer = release(
                root / "old",
                edit.before,
                edit,
                False,
                args.frontend,
                args.expose_record,
            )
            new, error, producer = release(
                root / "new", edit.after, edit, True, args.frontend, args.expose_record
            )
            if old_producer != producer:
                raise ValueError((edit.name, old_producer, producer))
            evidence = []
            if args.with_probes:
                for side in ("old", "new"):
                    evidence.extend(
                        ["--build-info", f"{side}={root / side / 'probes.json'}"]
                    )
            result = subprocess.run(
                [
                    "abicheck",
                    "compare",
                    old,
                    new,
                    "--depth",
                    "source",
                    "-o",
                    "json=-",
                    *evidence,
                ],
                text=True,
                capture_output=True,
                timeout=120,
            )
            if result.returncode not in (0, 1, 2, 4):
                raise RuntimeError(
                    (edit.name, result.returncode, result.stderr, result.stdout[:1000])
                )
            report = json.loads(result.stdout)
            findings = sorted({c["kind"] for c in report["changes"]})
            if args.with_probes and (
                "consumer_probe_rejected" not in findings or result.returncode == 0
            ):
                raise ValueError((edit.name, report["verdict"], findings))
            writer.writerow(
                (
                    edit.name,
                    edit.grammar,
                    f"c++{edit.since % 100}",
                    args.frontend,
                    args.expose_record,
                    producer,
                    error["gcc"],
                    error["clang"],
                    "both compile",
                    report["verdict"],
                    result.returncode,
                    " ".join(findings),
                )
            )


if __name__ == "__main__":
    main()
