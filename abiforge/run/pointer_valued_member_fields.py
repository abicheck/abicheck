"""Replay pointer-valued data-member parameters through equivalent spellings."""

from __future__ import annotations

import argparse
import json
import tempfile
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abicheck.model import ParamKind
from abiforge.checkers.abicheck import CHECKER
from abiforge.run.member_pointer_base_adjustment import STANDARDS, observe_client
from abiforge.run.member_pointer_reference_aliases import Spelling
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import resolve_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

EXPORT = "read_slot"
HEADER = """#pragma once
namespace first { struct Item { int marker; }; }
namespace second { struct Item { int marker; }; }
namespace api { struct D { first::Item* left{}; second::Item* right{}; }; }
namespace peer { struct D { first::Item* left{}; second::Item* right{}; }; }
"""


class Release(NamedTuple):
    peer_owner: bool
    second_pointee: bool
    spelling: Spelling = Spelling.PARAMETER_ALIAS


def parameter_type(release: Release, indirection: str) -> str:
    namespace = "second" if release.second_pointee else "first"
    owner = "peer::D" if release.peer_owner else "api::D"
    return f"{namespace}::Item *{owner}::*{indirection}"


def build(
    root: Path, cc: str, standard: str, backend: str, release: Release, indirection: str
) -> AbiSnapshot:
    root.mkdir()
    cxx = [cc, f"-std={standard}", "-pedantic-errors", "-x", "c++", "-"]
    header = root / "api.hpp"
    aliases = []
    for state in (Release(*bits) for bits in product((False, True), repeat=2)):
        suffix = f"{int(state.peer_owner)}{int(state.second_pointee)}"
        aliases.append(f"using Field{suffix} = {parameter_type(state, '')};\n")
        aliases.append(f"using Slot{suffix} = Field{suffix}{indirection};\n")
    suffix = f"{int(release.peer_owner)}{int(release.second_pointee)}"
    canonical = parameter_type(release, indirection)
    value_cv = "" if indirection else " const"
    spelling = {
        Spelling.PARAMETER_ALIAS: f"Slot{suffix}",
        Spelling.MEMBER_POINTER_ALIAS: f"Field{suffix}{indirection or value_cv}",
        Spelling.DIRECT: canonical + value_cv,
    }[release.spelling]
    header.write_text(
        HEADER + "".join(aliases) + f'extern "C" int {EXPORT}({spelling});\n',
        encoding="utf-8",
    )
    namespace = "second" if release.second_pointee else "first"
    member = "right" if release.second_pointee else "left"
    owner = "peer::D" if release.peer_owner else "api::D"
    library = root / "libprobe.so"
    run(
        [*cxx, "-shared", "-fPIC", "-s", "-o", library],
        root,
        '#include "api.hpp"\n'
        + f'extern "C" int {EXPORT}(Slot{suffix} field) {{\n'
        + f"  {owner} object{{}};\n"
        + f"  {namespace}::Item item{{23}};\n"
        + "  object.*field = &item;\n  return (object.*field)->marker;\n}\n",
    )
    run(
        [*cxx, "-L.", "-lprobe", "-o", "client"],
        root,
        '#include "api.hpp"\n#include <cstdio>\n'
        + f"static_assert(__is_same(decltype(&{EXPORT}), int (*)({canonical})));\n"
        + f'int main() {{ auto field = &{owner}::{member}; std::printf("%d\\n", {EXPORT}(field)); }}',
    )
    if EXPORT not in {
        line.split()[-1]
        for line in run(["nm", "-u", "client"], root).stdout.splitlines()
    }:
        raise ValueError(f"{release}: the frozen client does not import {EXPORT}")
    snapshot = inspect(
        library,
        header,
        backend,
        [f"-std={standard}"],
        castxml_compiler=cc,
        clang_compiler=cc,
    )
    param = snapshot.function_map[EXPORT].params[0]
    exact = (
        param.resolved_member_pointer_reference or param.resolved_member_pointer_type
    )
    expected_kind = ParamKind.REFERENCE if indirection else ParamKind.POINTER
    if (exact, param.member_pointer_owner, param.kind, param.pointer_depth) != (
        canonical,
        owner,
        expected_kind,
        0,
    ):
        raise ValueError(f"{backend} {release}: expected {canonical}, captured {param}")
    return snapshot


def _source_accepts(
    root: Path, cc: str, standard: str, old: str, *, typed: bool
) -> bool:
    client = (
        f"int (*frozen)({old}) = &{EXPORT};"
        if typed
        else f"int call({old} field) {{ return {EXPORT}(field); }}"
    )
    result = run(
        [cc, f"-std={standard}", "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        root,
        '#include "api.hpp"\n' + client,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise ValueError(result.stderr)
    return result.returncode == 0


def replay(
    root: Path,
    cc: str,
    standard: str,
    backend: str,
    indirection: str,
    *,
    reduced: bool = False,
) -> dict:
    cc = resolve_driver(cc)
    canonical = tuple(Release(*bits) for bits in product((False, True), repeat=2))
    releases = (
        canonical
        if reduced
        else tuple(
            release._replace(spelling=spell)
            for release, spell in product(canonical, Spelling)
        )
    )
    paths = {release: root / f"release-{i}" for i, release in enumerate(releases)}
    snapshots = {
        release: build(path, cc, standard, backend, release, indirection)
        for release, path in paths.items()
    }
    source_clients = {
        (parameter_type(old, indirection), new, typed): _source_accepts(
            paths[new], cc, standard, parameter_type(old, indirection), typed=typed
        )
        for old, new, typed in product(canonical, releases, (True, False))
    }
    rows = {}
    for old, new in product(releases, repeat=2):
        before, after = (
            parameter_type(old, indirection),
            parameter_type(new, indirection),
        )
        same = before == after
        result = CHECKER.judge(snapshots[old], snapshots[new])
        findings = sorted(
            (finding.kind, finding.symbol, finding.old_value, finding.new_value)
            for finding in result.findings
        )
        typed = source_clients[before, new, True]
        direct = source_clients[before, new, False]
        frozen = observe_client(paths[old], paths[new]) if same else ()
        if (result.verdict, findings, typed, direct, frozen) != (
            "NO_CHANGE" if same else "BREAKING",
            [] if same else [("FUNC_PARAMS_CHANGED", EXPORT, before, after)],
            same,
            same,
            (23,) if same else (),
        ):
            raise ValueError(
                f"{backend} {old} -> {new}: {result.verdict}, {findings}, {typed=}, {direct=}, {frozen=}"
            )
        rows[old, new] = (
            before,
            after,
            result.verdict,
            findings,
            typed,
            direct,
            frozen,
        )
    for (old, new), observation in rows.items():
        representative = (
            old._replace(spelling=Spelling.PARAMETER_ALIAS),
            new._replace(spelling=Spelling.PARAMETER_ALIAS),
        )
        if observation != rows[representative]:
            raise ValueError(f"{old} -> {new}: spelling changed the observation")
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "standard": standard,
        "backend": backend,
        "indirection": indirection,
        "pointer_field": True,
        "compiled_releases": len(releases),
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in product(canonical, repeat=2)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--std", choices=STANDARDS, default="c++20")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--transport", choices=("value", "lvalue"), default="value")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pointer-valued-member-fields-") as temp:
        report = replay(
            Path(temp),
            args.cc,
            args.std,
            args.backend,
            "&" if args.transport == "lvalue" else "",
            reduced=args.reduced,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
