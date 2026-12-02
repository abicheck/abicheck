"""Replay coroutine body edits through compiler execution and source comparison."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from pathlib import Path

from abicheck.workflows.compare_policy import compare_snapshots
from abiforge.checkers.abicheck import snapshot
from abiforge.model.coroutine_bodies import COROUTINE_HEADERS, PUBLIC_FUNCTION, header
from abiforge.run.single_factors import run

TABLE = Path(__file__).resolve().parents[1] / "fixtures/coroutine_bodies.csv"
REPO = TABLE.parents[2]
COMPILERS = ("g++", "clang++")

_CLIENT = """#include "api.hpp"
#include <cstdio>
int main(int argc, char** argv) {
  if (argc != 2 || argv[1][0] < '0' || argv[1][0] > '2' || argv[1][1] != '\\0')
    return 1;
  auto result = fixture::produce(argv[1][0] - '0');
  std::printf("%d\\n", result.result());
}
"""


def build_release(root, edit, declaration, standard, compiler):
    root.mkdir()
    for name, source in edit.include_files:
        (root / name).write_text(source)
    (root / "api.hpp").write_text(declaration)
    provider = root / "provider.cpp"
    provider.write_text('#include "api.hpp"\nint anchor() { return 0; }\n')
    flags = [f"-std={standard}", "-pedantic-errors"]
    compile_args = [compiler, *flags, "-fPIC", "-c", provider, "-o", "provider.o"]
    run(compile_args, root)
    (root / "exports.map").write_text("{ local: *; };\n")
    run(
        [
            compiler,
            "-shared",
            "-Wl,--version-script=exports.map",
            "provider.o",
            "-o",
            "libprobe.so",
        ],
        root,
    )
    if run(["nm", "-D", "--defined-only", "libprobe.so"], root).stdout.strip():
        raise ValueError(
            f"{root}: unexpected binary exports in the inline-only fixture"
        )
    (root / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "directory": str(root),
                    "file": str(provider),
                    "arguments": list(map(str, compile_args)),
                }
            ]
        )
    )
    for consumer in COMPILERS:
        run([consumer, *flags, "-x", "c++", "-", "-o", root / consumer], root, _CLIENT)


def compare_source(old, new, report, standard):
    args = [
        sys.executable,
        "-m",
        "abicheck",
        "compare",
        old / "libprobe.so",
        new / "libprobe.so",
        "--set",
        "compile.frontend=clang",
        "--set",
        f"compile.std={standard}",
        "--depth",
        "source",
        "--contract",
        "all",
        "-o",
        f"json={report}",
    ]
    for side, path in (("old", old), ("new", new)):
        args.extend(("-H", f"{side}={path / 'api.hpp'}", "--sources", f"{side}={path}"))
        args.extend(("-H", f"{side}={path / 'coroutine_fixture.hpp'}"))
        args.extend(("--build-info", f"{side}={path / 'compile_commands.json'}"))
    comparison = run(args, REPO, check=False)
    if comparison.returncode != 0 or not report.is_file():
        raise ValueError(comparison.stderr)
    return json.loads(report.read_text())


def check_releases(root, old, new, snapshots, standard, *, changed, renamed=False):
    headers = compare_snapshots(snapshots[old], snapshots[new])
    if headers.verdict.name != "NO_CHANGE" or headers.changes:
        raise ValueError(
            (root.name, old.name, new.name, headers.verdict, headers.changes)
        )
    report = compare_source(old, new, root / f"{old.name}-{new.name}.json", standard)
    findings = sorted(
        [change["kind"], change["symbol"]] for change in report["changes"]
    )
    expected_findings = [["inline_body_changed", PUBLIC_FUNCTION]] if changed else []
    expected_verdict = "COMPATIBLE_WITH_RISK" if changed else "NO_CHANGE"
    expected = (expected_verdict, expected_findings)
    actual = (report["verdict"], findings)
    # The source graph can record the local rename even though its L4 body
    # fingerprint stays equivalent. Keep that separate finding in the receipt.
    rename_only = ("COMPATIBLE_WITH_RISK", [["declaration_renamed", "saved"]])
    if actual != expected and not (renamed and actual == rename_only):
        raise ValueError((root.name, old.name, new.name, report["verdict"], findings))
    return {
        "header_verdict": headers.verdict.name,
        "source_verdict": report["verdict"],
        "source_findings": findings,
    }


def measure_runtime(release: Path, value: int) -> int:
    gcc, clang = (
        int(run([release / compiler, str(value)], release).stdout)
        for compiler in COMPILERS
    )
    if gcc != clang:
        raise ValueError((release, value, "GCC/Clang disagreement", gcc, clang))
    return gcc


def replay(root: Path, standard: str, cc: str, backend: str, *, reduced: bool):
    with TABLE.open() as file:
        cases = [
            tuple(map(int, row))
            for row in csv.reader(file)
            if not reduced or row[-1] == "1"
        ]
    rows, controls = [], []
    for edit in COROUTINE_HEADERS:
        directory = root / edit.grammar
        directory.mkdir()
        releases = [directory / str(side) for side in range(3)]
        snapshots = {}
        for path, declaration in zip(
            releases,
            (edit.before, edit.after, header(edit.grammar, 1, rename=True)),
            strict=True,
        ):
            build_release(path, edit, declaration, standard, cc)
            view = snapshot(
                path / "libprobe.so",
                [path / "api.hpp", path / "coroutine_fixture.hpp"],
                version="1",
                is_cxx=True,
                backend=backend,
                gcc_options=f"-std={standard}",
            )
            if not view.from_headers or view.ast_producer != backend:
                raise ValueError(
                    f"{edit.grammar} {path.name}: {backend} header evidence unavailable"
                )
            snapshots[path] = view
        observed = {}
        for old, new, _, _, _, _ in cases:
            if (old, new) not in observed:
                observed[old, new] = check_releases(
                    directory,
                    releases[old],
                    releases[new],
                    snapshots,
                    standard,
                    changed=old != new,
                )
        rename = check_releases(
            directory,
            releases[0],
            releases[2],
            snapshots,
            standard,
            changed=False,
            renamed=True,
        )
        runtime = {}
        for old, new, value, first, second, _ in cases:
            for side, expected in ((old, first), (new, second)):
                key = side, value
                if key not in runtime:
                    runtime[key] = measure_runtime(releases[side], value)
                if runtime[key] != expected:
                    raise ValueError((edit.grammar, key, runtime[key], expected))
            rows.append(
                dict(
                    rule=edit.grammar,
                    old=old,
                    new=new,
                    input=value,
                    old_result=first,
                    new_result=second,
                    **observed[old, new],
                )
            )
        for value in range(3):
            if measure_runtime(releases[2], value) != value:
                raise ValueError((edit.grammar, value, "alpha-renamed control"))
        controls.append(dict(rule=edit.grammar, **rename))
    return dict(
        standard=standard,
        producer=cc,
        header_backend=backend,
        rows=rows,
        rename_controls=controls,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--std", choices=("c++20", "c++23", "c++26"), default="c++20")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        result = replay(
            Path(work), args.std, args.cc, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
