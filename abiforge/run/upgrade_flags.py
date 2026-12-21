# SPDX-License-Identifier: Apache-2.0
"""Replay one released binary client across compiler option changes on Linux."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.model.upgrade_minimum import check_transfer, profiles
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.l2_mechanisms import _receipt
from abiforge.run.linux_calibration import release_sections
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot
    from abiforge.checkers.protocol import Judgement
    from abiforge.model.upgrade_minimum import Profile


_HEADER = """\
enum Mode { idle = 0, active = 42 };
struct Packet {
    unsigned char lead;
    Mode mode;
    wchar_t code;
    unsigned char tail[12];
};
extern "C" Packet packet;
extern "C" unsigned char byte_at(unsigned index);
"""
_PROVIDER = """\
#include "api.hpp"
Packet packet = { 7, active, L'U', { 119 } };
unsigned char byte_at(unsigned index) {
    unsigned char bytes[sizeof(Packet)];
    __builtin_memcpy(bytes, &packet, sizeof(Packet));
    return index < sizeof(Packet) ? bytes[index] : 255;
}
"""
# Both consumers exchange scalars only. The original executable samples bytes
# at its compiled offsets and never dereferences a mismatched Packet pointer.
_CLIENT = r"""
#include "api.hpp"
extern "C" int printf(const char *, ...);
int main() {
    printf("%u %u %u\n",
           unsigned(byte_at(__builtin_offsetof(Packet, mode))),
           unsigned(byte_at(__builtin_offsetof(Packet, code))),
           unsigned(byte_at(__builtin_offsetof(Packet, tail))));
}
"""
_PROBE = r"""
#include "api.hpp"
extern "C" int printf(const char *, ...);
int main() {
    printf("%zu %zu %zu %zu %zu %zu %zu\n",
           sizeof(Packet), alignof(Packet), sizeof(Mode), sizeof(wchar_t),
           __builtin_offsetof(Packet, mode), __builtin_offsetof(Packet, code),
           __builtin_offsetof(Packet, tail));
}
"""
_LIB = "libupgrade_flags.so"
_LEVELS = ("L0", "L2", "L2+flags", "L3")


def _flags(profile: Profile) -> list[str]:
    options = []
    if profile.pack is not None:
        options.append(f"-fpack-struct={profile.pack}")
    if profile.short_enums:
        options.append("-fshort-enums")
    if profile.short_wchar:
        options.append("-fshort-wchar")
    return options


def _build(
    folder: Path, driver: str, profile: Profile, *, source_text: str = _PROVIDER
) -> tuple[int, ...]:
    folder.mkdir(parents=True)
    (folder / "api.hpp").write_text(_HEADER, encoding="utf-8")
    source = folder / "provider.cpp"
    source.write_text(source_text, encoding="utf-8")
    compile_args = [
        driver,
        "-std=c++17",
        "-g0",
        "-fPIC",
        f"-{profile.opt}",
        *_flags(profile),
    ]
    command = [*compile_args, "-c", str(source), "-o", "provider.o"]
    run(command, folder)
    (folder / "compile_commands.json").write_text(
        json.dumps(
            [{"directory": str(folder), "file": str(source), "arguments": command}]
        ),
        encoding="utf-8",
    )
    run(
        [driver, "-shared", "-s", f"-Wl,-soname,{_LIB}", "provider.o", "-o", _LIB],
        folder,
    )
    release_sections(run(["readelf", "-SW", _LIB], folder).stdout)
    run([*compile_args, "-x", "c++", "-", "-o", "probe"], folder, _PROBE)
    layout = tuple(map(int, run(["./probe"], folder).stdout.split()))
    if layout != profile.layout:
        raise ValueError(
            f"{profile.id} compiler measured {layout}, expected {profile.layout}"
        )
    symbols = dynamic_symbols(folder / _LIB, "--defined-only")
    if (
        symbols.keys() != {"byte_at", "packet"}
        or int(symbols["packet"][2], 16) != layout[0]
    ):
        raise ValueError(f"{profile.id} unexpected exports or packet size: {symbols}")
    return layout


def _freeze(folder: Path, driver: str, profile: Profile) -> Path:
    client = folder / "client"
    run(
        [
            driver,
            "-std=c++17",
            "-O2",
            *_flags(profile),
            "-x",
            "c++",
            "-",
            "-x",
            "none",
            f"./{_LIB}",
            "-o",
            client,
        ],
        folder,
        _CLIENT,
    )
    imports = dynamic_symbols(client, "--undefined-only")
    if "byte_at" not in imports or "packet" in imports:
        raise ValueError("client must use the byte accessor only")
    return client


def _call(folder: Path, client: Path) -> tuple[int, ...]:
    result = run(
        ["env", "-i", "LD_BIND_NOW=1", f"LD_LIBRARY_PATH={folder}", client], folder
    )
    return tuple(map(int, result.stdout.split()))


def _snapshot(
    folder: Path, driver: str, profile: Profile, backend: str, level: str, version: str
) -> AbiSnapshot:
    options = _flags(profile) if level == "L2+flags" else []
    # Keep the provider source, probes and compile database out of the
    # release directory. Only the L3 dump receives the real database.
    with tempfile.TemporaryDirectory() as release:
        library = Path(release) / _LIB
        shutil.copyfile(folder / _LIB, library)
        headers = []
        if level != "L0":
            headers.append(Path(release) / "api.hpp")
            shutil.copyfile(folder / "api.hpp", headers[0])
        snap = snapshot(
            library,
            headers,
            version=version,
            is_cxx=True,
            compiler=driver,
            backend=backend,
            gcc_options=" ".join(["-std=c++17", *options]),
            public_dump=True,
            build_info=folder / "compile_commands.json" if level == "L3" else None,
        )
    verify_release_evidence(snap, None if level == "L0" else backend)
    if (snap.build_source is not None) != (level == "L3"):
        raise ValueError(f"incorrect build evidence at {level}")
    if snap.build_source is not None:
        evidence = snap.build_source.build_evidence
        units = evidence.compile_units if evidence else []
        if len(units) != 1 or not set(_flags(profile)).issubset(
            units[0].abi_relevant_flags
        ):
            raise ValueError(f"missing L3 compiler flags for {profile.id}")
    return snap


def _classify(changed: bool, verdict: str) -> str:
    if verdict in {"BREAKING", "API_BREAK"}:
        return "TP" if changed else "FP"
    if verdict in {"NO_CHANGE", "COMPATIBLE"}:
        return "FN" if changed else "TN"
    if verdict == "COMPATIBLE_WITH_RISK":
        return "risk"
    return "unknown"


def _validate(level: str, old: Profile, new: Profile, result: Judgement) -> str:
    """Require an attributable diagnosis for every visible layout break."""
    changed = new.layout != old.layout
    outcome = _classify(changed, result.verdict)
    if outcome in {"FP", "unknown"}:
        raise ValueError(f"{level} {new.id} {outcome}: {result}")
    if not changed:
        if any(f.impact in {"BREAKING", "API_BREAK"} for f in result.findings):
            raise ValueError(f"false break on {new.id}: {result}")
        return outcome
    if level in {"L0", "L2"}:
        before, after = old.layout[0], new.layout[0]
        if before == after:
            # Validate against a byte-identical compatible twin separately.
            return outcome
        kind, symbol, field = "SYMBOL_SIZE_CHANGED", "packet", None
    else:
        before, after = old.layout[-1] * 8, new.layout[-1] * 8
        kind, symbol, field = "TYPE_FIELD_OFFSET_CHANGED", "Packet", "tail"
    if result.verdict != "BREAKING" or not any(
        (f.kind, f.symbol, f.field_name, f.old_value, f.new_value, f.impact)
        == (kind, symbol, field, str(before), str(after), "BREAKING")
        for f in result.findings
    ):
        raise ValueError(f"{level} {new.id} missing {kind} on {symbol}: {result}")
    return outcome


def _scan(
    folder: Path,
    driver: str,
    backend: str,
    baseline: dict[str, AbiSnapshot],
    old: Profile,
    new: Profile,
) -> dict[str, Any]:
    results = {}
    for level, original in baseline.items():
        replacement = _snapshot(folder, driver, new, backend, level, "new")
        judgement = CHECKER.judge(original, replacement)
        results[level] = {
            "outcome": _validate(level, old, new, judgement),
            **_receipt(judgement),
        }
    return results


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _twin(
    folder: Path,
    driver: str,
    backend: str,
    client: Path,
    baseline: dict[str, AbiSnapshot],
    old: Profile,
    new: Profile,
    results: dict[str, Any],
) -> dict[str, Any]:
    """Prove an observation ceiling via a real, compatible replacement.

    Identical bytes at 8..11 mean a short code 0x55 followed by tail[0]=119
    in one build and a four-byte code 0x770055 in the other. Data values
    are unconstrained by the ABI. The layout, not output alone, is the oracle.
    """
    control = folder.parent / f"twin-{new.id}"
    twin = next(
        p
        for p in profiles()
        if p.opt == new.opt
        and p.pack == new.pack
        and not p.short_enums
        and not p.short_wchar
    )
    source = _PROVIDER.replace("L'U', { 119 }", "0x770055, { 0 }")
    layout = _build(control, driver, twin, source_text=source)
    if layout != old.layout or any(
        (control / name).read_bytes() != (folder / name).read_bytes()
        for name in ("api.hpp", _LIB)
    ):
        raise ValueError(f"{new.id} missing byte-identical compatible twin")
    frozen = _call(control, client)
    matched = _call(control, _freeze(control, driver, twin))
    corrected = _call(folder, _freeze(folder, driver, new))
    if frozen != (42, 85, 0) or matched != frozen or corrected != (42, 85, 119):
        raise ValueError(f"{new.id} twin failed to distinguish correct tail access")
    comparisons = _scan(control, driver, backend, baseline, old, twin)
    for level in ("L0", "L2"):
        for key in ("verdict", "findings", "disclosed", "kinds"):
            if comparisons[level][key] != results[level][key]:
                raise ValueError(f"{level} distinguished identical inputs at {new.id}")
    return {
        "id": twin.id,
        "layout": layout,
        "frozen": frozen,
        "matched": matched,
        "matched_on_break": corrected,
        "elf_sha256": _sha256(control / _LIB),
        "header_sha256": _sha256(control / "api.hpp"),
        "levels": comparisons,
    }


def _transfer(rows: dict[str, Any], reduced: bool) -> dict[str, str]:
    exceptions: dict[str, str] = {}
    if reduced:
        return exceptions
    for level in _LEVELS:
        observations = {
            name: (r["layout"], r["frozen"], r["levels"][level])
            for name, r in rows.items()
        }
        try:
            check_transfer(observations)
        except ValueError as exc:
            # L3 includes actual flag changes such as packing=4, even when
            # the compiler layout coincides with the default. Never project
            # these findings through layout equivalence.
            if level != "L3":
                raise ValueError(f"{level} transfer failed: {exc}") from exc
            exceptions[level] = str(exc)
    return exceptions


def _replay(root: Path, driver: str, backend: str, reduced: bool) -> dict[str, Any]:
    grid = profiles()
    old = grid[0]
    original = root / "old"
    _build(original, driver, old)
    client = _freeze(original, driver, old)
    correct = _call(original, client)
    if correct != (42, 85, 119):
        raise ValueError(f"incorrect frozen baseline {correct}")
    baseline = {
        level: _snapshot(original, driver, old, backend, level, "old")
        for level in _LEVELS
    }
    rows = {}
    for profile in grid:
        if reduced and not profile.selected:
            continue
        folder = root / profile.id
        source = _PROVIDER
        if profile == old:
            source += "__attribute__((used)) static int private_value() { return 9; }\n"
        layout = _build(folder, driver, profile, source_text=source)
        frozen = _call(folder, client)
        values = dict(zip(layout[-3:], correct, strict=True))
        expected = tuple(values.get(offset, 0) for offset in old.layout[-3:])
        if frozen != expected or (frozen == correct) != (layout == old.layout):
            raise ValueError(
                f"{profile.id} measured {frozen}, expected {expected} for {layout}"
            )
        levels = _scan(folder, driver, backend, baseline, old, profile)
        row = {
            "flags": [f"-{profile.opt}", *_flags(profile)],
            "representative": profile.representative,
            "layout": layout,
            "frozen": frozen,
            "elf_sha256": _sha256(folder / _LIB),
            "header_sha256": _sha256(folder / "api.hpp"),
            "levels": levels,
        }
        if layout != old.layout and layout[0] == old.layout[0]:
            row["twin"] = _twin(
                folder, driver, backend, client, baseline, old, profile, levels
            )
        rows[profile.id] = row
    return {
        "version": run([driver, "--version"], original).stdout.splitlines()[0],
        "client_sha256": _sha256(client),
        "old": old.id,
        "baseline": correct,
        "rows": rows,
        "transfer_exceptions": _transfer(rows, reduced),
    }


def campaign(backend: str, *, reduced: bool = False) -> dict[str, Any]:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("Packet requires Linux x86-64")
    with tempfile.TemporaryDirectory() as tmp:
        producers = {
            driver: _replay(Path(tmp) / driver, driver, backend, reduced)
            for driver in ("g++", "clang++")
        }
    counts = {
        level: dict.fromkeys(("TP", "TN", "FP", "FN", "risk", "unknown"), 0)
        for level in _LEVELS
    }
    for producer in producers.values():
        for row in producer["rows"].values():
            for level, observation in row["levels"].items():
                counts[level][observation["outcome"]] += 1
    return {
        "backend": backend,
        "mode": "reduced" if reduced else "full",
        "counts": counts,
        "producers": producers,
        "transfer": {
            level: None
            if reduced
            else all(level not in p["transfer_exceptions"] for p in producers.values())
            for level in _LEVELS
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    parser.add_argument(
        "--reduced",
        action="store_true",
        help="Run layout representatives only. Does not validate transfer.",
    )
    options = parser.parse_args()
    result = campaign(options.backend, reduced=options.reduced)
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "producers"}))


if __name__ == "__main__":
    main()
