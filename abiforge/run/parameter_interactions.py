"""Replay the bounded C++ parameter combinations against ELF and public headers."""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import defaultdict
from pathlib import Path

from abiforge.checkers.abicheck import judged
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.parameter_interactions import (
    PREAMBLE,
    ParameterCase,
    parameter_cases,
)
from abiforge.run.single_factors import DRAFT, inspect, run
from abiforge.run.toolchains import std_flag_for_driver

_TYPE_CHANGES = {
    "data-member",
    "data-member-reference",
    "array-member",
    "method-member",
    "method-member-pointer",
    "member-owner",
    "member-element-cv",
    "member-array-extent",
    "method-owner",
    "method-cv",
    "method-variadic",
    "inner-extent",
    "array-reference-extent",
    "callback-noexcept",
    "callback-variadic",
    "callback-ellipsis-only",
}
_CLANG_BOUNDARIES = {"method-noexcept", "method-ref"}
_PARAMETER_FINDINGS = {
    "FUNC_PARAMS_CHANGED",
    "PARAM_POINTER_LEVEL_CHANGED",
    "FUNC_VARIADIC_ADDED",
    "FUNC_VARIADIC_REMOVED",
    "PARAM_POINTEE_QUALIFIER_ADDED",
    "PARAM_POINTEE_QUALIFIER_CHANGED",
}


def _names(case: ParameterCase) -> tuple[str, str]:
    suffix = case.name.replace("-", "_")
    return f"c_{suffix}", f"cpp_{suffix}"


def _compile_release(work, cc, flags, cases, *, old):
    work.mkdir()
    header = work / "api.hpp"
    library = work / "libparameters.so"
    source = ['#include "api.hpp"']
    declarations = [PREAMBLE]
    for case in cases:
        c_name, cpp_name = _names(case)
        spelling = case.old if old else case.new
        for linkage, name in (('extern "C" ', c_name), ("", cpp_name)):
            signature = f"{linkage}int {name}({spelling})"
            declarations.append(signature + ";")
            source.append(signature + " { return 0; }")
        cpp_type = f"decltype({cpp_name})"
        canonical = case.old if old else case.canonical
        same_type = "==" if old or case.same_type else "!="
        source.extend(
            [
                f'static_assert(__is_same({cpp_type}, int({canonical})), "canonical {cpp_name}");',
                f'static_assert(__is_same({cpp_type}, int({case.old})) {same_type} true, "old {cpp_name}");',
            ]
        )
    header.write_text("\n".join(declarations) + "\n")
    run(
        [
            cc,
            *flags,
            "-pedantic-errors",
            "-shared",
            "-fPIC",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        work,
        "\n".join(source),
    )
    return library, header


def _exports_by_name(library):
    output = run(
        ["nm", "-D", "--defined-only", "--format=posix", library], library.parent
    )
    exports = {line.split()[0] for line in output.stdout.splitlines()}
    by_name = {s: s for s in exports if s.startswith("c_")}
    for symbol in exports:
        if symbol.startswith("_Z"):
            name = symbol[2:].lstrip("0123456789")
            if name.startswith("cpp_"):
                # These generated names have no namespaces, so Itanium's
                # source-name starts with the decimal length.
                length = int(symbol[2 : len(symbol) - len(name)])
                function = name[:length]
                if function in by_name:
                    raise ValueError(f"Unexpected overload of {function}")
                by_name[function] = symbol
    return by_name


def replay(work: Path, cc: str, std: str, backend: str, *, reference: bool) -> dict:
    return replay_cases(
        work,
        cc,
        std,
        backend,
        parameter_cases(STANDARD_BY_NAME[std].year),
        reference=reference,
    )


def replay_cases(
    work: Path,
    cc: str,
    std: str,
    backend: str,
    domain: tuple[ParameterCase, ...],
    *,
    reference: bool,
) -> dict:
    cases = tuple(case for case in domain if reference or case.selected)
    language_flag = std_flag_for_driver(cc, STANDARD_BY_NAME[std])
    if language_flag is None:
        raise ValueError(f"{cc} cannot select {std}")
    flags = [f"-std={language_flag}"]
    old_lib, old_hdr = _compile_release(work / "old", cc, flags, cases, old=True)
    new_lib, new_hdr = _compile_release(work / "new", cc, flags, cases, old=False)
    old_exports, new_exports = map(_exports_by_name, (old_lib, new_lib))

    old = inspect(old_lib, old_hdr, backend, flags)
    new = inspect(new_lib, new_hdr, backend, flags)
    verdict, _, _, findings = judged(old, new)
    notes = defaultdict(set)
    broken_imports = set()
    for finding in findings:
        notes[finding.symbol].add(finding.kind)
        if finding.impact == "BREAKING" and finding.kind in {
            "FUNC_REMOVED",
            "FUNC_PARAMS_CHANGED",
        }:
            broken_imports.add(finding.symbol)
    rows = []
    for case in cases:
        c_name, cpp_name = _names(case)
        old_symbol, new_symbol = old_exports[cpp_name], new_exports[cpp_name]
        if (old_symbol == new_symbol) != case.same_type or any(
            exports.get(c_name) != c_name for exports in (old_exports, new_exports)
        ):
            raise ValueError(f"Unexpected linkage in {case.name}")
        c_findings = notes[c_name]
        parameter_findings = _PARAMETER_FINDINGS.intersection(c_findings)
        if verdict == "REFUSED" or not old.from_headers or not new.from_headers:
            static = "unavailable"
        elif case.same_type:
            static = "matched" if not parameter_findings else "mismatch"
        elif case.family in ("member-element-cv", "pointee-cv"):
            expected = (
                "PARAM_POINTEE_QUALIFIER_ADDED"
                if case.name.endswith("-0")
                else "PARAM_POINTEE_QUALIFIER_CHANGED"
            )
            static = "matched" if parameter_findings == {expected} else "mismatch"
        elif case.family in {
            "intermediate-cv",
            "reference-to-const-pointer",
            "reference-to-const-member-pointer",
        }:
            static = (
                "matched"
                if parameter_findings == {"PARAM_POINTEE_QUALIFIER_CHANGED"}
                else "mismatch"
            )
        elif case.family in _TYPE_CHANGES or (
            backend == "clang" and case.family in _CLANG_BOUNDARIES
        ):
            static = (
                "matched"
                if parameter_findings == {"FUNC_PARAMS_CHANGED"}
                else "mismatch"
            )
        elif case.family in _CLANG_BOUNDARIES:
            static = "unsupported"
        else:
            static = (
                "matched"
                if parameter_findings == {"FUNC_PARAMS_CHANGED"}
                or (
                    case.family == "value"
                    and case.canonical == "Scoped"
                    and "ABI_EQUIVALENT_TYPE_CHANGED" in c_findings
                )
                else "mismatch"
            )
        rows.append(
            dict(
                case=case.name,
                family=case.family,
                representative=case.representative,
                canonical=case.canonical,
                exact_old_type=case.same_type,
                old_cpp_symbol=old_symbol,
                new_cpp_symbol=new_symbol,
                stable_c_symbol=c_name,
                c_findings=sorted(c_findings),
                old_cpp_findings=sorted(notes[old_symbol]),
                import_attribution=(old_symbol in broken_imports) != case.same_type,
                static=static,
            )
        )
    return dict(
        standard=std,
        compiler=run([cc, "--version"], work).stdout.splitlines()[0],
        backend=backend,
        reference=reference,
        full_cells=len(domain),
        type_classes=sum(c.name == c.representative for c in domain),
        scheduled_cells=len(cases),
        rows=rows,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--std", choices=DRAFT, default="c++23")
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--reference", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp), args.cc, args.std, args.backend, reference=args.reference
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    if any(
        row["static"] in ("mismatch", "unavailable") or not row["import_attribution"]
        for row in report["rows"]
    ):
        raise SystemExit("Parameter comparison mismatch or missing header evidence")


if __name__ == "__main__":
    main()
