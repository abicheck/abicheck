"""Verify explicit C++ feature flags with parser, artifact and ABI evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_cxx_dialects import Profile, profile_name
from abiforge.model.compiler_cxx_features import (
    conversion,
    conversion_cover,
    grammar,
    grammar_cover,
)
from abiforge.run.compiler_cxx_dialects import (
    DIALECT_RELEASE_ID,
    GCC_VERSION,
    build_dialect_provider,
    dialect_macros,
    freeze_dialect_clients,
    observe_dialect_abi,
    typeof_exit,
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

_OPERATOR_SOURCE = "bool probe() { return true and true; }\n"
_CHAR8_SOURCE = "typedef char8_t T;\n"
_CONVERSION_SOURCE = """extern "C" int* conversion_probe() { return 1; }
extern "C" int dep_probe() { return 43; }
"""
_CONVERSION_DIAGNOSTIC = "invalid conversion from 'int' to 'int*'"


def _gcc(cc: str) -> tuple[str, str, str]:
    compiler = native_gcc(cc)
    if run([compiler[0], "-dumpfullversion"], None).stdout.strip() != GCC_VERSION:
        raise ValueError(
            f"the concrete feature override grids require GCC {GCC_VERSION}"
        )
    return compiler


def _syntax_exit(
    work: Path, cc: str, flags: Profile, source: str, *, enabled: bool, diagnostic: str
) -> int:
    proc = run(
        [cc, *flags, "-x", "c++", "-fsyntax-only", "-"], work, source, check=False
    )
    if (
        proc.returncode != int(not enabled)
        or proc.stdout
        or (bool(proc.stderr) if enabled else diagnostic not in proc.stderr)
    ):
        raise ValueError(f"{profile_name(flags)}: unexpected syntax result: {proc}")
    return proc.returncode


def _frontend(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    expected = grammar(profile)
    macros = dialect_macros(work, cc, profile)
    predicted = {"__cplusplus": f"{expected.dialect.cplusplus}L"}
    if expected.dialect.strict:
        predicted["__STRICT_ANSI__"] = "1"
    if expected.char8:
        predicted["__cpp_char8_t"] = "202207L"
    if macros != predicted:
        raise ValueError(
            f"{profile_name(profile)}: expected macros {predicted}, got {macros}"
        )
    return {
        "macros": macros,
        "gnu_typeof_exit": typeof_exit(
            work, cc, profile, enabled=expected.gnu_keywords
        ),
        "operator_and_exit": _syntax_exit(
            work,
            cc,
            profile,
            _OPERATOR_SOURCE,
            enabled=expected.operator_names,
            diagnostic="'and' was not declared",
        ),
        "char8_t_exit": _syntax_exit(
            work,
            cc,
            profile,
            _CHAR8_SOURCE,
            enabled=expected.char8,
            diagnostic="'char8_t' does not name a type",
        ),
    }


def _certificate(cover: dict[Profile, Profile], rows: dict[str, Any]) -> dict[str, Any]:
    selected = tuple(dict.fromkeys(cover.values()))
    for profile, rep in cover.items():
        name, representative = profile_name(profile), profile_name(rep)
        if (
            name in rows
            and rows[name]["observation"] != rows[representative]["observation"]
        ):
            raise ValueError(f"{name}: observation differs from {representative}")
    signatures = {
        json.dumps(rows[profile_name(p)]["observation"], sort_keys=True)
        for p in selected
    }
    if len(signatures) != len(selected):
        raise ValueError("two selected feature profiles produce identical observations")
    return {
        "profile_to_representative": {
            profile_name(p): profile_name(rep) for p, rep in cover.items()
        },
        "minimum_replacements": len(selected),
    }


def replay_grammar(
    work: Path, cc: str = "g++", *, compact: bool = False
) -> dict[str, Any]:
    cc, compiler, target = _gcc(cc)
    work = work.resolve()
    clients, controls = freeze_dialect_clients(work, cc)
    cover = grammar_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    images: dict[bool, bytes] = {}
    abi_observations: dict[bool, dict[str, Any]] = {}
    abi_representatives: dict[bool, str] = {}
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        name = profile_name(profile)
        char8 = grammar(profile).char8
        frontend = _frontend(work, cc, profile)
        library, exports = build_dialect_provider(
            work / name, cc, profile, DIALECT_RELEASE_ID, char8=char8
        )
        image = library.read_bytes()
        abi = observe_dialect_abi(library, exports, clients, name)
        if (
            images.setdefault(char8, image) != image
            or abi_observations.setdefault(char8, abi) != abi
        ):
            raise ValueError(
                f"{name}: provider or client observation differs within its ABI class"
            )
        abi_representatives.setdefault(char8, name)
        rows[name] = {"flags": profile, "observation": {**frontend, "abi": abi}}
    if len(set(images.values())) != len(abi_observations) or len(abi_observations) != 2:
        raise ValueError(
            "the char and char8_t providers must produce distinct ELF observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++",
        "mode": "compact" if compact else "reference",
        "controls": controls,
        "rows": rows,
        "certificate": {
            **_certificate(cover, rows),
            "minimum_abi_replacements": len(abi_observations),
            "abi_profile_to_representative": {
                profile_name(p): abi_representatives[grammar(p).char8] for p in cover
            },
        },
    }


def _conversion(
    directory: Path, cc: str, profile: Profile, client: Path, previous: AbiSnapshot
) -> dict[str, Any]:
    directory.mkdir(parents=True)
    proc = run(
        [
            cc,
            *LINK_FLAGS,
            *profile,
            "-fdiagnostics-format=json",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            PRIMARY,
        ],
        directory,
        _CONVERSION_SOURCE,
        check=False,
    )
    code, severity, option = conversion(profile)
    observed = [
        (row["kind"], row["message"], row.get("option"))
        for row in json.loads(proc.stderr)
    ]
    library = directory / PRIMARY
    if (
        proc.returncode != code
        or observed != [(severity, _CONVERSION_DIAGNOSTIC, option)]
        or (library.is_file() != (code == 0))
        or proc.stdout
    ):
        raise ValueError(
            f"{profile_name(profile)}: unexpected conversion outcome: {proc}"
        )
    observation: dict[str, Any] = {"exit": proc.returncode, "diagnostics": observed}
    if code == 0:
        exports = dynamic_symbols(library, "--defined-only")
        value = client_result(client, directory)
        verdict = CHECKER.judge(previous, binary_snapshot(library, "new"))
        findings = [(f.kind, f.symbol, f.impact) for f in verdict.findings]
        if (
            exports.keys() != {"conversion_probe", "dep_probe"}
            or any(fields[0] != "T" for fields in exports.values())
            or value != 43
            or verdict.verdict != "COMPATIBLE"
            or findings != [("FUNC_ADDED", "conversion_probe", "COMPATIBLE")]
        ):
            raise ValueError(
                f"{profile_name(profile)}: unexpected linked conversion result: {exports}, {value}, {verdict}"
            )
        observation["abi"] = {
            "exports": sorted(exports),
            "provider_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
            "client_value": value,
            "checker_verdict": verdict.verdict,
            "checker_findings": findings,
        }
    return observation


def replay_permissive(
    work: Path, cc: str = "g++", *, compact: bool = False
) -> dict[str, Any]:
    cc, compiler, target = _gcc(cc)
    work = work.resolve()
    client, previous, control = freeze_client(work, cc)
    cover = conversion_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows = {
        profile_name(profile): {
            "flags": profile,
            "observation": _conversion(
                work / profile_name(profile), cc, profile, client, previous
            ),
        }
        for profile in (selected if compact else cover)
    }
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++",
        "mode": "compact" if compact else "reference",
        "control_client_value": control,
        "rows": rows,
        "certificate": _certificate(cover, rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument(
        "--permissive", action="store_true", help="run the conversion diagnostic grid"
    )
    args = parser.parse_args()
    replay = replay_permissive if args.permissive else replay_grammar
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
