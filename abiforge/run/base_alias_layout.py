"""Compare direct C++ base identities and virtuality through alias spellings."""

from __future__ import annotations

import argparse
import json
import tempfile
from enum import StrEnum
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abiforge.checkers.abicheck import CHECKER, REFUSED
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.member_pointer_base_adjustment import observe_client
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import resolve_driver, std_flag_for_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

BASE_FINDINGS = {"TYPE_BASE_CHANGED", "BASE_CLASS_VIRTUAL_CHANGED"}
STANDARDS = ("c++11", "c++14", "c++17", "c++20", "c++23", "c++26")


class Spelling(StrEnum):
    ALIAS = "alias"
    DIRECT = "direct"
    CV_ALIAS = "cv-alias"


class Release(NamedTuple):
    other: bool
    virtual: bool
    spelling: Spelling = Spelling.ALIAS


def build(
    root: Path, cc: str, standard: str, backend: str, release: Release
) -> AbiSnapshot:
    root.mkdir()
    scope = "right" if release.other else "left"
    target = f"{scope}::Base"
    cv = "const " if release.spelling == Spelling.CV_ALIAS else ""
    base = target if release.spelling == Spelling.DIRECT else "Selected"
    virtual = "virtual " if release.virtual else ""
    edition = std_flag_for_driver(cc, STANDARD_BY_NAME[standard])
    if edition is None:
        raise ValueError(f"{cc} cannot select {standard}")
    flag = f"-std={edition}"
    cxx = [cc, flag, "-pedantic-errors", "-x", "c++", "-"]
    header = root / "api.hpp"
    header.write_text(
        f"""#pragma once
namespace left {{ struct Base {{ int marker{{11}}; }}; }}
namespace right {{ struct Base {{ int marker{{23}}; }}; }}
namespace api {{
using Selected = {cv}{target};
struct Derived : {virtual}{base} {{ int own{{7}}; }};
}}
extern "C" int read_base(const api::Derived&);
""",
        encoding="utf-8",
    )
    library = root / "libprobe.so"
    run(
        [*cxx, "-shared", "-fPIC", "-s", "-o", library],
        root,
        '#include "api.hpp"\n'
        'extern "C" int read_base(const api::Derived& object) { '
        "return object.marker + object.own; }\n",
    )
    unselected = "left" if release.other else "right"
    run(
        [*cxx, "-L.", "-lprobe", "-o", "client"],
        root,
        f"""#include "api.hpp"
#include <cstdio>
static_assert(__is_base_of({target}, api::Derived), "selected direct base");
static_assert(!__is_base_of({unselected}::Base, api::Derived), "other record");
int main() {{ std::printf("%d\\n", read_base(api::Derived{{}})); }}
""",
    )
    downcast = run(
        [*cxx, "-fsyntax-only"],
        root,
        f'#include "api.hpp"\n'
        f"api::Derived* convert({target}* base) {{ return static_cast<api::Derived*>(base); }}",
        check=False,
    )
    if downcast.returncode != int(release.virtual):
        raise ValueError(
            f"{release}: unexpected static downcast result {downcast.stderr}"
        )
    if "read_base" not in {
        line.split()[-1]
        for line in run(["nm", "-u", "client"], root).stdout.splitlines()
    }:
        raise ValueError("the frozen client does not import read_base")
    return inspect(
        library, header, backend, [flag], castxml_compiler=cc, clang_compiler=cc
    )


def observe(old: Release, new: Release) -> tuple[list[str], tuple[int, ...]]:
    if old.other != new.other:
        return ["TYPE_BASE_CHANGED"], ()
    if old.virtual != new.virtual:
        return ["BASE_CLASS_VIRTUAL_CHANGED", "TYPE_BASE_CHANGED"], ()
    return [], (30 if old.other else 18,)


def judge_bases(old: AbiSnapshot, new: AbiSnapshot) -> list[str]:
    result = CHECKER.judge(old, new)
    if result.verdict == REFUSED:
        raise ValueError("checker refused the base alias comparison")
    return sorted(
        finding.kind
        for finding in result.findings
        if finding.symbol == "Derived" and finding.kind in BASE_FINDINGS
    )


def replay(
    root: Path, cc: str, standard: str, backend: str, *, reduced: bool = False
) -> dict:
    cc = resolve_driver(cc)
    representatives = tuple(Release(*bits) for bits in product((False, True), repeat=2))
    releases = (
        representatives
        if reduced
        else tuple(
            release._replace(spelling=spelling)
            for release, spelling in product(representatives, Spelling)
        )
    )
    paths = {release: root / f"release-{i}" for i, release in enumerate(releases)}
    snapshots = {
        release: build(path, cc, standard, backend, release)
        for release, path in paths.items()
    }
    rows = {}
    for old, new in product(releases, repeat=2):
        kinds, expected_client = observe(old, new)
        measured = (
            judge_bases(snapshots[old], snapshots[new]),
            observe_client(paths[old], paths[new]) if expected_client else (),
        )
        if measured != (kinds, expected_client):
            raise ValueError(
                f"{backend} {old} -> {new}: expected {(kinds, expected_client)}, found {measured}"
            )
        rows[old, new] = (old[:2], new[:2], *measured)
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "standard": standard,
        "backend": backend,
        "compiled_releases": len(releases),
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in product(representatives, repeat=2)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--std", choices=STANDARDS, default="c++20")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="abiforge-base-alias-") as root:
        receipt = replay(
            Path(root), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
