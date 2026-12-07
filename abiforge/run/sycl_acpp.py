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
import subprocess
import sys
from dataclasses import dataclass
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
