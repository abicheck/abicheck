"""Compare the N3337 header witnesses using abicheck's Clang L4 source pipeline."""

import argparse
import csv
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from abicheck.buildsource.build_evidence import CompileUnit  # noqa: E402
from abicheck.buildsource.fact_set import incomplete_families  # noqa: E402
from abicheck.buildsource.source_diff import diff_source_abi  # noqa: E402
from abicheck.buildsource.source_extractors.clang import (  # noqa: E402
    ClangSourceExtractor,
)
from abicheck.buildsource.source_link import link_source_abi  # noqa: E402
from abiforge.model.single_factors import HEADERS  # noqa: E402


def observe(path, edit, declarations, compiler, extractor):
    path.mkdir()
    header = path / "api.hpp"
    source = path / "provider.cpp"
    header.write_text(declarations + '\nextern "C" int anchor();\n')
    source.write_text('#include "api.hpp"\nint anchor(){return 0;}\n')
    for name, contents in edit.include_files:
        (path / name).write_text(contents)
    flags = ["-std=c++11", "-I", str(path)]
    subprocess.run([compiler, *flags, "-fsyntax-only", source], check=True)
    client = subprocess.run(
        [compiler, *flags, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        input='#include "api.hpp"\n' + edit.client,
        capture_output=True,
        text=True,
    )
    if client.returncode < 0:
        raise RuntimeError(client.stderr)
    unit = CompileUnit(
        id="provider",
        directory=str(path),
        source=str(source),
        language="CXX",
        standard="c++11",
        include_paths=[str(path)],
        argv=[compiler, *flags, "-c", str(source)],
    )
    tu = extractor.extract(
        unit,
        public_header_roots=[
            str(header),
            *(str(path / name) for name, _ in edit.include_files),
        ],
    )
    incomplete = incomplete_families(tu.coverage)
    return (
        link_source_abi([tu], exported_symbols=["anchor"]),
        client.returncode == 0,
        incomplete,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang++")
    args = parser.parse_args()
    compiler = shutil.which(args.clang)
    if not compiler:
        parser.error(f"compiler unavailable: {args.clang}")
    extractor = ClangSourceExtractor(clang_bin=compiler, compiler_binary=compiler)
    edits = {e.name: e for e in HEADERS}
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        (
            "production",
            "representative_edit",
            "castxml_verdict",
            "clang_old_client_compiles",
            "clang_replacement_client_compiles",
            "source_findings",
            "incomplete_families",
        )
    )
    with (
        Path(__file__).with_name("n3337-minimum.csv").open() as file,
        TemporaryDirectory() as tmp,
    ):
        for row in csv.DictReader(file):
            edit = edits.get(row["representative_edit"])
            if edit is None:
                continue  # Parameter pairs have a separate frozen-link oracle.
            old, baseline, old_missing = observe(
                Path(tmp) / f"{edit.name}-old", edit, edit.before, compiler, extractor
            )
            new, replacement, new_missing = observe(
                Path(tmp) / f"{edit.name}-new", edit, edit.after, compiler, extractor
            )
            findings = sorted({c.kind.value for c in diff_source_abi(old, new)})
            writer.writerow(
                (
                    edit.grammar,
                    edit.name,
                    row["checker_verdict"],
                    baseline,
                    replacement,
                    " ".join(findings),
                    " ".join(sorted(set(old_missing + new_missing))),
                )
            )


if __name__ == "__main__":
    main()
