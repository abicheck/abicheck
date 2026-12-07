"""Prove GCC dialect precedence with parser, ELF, and frozen-client evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.model.compiler_cxx_dialects import (
    DIALECTS,
    Profile,
    active_dialect,
    minimum_cover,
    profile_name,
)
from abiforge.model.compiler_inventory import option_inventory
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    check_symbol_linkage,
    dynamic_symbols,
    native_gcc,
    run_symbol_client,
)
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

GCC_VERSION = "14.2.0"
_LIBRARY = "libdialect_probe.so"
_SYMBOLS = {False: "_Z13dialect_probec", True: "_Z13dialect_probeDu"}
_BASELINES = {"-std=c++17": 17, "-std=c++20": 20}
_NEW_ID, _VALUE = 73, 18
_DECLARATIONS = """#ifdef __cpp_char8_t
typedef char8_t CodeUnit;
#else
typedef char CodeUnit;
#endif
int dialect_probe(CodeUnit value);
extern "C" int release_id();
"""
_PROVIDER = (
    _DECLARATIONS
    + """int dialect_probe(CodeUnit value) { return value + 11; }
int release_id() { return RELEASE_ID; }
"""
)
_CLIENT = (
    _DECLARATIONS
    + """#include <cstdio>
int main() {
    std::printf("%d\\n", release_id());
    std::fflush(stdout);
    std::printf("%d\\n", dialect_probe(static_cast<CodeUnit>(7)));
}
"""
)
_GNU_SOURCE = "typedef typeof(1) T;\nT use_typeof(T value) { return value; }\n"
_MACROS = {"__cplusplus", "__STRICT_ANSI__", "__cpp_char8_t"}


def _check_inventory(cc: str) -> None:
    if run([cc, "-dumpfullversion"], None).stdout.strip() != GCC_VERSION:
        raise ValueError(f"the concrete C++ dialect grid requires GCC {GCC_VERSION}")
    advertised = {
        flag
        for flag in option_inventory(cc)["options"]
        if flag == "-ansi" or flag.startswith(("-std=c++", "-std=gnu++"))
    }
    if advertised != DIALECTS.keys():
        raise ValueError(
            f"unmodeled dialect flags: {sorted(advertised - DIALECTS.keys())}; "
            f"modeled dialect flags missing from help: {sorted(DIALECTS.keys() - advertised)}"
        )


def _observe_frontend(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    commands = [cc, *profile, "-x", "c++"]
    macro_output = run([*commands, "-E", "-dM", "-"], work, "").stdout
    macros = {
        name: " ".join(values)
        for _, name, *values in map(str.split, macro_output.splitlines())
        if name in _MACROS
    }
    dialect = active_dialect(profile)
    predicted = {"__cplusplus": f"{dialect.cplusplus}L"}
    if dialect.strict:
        predicted["__STRICT_ANSI__"] = "1"
    if dialect.char8:
        predicted["__cpp_char8_t"] = "202207L"
    if macros != predicted:
        raise ValueError(f"{profile_name(profile)}: expected {predicted}, got {macros}")
    gnu = run([*commands, "-fsyntax-only", "-"], work, _GNU_SOURCE, check=False)
    if (
        gnu.returncode != int(dialect.strict)
        or gnu.stdout
        or (
            "error: ISO C++ forbids declaration of 'typeof'" not in gnu.stderr
            if dialect.strict
            else bool(gnu.stderr)
        )
    ):
        raise ValueError(
            f"{profile_name(profile)}: unexpected result for GNU typeof: {gnu}"
        )
    return {"macros": macros, "gnu_typeof_exit": gnu.returncode}


def _build(
    directory: Path, cc: str, profile: Profile, release: int
) -> tuple[Path, list[str]]:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    proc = run(
        [
            cc,
            *profile,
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
        _PROVIDER.replace("RELEASE_ID", str(release)),
    )
    symbol = _SYMBOLS[active_dialect(profile).char8]
    exports = dynamic_symbols(library, "--defined-only")
    if (
        proc.stderr
        or proc.stdout
        or exports.keys() != {"release_id", symbol}
        or any(fields[0] != "T" for fields in exports.values())
    ):
        raise ValueError(
            f"{profile_name(profile)}: unexpected provider exports or diagnostics: {exports}, {proc}"
        )
    return library, sorted(exports)


def _freeze_clients(
    work: Path, cc: str
) -> tuple[dict[str, tuple[Path, AbiSnapshot]], dict[str, Any]]:
    clients, controls = {}, {}
    for flag, release in _BASELINES.items():
        profile = (flag,)
        baseline, _ = _build(
            work / f"baseline-{profile_name(profile)}", cc, profile, release
        )
        client = baseline.with_name("client")
        run(
            [
                cc,
                flag,
                "-fplt",
                "-Wl,-z,lazy",
                "-x",
                "c++",
                "-",
                "-x",
                "none",
                baseline,
                "-o",
                client,
            ],
            baseline.parent,
            _CLIENT,
        )
        symbol = _SYMBOLS[active_dialect(profile).char8]
        imports = dynamic_symbols(client, "--undefined-only").keys() & _SYMBOLS.values()
        if imports != {symbol}:
            raise ValueError(f"{flag}: unexpected frozen imports: {imports}")
        controls[flag] = run_symbol_client(
            client, baseline, symbol, binds=True, release_id=release, value=_VALUE
        )
        clients[symbol] = (client, binary_snapshot(baseline, "old"))
    return clients, controls


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    _check_inventory(cc)
    work = work.resolve()
    clients, controls = _freeze_clients(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    abi_representatives: dict[bool, Profile] = {}
    provider_bytes: dict[bool, bytes] = {}
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        label = profile_name(profile)
        frontend = _observe_frontend(work, cc, profile)
        library, exports = _build(work / label, cc, profile, _NEW_ID)
        image = library.read_bytes()
        char8 = active_dialect(profile).char8
        if provider_bytes.setdefault(char8, image) != image:
            raise ValueError(f"{label}: provider bytes differ within its ABI class")
        abi_representatives.setdefault(char8, profile)
        current = binary_snapshot(library, "new")
        abi = {
            "exports": exports,
            "provider_sha256": hashlib.sha256(image).hexdigest(),
            "clients": {
                symbol: {
                    "execution": run_symbol_client(
                        client,
                        library,
                        symbol,
                        binds=symbol in exports,
                        release_id=_NEW_ID,
                        value=_VALUE,
                    ),
                    "checker": check_symbol_linkage(
                        previous,
                        current,
                        label,
                        symbol,
                        binds=symbol in exports,
                    ),
                }
                for symbol, (client, previous) in clients.items()
            },
        }
        rows[label] = {"flags": profile, "observation": {**frontend, "abi": abi}}

    profiles = selected if compact else cover
    for profile in profiles:
        label, representative = profile_name(profile), profile_name(cover[profile])
        abi_rep = profile_name(abi_representatives[active_dialect(profile).char8])
        if rows[label]["observation"] != rows[representative]["observation"]:
            raise ValueError(
                f"{label}: joint dialect observation differs from {representative}"
            )
        if rows[label]["observation"]["abi"] != rows[abi_rep]["observation"]["abi"]:
            raise ValueError(f"{label}: ABI observation differs from {abi_rep}")
    if len(
        {
            json.dumps(rows[profile_name(p)]["observation"], sort_keys=True)
            for p in selected
        }
    ) != len(selected) or len(set(provider_bytes.values())) != len(abi_representatives):
        raise ValueError("two representatives cover the same observation")
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++",
        "mode": "compact" if compact else "reference",
        "controls": controls,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                profile_name(p): profile_name(rep) for p, rep in cover.items()
            },
            "minimum_replacements": len(selected),
            "abi_profile_to_representative": {
                profile_name(p): profile_name(
                    abi_representatives[active_dialect(p).char8]
                )
                for p in cover
            },
            "minimum_abi_replacements": len(abi_representatives),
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
