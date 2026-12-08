"""SYCL edits built by AdaptiveCpp (``acpp --acpp-targets=generic``), judged.

``python -m abiforge.run.sycl_acpp OUT [--select NAME,...]``

AdaptiveCpp's single-pass compiler stores device code in its HCF container,
not in an LLVM offload image, and names a kernel after its lambda, so a
consumer can never launch it. The edits here are the ones that container
makes observable: a ``SYCL_EXTERNAL`` export the library stops providing (a
device image that imports it no longer links), and changes no consumer can
see. Ground truth comes from those runtime rules, never from the checker.
Each judged edit is a ``sycl``-tier coverage cell (``run/sycl_toolchains.py``).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from abiforge.run.sycl_toolchains import ACPP, SyclToolchain, record, selected

_LIB = """#include <sycl/sycl.hpp>
{extra}
void f(sycl::queue &q, float *p) {{ q.single_task([=]{{ p[0] = 1; }}).wait(); }}
{more}
"""
_EXPORT = "SYCL_EXTERNAL float sy_help(float x) { return x * 2; }"
_LAMBDA = "void g(sycl::queue &q, float *p) { q.single_task([=]{ p[1] = 2; }).wait(); }"


@dataclass(frozen=True)
class AcppEdit:
    name: str
    old: dict[str, str]
    new: dict[str, str]
    why: str
    #: The SYCL kinds the checker must report, and nothing else from ``sycl_``.
    expected: frozenset[str]
    #: The verdicts the checker may give (a lost export breaks consumers).
    verdicts: frozenset[str] = frozenset({"COMPATIBLE", "COMPATIBLE_WITH_RISK"})


EDITS: tuple[AcppEdit, ...] = (
    AcppEdit(
        "device_export_removed",
        {"extra": _EXPORT},
        {"extra": ""},
        "an image importing sy_help no longer links",
        frozenset({"sycl_device_export_removed"}),
        frozenset({"BREAKING"}),
    ),
    AcppEdit(
        "unchanged_rebuild",
        {"extra": _EXPORT},
        {"extra": _EXPORT},
        "the same source rebuilt is no finding",
        frozenset(),
    ),
    AcppEdit(
        "lambda_kernel_removed",
        {"more": _LAMBDA},
        {},
        "a kernel named after its lambda is never consumer-visible; the host "
        "function g that launched it is an exported symbol, so its removal breaks",
        frozenset(),
        frozenset({"BREAKING"}),
    ),
)
EDIT_BY_NAME = {e.name: e for e in EDITS}


def build(
    directory: Path, fields: dict[str, str], toolchain: SyclToolchain = ACPP
) -> Path:
    directory.mkdir(parents=True)
    (directory / "lib.cpp").write_text(
        _LIB.format(**{"extra": "", "more": "", **fields})
    )
    cmd = toolchain.command("-fPIC", "-shared", "lib.cpp", "-o", "liba.so")
    done = subprocess.run(
        cmd, cwd=directory, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{done.stderr[-3000:]}")
    return directory / "liba.so"


def judge(edit: AcppEdit, root: Path, toolchain: SyclToolchain = ACPP) -> list[str]:
    """Build *edit*, ask the checker, record the cell; the problems found."""
    root = root.resolve()
    from abiforge.checkers.abicheck import CHECKER, snapshot

    sides = [
        snapshot(
            build(root / side, fields, toolchain),
            [],
            version=side,
            is_cxx=True,
            backend="castxml",
            gcc_options=None,
        )
        for side, fields in (("old", edit.old), ("new", edit.new))
    ]
    result = CHECKER.judge(*sides)
    kinds = sorted(k.lower() for k in result.kinds)
    sycl = {k for k in kinds if k.startswith("sycl_")}
    problems = []
    if sycl != edit.expected:
        problems.append(f"SYCL kinds {sorted(sycl)} != {sorted(edit.expected)}")
    if result.verdict not in edit.verdicts:
        problems.append(f"verdict {result.verdict} not in {sorted(edit.verdicts)}")
    record(
        toolchain,
        edit.name,
        expected=edit.expected,
        kinds=kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return problems


_SSCP_TARGET_MACRO = "__ACPP_ENABLE_LLVM_SSCP_TARGET__"
_OMP_TARGET_MACRO = "__ACPP_ENABLE_OMPHOST_TARGET__"
SOURCE_REPLAY_TARGET_MACROS = {
    "generic": (_SSCP_TARGET_MACRO,),
    "omp": (_OMP_TARGET_MACRO,),
    "omp.accelerated": (_OMP_TARGET_MACRO,),
    "omp.library-only": (_OMP_TARGET_MACRO,),
    "generic;omp": (_SSCP_TARGET_MACRO, _OMP_TARGET_MACRO),
    "omp;generic": (_SSCP_TARGET_MACRO, _OMP_TARGET_MACRO),
    "generic;omp.accelerated": (_SSCP_TARGET_MACRO, _OMP_TARGET_MACRO),
    "generic;omp.library-only": (_SSCP_TARGET_MACRO, _OMP_TARGET_MACRO),
    "'GENERIC; OMP'": (_SSCP_TARGET_MACRO, _OMP_TARGET_MACRO),
}
_SOURCE_SYMBOLS = {
    "inline_body_changed": "default_width",
    "public_macro_value_changed": "ACPP_PUBLIC_WIDTH",
}
SOURCE_FINDINGS = frozenset(_SOURCE_SYMBOLS)


def judge_source_replay(
    root: Path, toolchain: SyclToolchain, *, target: str = "generic"
) -> list[str]:
    """Check a macro and inline body under the compile database's target."""
    from abiforge.checkers.abicheck import CHECKER, round_trip_snapshot, snapshot

    target_flag = f"--acpp-targets={target}"
    missing_macros = " || ".join(
        f"!defined({macro})" for macro in SOURCE_REPLAY_TARGET_MACROS[target]
    )
    toolchain = replace(
        toolchain,
        flags=(
            target_flag,
            *(
                flag
                for flag in toolchain.flags
                if not flag.startswith("--acpp-targets=")
            ),
        ),
    )
    live_sides = []
    saved_sides = []
    problems = []
    for side, value in (("old", 3), ("new", 7)):
        directory = root.resolve() / side
        directory.mkdir()
        header = directory / "api.hpp"
        header.write_text(
            f"#if {missing_macros}\n"
            f"#error AdaptiveCpp {target} frontend context is required\n"
            "#endif\n"
            f"#define ACPP_PUBLIC_WIDTH {value}\n"
            f"inline int default_width() {{ return {value}; }}\n"
            'extern "C" int anchor();\n'
        )
        source = directory / "provider.cpp"
        source.write_text('#include "api.hpp"\nextern "C" int anchor() { return 1; }\n')
        library = directory / "libsy.so"
        built = subprocess.run(
            toolchain.command(
                "-std=c++17", "-fPIC", "-shared", str(source), "-o", str(library)
            ),
            cwd=directory,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        if built.returncode:
            return [f"{side} provider failed to build: {built.stderr[-2000:]}"]
        database = directory / "compile_commands.json"
        database.write_text(
            json.dumps(
                [
                    {
                        "directory": str(directory),
                        "file": str(source),
                        "arguments": toolchain.command(
                            "-std=c++17",
                            "-c",
                            str(source),
                            "-o",
                            str(directory / "provider.o"),
                        ),
                    }
                ]
            )
        )
        live = snapshot(
            library,
            [header],
            version=side,
            is_cxx=True,
            backend="clang",
            gcc_options=None,
            build_info=database,
            sources=directory,
        )
        saved = round_trip_snapshot(live, directory / "snapshot.json")
        live_sides.append(live)
        saved_sides.append(saved)
        context = saved.build_source
        build = context.build_evidence if context else None
        source_abi = context.source_abi if context else None
        if build is None or not any(
            target_flag in unit.abi_relevant_flags for unit in build.compile_units
        ):
            problems.append(f"{side} snapshot omitted the AdaptiveCpp target")
        if source_abi is None or source_abi.coverage.get("compile_units_parsed") != 1:
            problems.append(f"{side} snapshot did not replay the provider source")

    live_result = CHECKER.judge(*live_sides)
    saved_result = CHECKER.judge(*saved_sides)
    expected = set(_SOURCE_SYMBOLS.items())
    for comparison, result in (("live", live_result), ("stored", saved_result)):
        observed = {
            (finding.kind.lower(), finding.symbol) for finding in result.findings
        }
        if result.verdict != "API_BREAK" or observed != expected:
            problems.append(
                f"{comparison} comparison: {result.verdict} {observed} != API_BREAK {expected}"
            )
    record(
        toolchain,
        f"{target}_source_replay",
        expected=SOURCE_FINDINGS,
        kinds=saved_result.kinds,
        verdict=saved_result.verdict,
        passed=not problems,
    )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--select", default="", help="comma-separated edit names")
    args = parser.parse_args(argv)
    toolchains = selected("acpp")
    if not toolchains:
        print("no AdaptiveCpp toolchain is selected", file=sys.stderr)
        return 64
    failed = 0
    for toolchain in toolchains:
        if reason := toolchain.available():
            print(reason, file=sys.stderr)
            return 2
        names = [n for n in args.select.split(",") if n] or [e.name for e in EDITS]
        for n in names:
            problems = judge(EDIT_BY_NAME[n], args.out / toolchain.name / n, toolchain)
            failed += bool(problems)
            print(
                f"{'FAIL' if problems else 'PASS'} {toolchain.name}/{n} {'; '.join(problems)}"
            )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
