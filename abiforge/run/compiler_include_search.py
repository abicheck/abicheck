"""Observe GCC header search, dependency classification and linked ABI."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_include_search import (
    AFTER,
    CONTEXTS,
    QUOTE,
    SYSTEM,
    Context,
    Profile,
    Selection,
    minimum_cover,
    name,
    select,
)
from abiforge.run.compiler_dependency_options import (
    LINK_FLAGS,
    PRIMARY,
    client_result,
    freeze_client,
    read_dependency_rule,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_HEADER = "abiforge_include_probe.hpp"
_SOURCE = "src/provider.cpp"
_DEPFILE = "provider.d"
_VALUES = {"src": 31, "quote": 32, "normal": 33, "system": 34, "after": 35}
_OPERANDS = {QUOTE: "quote", SYSTEM: "system", AFTER: "after"}


def _argv(profile: Profile) -> tuple[str, ...]:
    return tuple(
        arg
        for flag in profile
        for arg in ((flag, _OPERANDS[flag]) if flag in _OPERANDS else (flag,))
    )


def _fixture(directory: Path, context: Context) -> None:
    (directory / "src").mkdir(parents=True)
    token = f'"{_HEADER}"' if context.quoted else f"<{_HEADER}>"
    (directory / _SOURCE).write_text(
        f'#include {token}\nextern "C" int dep_probe() {{ return HEADER_VALUE; }}\n'
    )
    for origin, value in _VALUES.items():
        if origin == "src" and not context.local:
            continue
        header = directory / origin / _HEADER
        header.parent.mkdir(exist_ok=True)
        header.write_text(
            f"#pragma once\n#define HEADER_VALUE {value}\n"
            f'extern "C" int header_{origin}() {{ return HEADER_VALUE; }}\n'
        )


def _build(
    directory: Path, cc: str, profile: Profile, mode: str, selection: Selection | None
) -> dict[str, Any]:
    library, depfile = directory / PRIMARY, directory / _DEPFILE
    proc = run(
        [
            cc,
            *LINK_FLAGS,
            "-s",
            "-H",
            *_argv(profile),
            mode,
            "-MF",
            _DEPFILE,
            _SOURCE,
            "-o",
            PRIMARY,
        ],
        directory,
        check=False,
    )
    if proc.stdout or proc.returncode != int(selection is None):
        raise ValueError(
            f"{directory} {mode}: unexpected compiler outcome {proc.returncode}: {proc.stderr}"
        )
    if selection is None:
        if (
            f"fatal error: {_HEADER}: No such file or directory" not in proc.stderr
            or library.exists()
            or depfile.exists()
        ):
            raise ValueError(
                f"{directory} {mode}: expected only a missing header: {proc.stderr}"
            )
        return {"exit": proc.returncode, "missing": _HEADER}

    expected_header = f"{selection.directory}/{_HEADER}"
    trace = proc.stderr.splitlines()
    if trace != [f". {expected_header}"]:
        raise ValueError(
            f"{directory} {mode}: expected trace for {expected_header}, got {trace}"
        )
    target, *prerequisites = read_dependency_rule(depfile)
    fixture_paths = [
        item for item in prerequisites if Path(item).name != "stdc-predef.h"
    ]
    expected_paths = (
        [_SOURCE] if selection.system and mode == "-MMD" else [_SOURCE, expected_header]
    )
    if target != PRIMARY or fixture_paths != expected_paths:
        raise ValueError(
            f"{directory} {mode}: expected {PRIMARY} dependencies {expected_paths}, "
            f"got {target} dependencies {prerequisites}"
        )
    return {
        "exit": proc.returncode,
        "header_trace": trace[0].removeprefix(". "),
        "dep_target": target,
        "prerequisites": prerequisites,
        "provider_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
    }


def _observe(
    directory: Path,
    cc: str,
    profile: Profile,
    context: Context,
    client: Path,
    previous: AbiSnapshot,
) -> dict[str, Any]:
    # Distinct working directories prevent stale outputs or dependency rules
    # from being mistaken for successful artifacts.
    selection = select(profile, context)
    all_headers, user_headers = directory / "all", directory / "user"
    _fixture(all_headers, context)
    _fixture(user_headers, context)
    full = _build(all_headers, cc, profile, "-MD", selection)
    user = _build(user_headers, cc, profile, "-MMD", selection)
    observation = {"all_dependencies": full, "user_dependencies": user}
    if selection is None:
        return observation

    library = user_headers / PRIMARY
    if (all_headers / PRIMARY).read_bytes() != library.read_bytes():
        raise ValueError(f"{directory}: dependency filtering changed the provider")
    export = f"header_{selection.directory}"
    exports = dynamic_symbols(library, "--defined-only")
    if exports.keys() != {"dep_probe", export} or any(
        fields[0] != "T" for fields in exports.values()
    ):
        raise ValueError(f"{directory}: unexpected ELF exports: {exports}")
    value = client_result(client, user_headers)
    result = CHECKER.judge(previous, binary_snapshot(library, "new"))
    findings = [(f.kind, f.symbol, f.impact) for f in result.findings]
    if (
        value != _VALUES[selection.directory]
        or result.verdict != "COMPATIBLE"
        or findings != [("FUNC_ADDED", export, "COMPATIBLE")]
    ):
        raise ValueError(
            f"{directory}: unexpected client or checker result: {value}, {result}"
        )
    observation["abi"] = {
        "exports": sorted(exports),
        "client_value": value,
        "checker_verdict": result.verdict,
        "checker_findings": findings,
    }
    return observation


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, previous, control = freeze_client(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows = {}
    for profile in selected if compact else cover:
        label = name(profile)
        rows[label] = {
            "flags": profile,
            "argv": _argv(profile),
            "observation": {
                context.name: _observe(
                    work / label / context.name, cc, profile, context, client, previous
                )
                for context in CONTEXTS
            },
        }

    for profile in selected if compact else cover:
        label, representative = name(profile), name(cover[profile])
        if rows[label]["observation"] != rows[representative]["observation"]:
            raise ValueError(
                f"{label}: observed include search differs from {representative}"
            )
    if len(
        {json.dumps(rows[name(p)]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError(
            "two selected include-search profiles produce identical observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control_client_value": control,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                name(p): name(rep) for p, rep in cover.items()
            },
            "minimum_replacements": len(selected),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
