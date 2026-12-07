"""Replay a minimal covering set for GCC vector mangling and compatibility aliases."""

from __future__ import annotations

import argparse
import json
import platform
import tempfile
from pathlib import Path
from shutil import which
from subprocess import run as run_process
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.compiler_option_interactions import (
    BASELINES,
    PROFILES,
    REPRESENTATIVES,
    VECTOR_SYMBOLS,
    Profile,
    minimum_cover,
)
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from subprocess import CompletedProcess

    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "liboption_probe.so"
_DECLARATIONS = """
using Vec = int __attribute__((vector_size(16)));
int probe(Vec);
extern "C" __attribute__((visibility("default"))) int release_id();
"""
_PROVIDER = (
    _DECLARATIONS
    + """
int probe(Vec v) { return v[0] + 2 * v[3]; }
int release_id() { return RELEASE_ID; }
"""
)
_CLIENT = (
    _DECLARATIONS
    + """
#include <cstdio>
int main() {
    std::printf("%d\\n", release_id());
    std::fflush(stdout);
    Vec v = {3, 5, 7, 4};
    std::printf("%d\\n", probe(v));
}
"""
)
_STANDARD = "-std=c++17"
_OLD_ID, _NEW_ID, _VALUE = 17, 73, 11


def build_vector_provider(
    directory: Path,
    cc: str,
    flags: tuple[str, ...],
    release_id: int,
    *,
    check: bool = True,
) -> tuple[Path, CompletedProcess[str]]:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    result = run(
        [
            cc,
            _STANDARD,
            *flags,
            f"-DRELEASE_ID={release_id}",
            "-shared",
            "-fPIC",
            "-s",
            f"-Wl,-soname,{_LIBRARY}",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        directory,
        _PROVIDER,
        check=check,
    )
    return library, result


def dynamic_symbols(path: Path, selection: str) -> dict[str, list[str]]:
    lines = run(["nm", "-D", selection, "--format=posix", path], path.parent).stdout
    return {name: fields for name, *fields in map(str.split, lines.splitlines())}


def _check_exports(library: Path, profile: Profile) -> tuple[list[str], bool]:
    entries = dynamic_symbols(library, "--defined-only")
    expected = {*profile.vector_exports(), "release_id"}
    if entries.keys() != expected or any(
        fields[0] != "T" for fields in entries.values()
    ):
        raise ValueError(
            f"{profile.name}: expected global text exports {sorted(expected)}, got {entries}"
        )
    addresses = {entries[name][1] for name in profile.vector_exports()}
    if len(addresses) > 1:
        raise ValueError(
            f"{profile.name}: the compatibility name does not alias the same address"
        )
    return sorted(entries), len(addresses) == 1 and len(profile.vector_exports()) == 2


def _freeze_client(cc: str, baseline: Profile, library: Path) -> Path:
    client = library.with_name("client")
    run(
        [
            cc,
            _STANDARD,
            *baseline.flags(),
            "-fplt",
            "-Wl,-z,lazy",
            "-x",
            "c++",
            "-",
            "-x",
            "none",
            library,
            "-o",
            client,
        ],
        library.parent,
        _CLIENT,
    )
    imports = dynamic_symbols(client, "--undefined-only")
    if set(imports) & set(VECTOR_SYMBOLS.values()) != {VECTOR_SYMBOLS[baseline.abi]}:
        raise ValueError(
            f"{baseline.name}: unexpected frozen client imports {sorted(imports)}"
        )
    return client


def run_symbol_client(
    client: Path,
    library: Path,
    symbol: str,
    *,
    binds: bool,
    release_id: int,
    value: int,
) -> dict[str, str | int | list[str] | None]:
    """Verify which provider loaded and whether the client's frozen import binds."""
    # Lazy PLT binding lets the control identify the actual loaded provider even
    # when the subsequent typed call fails. Start with a clean loader environment.
    result = run_process(
        [client],
        cwd=library.parent,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    output = result.stdout.splitlines()
    diagnostic, _, missing = result.stderr.strip().rpartition("undefined symbol: ")
    if binds:
        expected = (
            result.returncode == 0
            and output == [str(release_id), str(value)]
            and not result.stderr
        )
    else:
        expected = (
            result.returncode == 127
            and output == [str(release_id)]
            and "symbol lookup error:" in diagnostic
            and missing == symbol
        )
    if not expected:
        raise ValueError(
            f"{library.parent.name}, frozen import {symbol}: expected binds={binds} "
            f"with release {release_id}, got {result.returncode}, {result.stdout!r}, {result.stderr!r}"
        )
    return {
        "symbol": symbol,
        "exit": result.returncode,
        "output": output,
        "missing_symbol": None if binds else missing,
    }


def binary_snapshot(library: Path, version: str) -> AbiSnapshot:
    return snapshot(
        library, [], version=version, is_cxx=True, backend="castxml", gcc_options=None
    )


def check_symbol_linkage(
    old: AbiSnapshot, new: AbiSnapshot, name: str, symbol: str, *, binds: bool
) -> dict[str, Any]:
    """Check the ABI verdict and whether it attributes a break to the client import."""
    judgement = CHECKER.judge(old, new)
    findings = sorted(
        (f.kind, f.symbol, f.impact or "", tuple(sorted(f.affected_symbols)))
        for f in judgement.findings
    )
    attribution = any(
        f.impact == "BREAKING" and symbol in (f.symbol, *f.affected_symbols)
        for f in judgement.findings
    )
    if binds:
        expected = (
            judgement.verdict in {"NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK"}
            and not attribution
        )
    else:
        expected = judgement.verdict == "BREAKING" and attribution
    if not expected:
        raise ValueError(
            f"{name}, {symbol}: expected binds={binds}, "
            f"checker gave {judgement.verdict}: {findings}"
        )
    return {"verdict": judgement.verdict, "findings": findings}


def native_gcc(cc: str) -> tuple[str, str, str]:
    """Resolve the native GCC driver and record its target and version."""
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("this campaign requires native Linux x86-64")
    if not (compiler := which(cc)):
        raise ValueError(f"compiler not found: {cc}")
    # Keep the driver's basename, which wrappers can use to select C++ mode.
    cc = str(Path(compiler).absolute())
    version = run([cc, "--version"], None).stdout.splitlines()[0]
    target = run([cc, "-dumpmachine"], None).stdout.strip()
    if "clang" in version.lower() or not (
        target.startswith("x86_64-") and target.endswith("-linux-gnu")
    ):
        raise ValueError(
            f"this campaign requires native Linux x86-64 GNU GCC, got {version} ({target})"
        )
    return cc, version, target


def freeze_vector_clients(
    work: Path, cc: str
) -> tuple[dict[str, tuple[Path, AbiSnapshot]], dict[str, Any]]:
    """Build and validate both typed clients against their original providers."""
    baselines = {}
    controls = {}
    for profile in BASELINES:
        library, _ = build_vector_provider(
            work / f"baseline-{profile.abi}", cc, profile.flags(), _OLD_ID
        )
        _check_exports(library, profile)
        client = _freeze_client(cc, profile, library)
        symbol = VECTOR_SYMBOLS[profile.abi]
        controls[profile.name] = {
            "flags": profile.flags(),
            "execution": run_symbol_client(
                client, library, symbol, binds=True, release_id=_OLD_ID, value=_VALUE
            ),
        }
        baselines[symbol] = (client, binary_snapshot(library, "old"))
    return baselines, controls


def observe_vector_provider(
    library: Path, profile: Profile, baselines: dict[str, tuple[Path, AbiSnapshot]]
) -> dict[str, Any]:
    """Read ELF exports and exercise both frozen clients and binary comparisons."""
    exports, strong_alias = _check_exports(library, profile)
    after = binary_snapshot(library, "new")
    clients = {}
    for symbol, (client, before) in baselines.items():
        binds = symbol in profile.vector_exports()
        clients[symbol] = {
            "execution": run_symbol_client(
                client, library, symbol, binds=binds, release_id=_NEW_ID, value=_VALUE
            ),
            "checker": check_symbol_linkage(
                before, after, profile.name, symbol, binds=binds
            ),
        }
    return {"exports": exports, "strong_alias": strong_alias, "clients": clients}


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    """Compile each scheduled replacement and validate the declared export model."""
    work = work.resolve()
    cc, version, target = native_gcc(cc)
    cover = minimum_cover()
    baselines, controls = freeze_vector_clients(work, cc)

    rows = {}
    for profile in REPRESENTATIVES if compact else PROFILES:
        directory = work / profile.name
        library, _ = build_vector_provider(directory, cc, profile.flags(), _NEW_ID)
        rows[profile.name] = {
            "flags": profile.flags(),
            "observation": observe_vector_provider(library, profile, baselines),
        }

    for profile, representative in cover.items():
        if (
            profile.name in rows
            and rows[profile.name]["observation"]
            != rows[representative.name]["observation"]
        ):
            raise ValueError(
                f"{profile.name}: observation differs from representative {representative.name}"
            )

    base_flags = BASELINES[0].flags()
    single_switch = {
        profile.vector_exports()
        for profile in PROFILES
        if sum(a != b for a, b in zip(base_flags, profile.flags(), strict=True)) <= 1
    }
    return {
        "compiler": version,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "controls": controls,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: rep.name for p, rep in cover.items()},
            "minimum_replacements": len({p.vector_exports() for p in cover}),
            "uncovered_by_single_switch": sorted(
                {p.vector_exports() for p in cover} - single_switch
            ),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument(
        "--compact",
        action="store_true",
        help="rebuild only the four certified representatives",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
