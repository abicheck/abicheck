"""Prove GCC macro order with preprocessed tokens, stripped ELF and a frozen client."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_macro_options import (
    DEFINE_ONE,
    FORCE_INCLUDE,
    MACRO_FILE,
    Outcome,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_DEFAULT = "#ifndef ABI_LEVEL\n#define ABI_LEVEL 0\n#endif\n"
_SOURCE = (
    _DEFAULT
    + """#define JOIN_RAW(a, b) a ## b
#define JOIN(a, b) JOIN_RAW(a, b)
extern "C" int JOIN(abi_variant_, ABI_LEVEL)() { return ABI_LEVEL; }
extern "C" int release_id() { return RELEASE_ID; }
"""
)
_MACROS = """#undef ABI_LEVEL
#define ABI_LEVEL 3
extern "C" int discarded_macro_file() { return 99; }
"""
_INCLUDE = (
    _DEFAULT
    + """extern "C" int abi_included() { return ABI_LEVEL; }
#undef ABI_LEVEL
#define ABI_LEVEL 4
"""
)
_CLIENT = """#include <cstdio>
#include <dlfcn.h>
extern "C" int release_id();
extern "C" int abi_variant_1();
int main() {
    std::printf("%d\\n", release_id());
    auto included = reinterpret_cast<int (*)()>(dlsym(RTLD_DEFAULT, "abi_included"));
    if (included) std::printf("%d\\n", included());
    std::fflush(stdout);
    std::printf("%d\\n", abi_variant_1());
}
"""
_LIBRARY = "libmacro_probe.so"
_CLIENT_SYMBOL = "abi_variant_1"
_HEADERS = {MACRO_FILE: ("macros.hpp", _MACROS), FORCE_INCLUDE: ("force.hpp", _INCLUDE)}


def _fixture(directory: Path, release: int) -> None:
    directory.mkdir(parents=True)
    (directory / "provider.cpp").write_text(_SOURCE.replace("RELEASE_ID", str(release)))
    for filename, contents in _HEADERS.values():
        (directory / filename).write_text(contents)


def _argv(profile: Profile) -> tuple[str, ...]:
    return tuple(
        arg
        for flag in profile.flags
        for arg in ((flag, _HEADERS[flag][0]) if flag in _HEADERS else (flag,))
    )


def _diagnostics(stderr: str) -> list[tuple[str, str, str | None]]:
    return [
        (item["kind"], item["message"], item.get("option"))
        for item in json.loads(stderr)
    ]


def _measure_compiler(
    directory: Path, cc: str, profile: Profile, release: int
) -> tuple[Path, dict[str, Any]]:
    _fixture(directory, release)
    library = directory / _LIBRARY
    options = [cc, "-std=c++17", "-fdiagnostics-format=json", *_argv(profile)]
    preprocessed = run([*options, "-E", "-P", "provider.cpp"], directory, check=False)
    compiled = run(
        [
            *options,
            "-shared",
            "-fPIC",
            "-s",
            f"-Wl,-soname,{_LIBRARY}",
            "provider.cpp",
            "-o",
            _LIBRARY,
        ],
        directory,
        check=False,
    )
    outcome = profile.outcome()
    rejection = outcome.diagnostic == "error"
    expected_diagnostics = (
        [
            (
                outcome.diagnostic,
                '"ABI_LEVEL" redefined',
                "-Werror" if rejection else None,
            )
        ]
        if outcome.diagnostic
        else []
    )
    observed = _diagnostics(preprocessed.stderr)
    if (
        preprocessed.returncode != int(rejection)
        or compiled.returncode != int(rejection)
        or observed != expected_diagnostics
        or _diagnostics(compiled.stderr) != observed
        or compiled.stdout
        or library.is_file() == rejection
    ):
        raise ValueError(
            f"{profile.name}: expected compiler exit {int(rejection)} and {expected_diagnostics}, "
            f"got {preprocessed.returncode}/{compiled.returncode}: {preprocessed.stderr} {compiled.stderr}"
        )
    tokens = preprocessed.stdout.split()
    expected = []
    if outcome.included_level is not None:
        expected.append(
            f'extern "C" int abi_included() {{ return {outcome.included_level}; }}'
        )
    expected.extend(
        (
            f'extern "C" int abi_variant_{outcome.level}() {{ return {outcome.level}; }}',
            f'extern "C" int release_id() {{ return {release}; }}',
        )
    )
    if tokens != " ".join(expected).split():
        raise ValueError(
            f"{profile.name}: unexpected preprocessed tokens: {preprocessed.stdout}"
        )
    return library, {
        "preprocess_exit": preprocessed.returncode,
        "build_exit": compiled.returncode,
        "diagnostics": observed,
        "preprocessed_tokens": tokens,
    }


def _run_client(
    client: Path, library: Path, outcome: Outcome, release: int
) -> dict[str, Any]:
    proc = run(
        ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={library.parent}", client],
        library.parent,
        check=False,
    )
    output = proc.stdout.splitlines()
    expected = [str(release)]
    if outcome.included_level is not None:
        expected.append(str(outcome.included_level))
    binds = outcome.level == 1
    if binds:
        expected.append("1")
    diagnostic, _, missing = proc.stderr.strip().rpartition("undefined symbol: ")
    if (
        output != expected
        or proc.returncode != (0 if binds else 127)
        or (
            bool(proc.stderr)
            if binds
            else ("symbol lookup error:" not in diagnostic or missing != _CLIENT_SYMBOL)
        )
    ):
        raise ValueError(f"{library.parent.name}: unexpected client result: {proc}")
    return {
        "exit": proc.returncode,
        "output": output,
        "missing_symbol": missing or None,
    }


def _freeze_client(work: Path, cc: str) -> tuple[Path, AbiSnapshot, dict[str, Any]]:
    baseline = Profile((DEFINE_ONE,))
    library, _ = _measure_compiler(work / "baseline", cc, baseline, 17)
    client = work / "client"
    run(
        [
            cc,
            "-fplt",
            "-Wl,-z,lazy",
            "-x",
            "c++",
            "-",
            "-x",
            "none",
            library,
            "-ldl",
            "-o",
            client,
        ],
        work,
        _CLIENT,
    )
    imports = {
        symbol
        for symbol in dynamic_symbols(client, "--undefined-only")
        if symbol.startswith("abi_variant_")
    }
    if imports != {_CLIENT_SYMBOL}:
        raise ValueError(f"unexpected frozen imports: {imports}")
    control = _run_client(client, library, baseline.outcome(), 17)
    return client, binary_snapshot(library, "old"), control


def _observe_abi(
    library: Path, outcome: Outcome, client: Path, previous: AbiSnapshot
) -> dict[str, Any]:
    variant = f"abi_variant_{outcome.level}"
    expected_exports = {variant, "release_id"}
    if outcome.included_level is not None:
        expected_exports.add("abi_included")
    exports = dynamic_symbols(library, "--defined-only")
    if exports.keys() != expected_exports or any(
        fields[0] != "T" for fields in exports.values()
    ):
        raise ValueError(f"{library.parent.name}: unexpected exports: {exports}")
    execution = _run_client(client, library, outcome, 43)
    judgement = CHECKER.judge(previous, binary_snapshot(library, "new"))
    breaks = [f for f in judgement.findings if f.impact == "BREAKING"]
    binds = _CLIENT_SYMBOL in expected_exports
    if binds:
        valid = judgement.verdict == "NO_CHANGE" and not judgement.findings
    else:
        valid = (
            judgement.verdict == "BREAKING"
            and len(breaks) == 1
            and breaks[0].symbol == _CLIENT_SYMBOL
            and (
                breaks[0].kind == "FUNC_REMOVED_ELF_ONLY"
                or (
                    breaks[0].kind == "FUNC_LIKELY_RENAMED"
                    and breaks[0].new_value in expected_exports - {"release_id"}
                )
            )
        )
    if not valid:
        raise ValueError(
            f"{library.parent.name}: unexpected ABI verdict and findings: {judgement}"
        )
    return {
        "exports": sorted(exports),
        "provider_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
        "execution": execution,
        "checker": {
            "verdict": judgement.verdict,
            "findings": [asdict(finding) for finding in judgement.findings],
        },
    }


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, previous, control = _freeze_client(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        library, observation = _measure_compiler(work / profile.name, cc, profile, 43)
        if observation["build_exit"] == 0:
            observation["abi"] = _observe_abi(
                library, profile.outcome(), client, previous
            )
        rows[profile.name] = {
            "flags": profile.flags,
            "argv": _argv(profile),
            "observation": observation,
        }
    for profile in selected if compact else cover:
        representative = cover[profile].name
        if rows[profile.name]["observation"] != rows[representative]["observation"]:
            raise ValueError(
                f"{profile.name}: observation differs from {representative}"
            )
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError(
            "two selected GCC macro profiles produce identical observations"
        )
    one_flag_outcomes = {
        profile.outcome() for profile in cover if len(profile.flags) <= 1
    }
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control": control,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: rep.name for p, rep in cover.items()},
            "minimum_replacements": len(selected),
            "outcomes_missing_from_single_flag_sweep": len(selected)
            - len(one_flag_outcomes),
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
