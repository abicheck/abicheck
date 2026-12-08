"""Prove GCC sysroot precedence from header traces and linked archives."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_sysroot_options import (
    DRIVER_ROOT,
    EXPLICIT_DIR,
    HEADER_FLAG,
    HEADER_ROOT,
    HOST_ROOT,
    Profile,
    header_search,
    linker_root,
    minimum_cover,
    profile_name,
)
from abiforge.run.compiler_dependency_options import (
    LINK_FLAGS,
    PRIMARY,
    client_result,
    freeze_client,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_HEADER = "abiforge_root_probe.hpp"
_SOURCE = '#include <abiforge_root_probe.hpp>\nextern "C" int dep_probe() { return HEADER_VALUE; }\n'
_HEADER_VALUES = {
    f"{DRIVER_ROOT}/usr/include": 41,
    f"{DRIVER_ROOT}/{EXPLICIT_DIR}": 42,
    f"{HEADER_ROOT}/usr/include": 43,
    f"{HEADER_ROOT}/{EXPLICIT_DIR}": 44,
}
_ARCHIVE_DIRECTORY = "abiforge-sysroot-fixture-lib"
_ARCHIVE = "libabiforge_sysroot_probe.a"
_LINK_VALUES = {DRIVER_ROOT: 51, HEADER_ROOT: 52, HOST_ROOT: 53}
_PREPROCESS_ERRORS = {
    "missing-header": f"fatal error: {_HEADER}: No such file or directory",
    "no-search-path": f"error: no include path in which to search for {_HEADER}",
}


def _argv(profile: Profile) -> tuple[str, ...]:
    return tuple(
        arg
        for flag in profile
        for arg in ((flag, HEADER_ROOT) if flag == HEADER_FLAG else (flag,))
    )


def _fixture(directory: Path, cc: str, *, explicit_present: bool) -> None:
    directory.mkdir()
    (directory / "provider.cpp").write_text(_SOURCE)
    for location, value in _HEADER_VALUES.items():
        path = directory / location / _HEADER
        path.parent.mkdir(parents=True)
        if explicit_present or not location.endswith(EXPLICIT_DIR):
            path.write_text(
                f"#pragma once\n#define HEADER_VALUE {value}\n"
                f'extern "C" int root_header_tag() {{ return HEADER_VALUE; }}\n'
            )
    if explicit_present:
        # Supply distinct archives under both roots and a native fallback.
        for root, value in _LINK_VALUES.items():
            base = directory / root
            (base / _ARCHIVE_DIRECTORY).mkdir(parents=True)
            run(
                [cc, "-x", "c++", "-fPIC", "-c", "-", "-o", "archive.o"],
                base,
                f'extern "C" int root_link_tag() {{ return {value}; }}\n',
            )
            run(["ar", "rcs", f"{_ARCHIVE_DIRECTORY}/{_ARCHIVE}", "archive.o"], base)
        run(
            [cc, "-x", "c++", "-fPIC", "-c", "-", "-o", "link_probe.o"],
            directory,
            'extern "C" int root_link_tag();\nextern "C" int dep_probe() { return root_link_tag(); }\n',
        )


def _observe_provider(
    library: Path, client: Path, previous: AbiSnapshot, *, export: str, value: int
) -> dict[str, Any]:
    symbols = dynamic_symbols(library, "--defined-only")
    execution = client_result(client, library.parent)
    result = CHECKER.judge(previous, binary_snapshot(library, "new"))
    findings = [(f.kind, f.symbol, f.impact) for f in result.findings]
    if (
        symbols.keys() != {"dep_probe", export}
        or any(fields[0] != "T" for fields in symbols.values())
        or execution != value
        or result.verdict != "COMPATIBLE"
        or findings != [("FUNC_ADDED", export, "COMPATIBLE")]
    ):
        raise ValueError(
            f"{library}: unexpected exports, client or ABI result: {symbols}, {execution}, {result}"
        )
    return {
        "exports": sorted(symbols),
        "provider_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
        "client_value": execution,
        "checker_verdict": result.verdict,
        "checker_findings": findings,
    }


def _preprocess(
    work: Path,
    fixture: Path,
    cc: str,
    profile: Profile,
    client: Path,
    previous: AbiSnapshot,
    *,
    explicit_present: bool,
) -> dict[str, Any]:
    proc = run(
        [cc, "-std=c++17", *_argv(profile), "-E", "-P", "-H", "provider.cpp"],
        fixture,
        check=False,
    )
    outcome = header_search(profile, explicit_present=explicit_present)
    tokens = proc.stdout.split()
    if outcome.directory is None:
        expected_tokens = (
            _SOURCE.split("\n", maxsplit=1)[1].split()
            if outcome.diagnostic == "no-search-path"
            else []
        )
        diagnostic = next(
            (
                kind
                for kind, message in _PREPROCESS_ERRORS.items()
                if message in proc.stderr
            ),
            None,
        )
        if (
            proc.returncode != 1
            or diagnostic != outcome.diagnostic
            or tokens != expected_tokens
        ):
            raise ValueError(
                f"{profile_name(profile)}: unexpected failed preprocessing for {fixture}: {proc}"
            )
        return {"exit": proc.returncode, "diagnostic": diagnostic, "tokens": tokens}

    expected_header = f"{outcome.directory}/{_HEADER}"
    trace = proc.stderr.replace(f"{fixture}/", "").splitlines()
    value = _HEADER_VALUES[outcome.directory]
    expected = (
        f'extern "C" int root_header_tag() {{ return {value}; }}\n'
        f'extern "C" int dep_probe() {{ return {value}; }}'
    )
    if (
        proc.returncode
        or trace != [f". {expected_header}"]
        or tokens != expected.split()
    ):
        raise ValueError(
            f"{profile_name(profile)}: unexpected preprocessor trace or tokens for {fixture}: {proc}"
        )
    work.mkdir(parents=True)
    (work / "provider.ii").write_text(proc.stdout)
    run([cc, *LINK_FLAGS, "-nostdlib", "-s", "provider.ii", "-o", PRIMARY], work)
    return {
        "exit": proc.returncode,
        "header": trace[0].removeprefix(". "),
        "tokens": tokens,
        "abi": _observe_provider(
            work / PRIMARY, client, previous, export="root_header_tag", value=value
        ),
    }


def _link(
    work: Path,
    fixture: Path,
    cc: str,
    profile: Profile,
    client: Path,
    previous: AbiSnapshot,
) -> dict[str, Any]:
    work.mkdir(parents=True)
    library = work / PRIMARY
    proc = run(
        [
            cc,
            *LINK_FLAGS,
            "-s",
            "-nostdlib",
            "-Wl,-z,defs",
            "-Wl,-t",
            *_argv(profile),
            f"-L=/{_ARCHIVE_DIRECTORY}",
            f"-L{HOST_ROOT}/{_ARCHIVE_DIRECTORY}",
            "link_probe.o",
            "-labiforge_sysroot_probe",
            "-o",
            library,
        ],
        fixture,
    )
    root = linker_root(profile)
    expected = f"{root}/{_ARCHIVE_DIRECTORY}/{_ARCHIVE}"
    if proc.stderr or proc.stdout.splitlines() != ["link_probe.o", expected]:
        raise ValueError(
            f"{profile_name(profile)}: unexpected linker trace: {proc.stdout} {proc.stderr}"
        )
    return {
        "exit": proc.returncode,
        "archive": proc.stdout.splitlines()[1],
        "abi": _observe_provider(
            library, client, previous, export="root_link_tag", value=_LINK_VALUES[root]
        ),
    }


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, previous, control = freeze_client(
        work, cc, extra_provider_flags=("-nostdlib",)
    )
    fixtures = {
        "explicit-present": work / "present-inputs",
        "explicit-missing": work / "missing-inputs",
    }
    for context, fixture in fixtures.items():
        _fixture(fixture, cc, explicit_present=context == "explicit-present")

    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows = {}
    for profile in selected if compact else cover:
        name = profile_name(profile)
        directory = work / name
        rows[name] = {
            "flags": profile,
            "argv": _argv(profile),
            "observation": {
                "headers": {
                    context: _preprocess(
                        directory / context,
                        fixture,
                        cc,
                        profile,
                        client,
                        previous,
                        explicit_present=context == "explicit-present",
                    )
                    for context, fixture in fixtures.items()
                },
                "linker": _link(
                    directory / "link",
                    fixtures["explicit-present"],
                    cc,
                    profile,
                    client,
                    previous,
                ),
            },
        }
    for profile in selected if compact else cover:
        name, representative = profile_name(profile), profile_name(cover[profile])
        if rows[name]["observation"] != rows[representative]["observation"]:
            raise ValueError(
                f"{name}: observed sysroot results differ from {representative}"
            )
    if len(
        {
            json.dumps(rows[profile_name(p)]["observation"], sort_keys=True)
            for p in selected
        }
    ) != len(selected):
        raise ValueError("two selected sysroot profiles produce identical observations")
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control_client_value": control,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                profile_name(p): profile_name(rep) for p, rep in cover.items()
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
