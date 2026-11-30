"""Audit every applicable parameter and header edit, retaining client diagnostics."""

import argparse
import csv
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from replay_header_sources import (
    ClangSourceExtractor,
    compile_client,
    diff_source_abi,
    observe,
)

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.single_factors import HEADERS, applies_in
from abiforge.run.single_factors import DRAFT, header_campaign, parameter_campaign

# A second use of the *same* changed header that remains valid on both sides.
# These isolate the dependency that makes each of the 14 disputed clients fail.
SIBLINGS = {
    "using-overload": "void use(D d){d.f(1); d.B::f();}",
    "retarget-namespace-alias": "A::X item;",
    "remove-using-directive": "api::X item;",
    "dynamic-throw-contract": "void use(){f();}",
    "override-exception-list": "struct D:B{void f() throw(int) override;};",
    "conditional-noexcept": "void use(){f();}",
    "lookup-original-namespace": "A::X item;",
    "instantiate-in-header": "S<int> item;",
    "rename-namespace-alias": "namespace client=impl;",
    "change-namespace-import": "A::X item;",
    "change-qualified-namespace": "A::N::X item;",
    "public-header-name": '#include <climits>\nstatic_assert(CHAR_BIT>=8,"bits");',
    "preprocessor-control-line": '#ifdef API\nstatic_assert(API==1,"value");\n#endif',
    "remove-header-guard": "S item;",
}


def audit(root, standard, cc, clang, writer):
    extractor = ClangSourceExtractor(clang_bin=clang, compiler_binary=clang)
    for r in parameter_campaign(root, cc, standard, "castxml"):
        writer.writerow(
            (
                standard,
                "parameter",
                r["name"],
                r["grammar"],
                r["old_typed_client_compiles"],
                r["frozen_object_links"],
                r["attributed_break"],
                r["checker"]["verdict"],
                "",
                "",
                "",
                "",
            )
        )
    year = STANDARD_BY_NAME[standard].year
    for edit in HEADERS:
        if not applies_in(edit, year):
            continue
        (row,) = header_campaign(root, cc, standard, "castxml", edits=(edit,))
        surfaces = []
        sibling = ""
        for side, header in (("old", edit.before), ("new", edit.after)):
            path = root / f"source-{edit.name}-{side}"
            surface, diagnostic, missing = observe(
                path, edit, header, clang, extractor, standard
            )
            if missing:
                raise RuntimeError((edit.name, side, missing))
            expected = side == "old" or row["old_client_compiles"]
            if (not diagnostic) != expected:
                raise ValueError(
                    (standard, edit.name, side, "GCC/Clang disagreement", diagnostic)
                )
            surfaces.append(surface)
            if edit.name in SIBLINGS:
                sibling_error = compile_client(
                    path,
                    SIBLINGS[edit.name],
                    clang,
                    [f"-std={standard}", "-I", str(path)],
                )
                if sibling_error:
                    raise ValueError((standard, edit.name, side, sibling_error))
                sibling = "both compile"
        findings = sorted({c.kind.value for c in diff_source_abi(*surfaces)})
        writer.writerow(
            (
                standard,
                "header",
                edit.name,
                edit.grammar,
                row["old_client_compiles"],
                "",
                "",
                row["checker"]["verdict"],
                not diagnostic,
                diagnostic,
                sibling,
                " ".join(findings),
            )
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--std", choices=(*DRAFT, "all"), default="c++11")
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--clang", default="clang++")
    args = parser.parse_args()
    clang = shutil.which(args.clang)
    if not clang:
        parser.error(f"missing Clang driver {args.clang}")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        (
            "standard",
            "family",
            "edit",
            "production",
            "gcc_replacement_compiles",
            "frozen_object_links",
            "attributed_break",
            "l2_verdict",
            "clang_replacement_compiles",
            "clang_first_error",
            "sibling_control",
            "l4_findings",
        )
    )
    standards = tuple(DRAFT) if args.std == "all" else (args.std,)
    for standard in standards:
        with TemporaryDirectory() as d:
            audit(Path(d), standard, args.cc, clang, writer)


if __name__ == "__main__":
    main()
