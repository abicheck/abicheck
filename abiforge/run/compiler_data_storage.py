"""Prove GCC tentative definition handling and initialized storage placement."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_data_storage import DEFINITIONS, Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "libdata_storage.so"
_SHARED = "shared_value"
_ZERO = "zero_value"
_NONZERO = "nonzero_value"
_PREFIX = '#ifdef __cplusplus\nextern "C" {\n#endif\n'
_SUFFIX = "#ifdef __cplusplus\n}\n#endif\n"
_PRIMARY = """SHARED_DECL;
int zero_value = 0;
int nonzero_value = NONZERO;
int dep_probe(void) { return shared_value + zero_value + nonzero_value; }
"""
_CLIENT = (
    _PREFIX
    + """extern int shared_value;
extern int zero_value;
extern int nonzero_value;
int dep_probe(void);
"""
    + _SUFFIX
    + """
int main(void) {
    int total = shared_value + zero_value + nonzero_value;
    if (zero_value != 0 || dep_probe() != total) return 99;
    return total;
}
"""
)
_TYPES = {".data": "SHT_PROGBITS", ".bss": "SHT_NOBITS", "SHN_COMMON": None}
_MACROS = ("__cplusplus", "__STDC_VERSION__")


def _declaration(initializer: int | None) -> str:
    return (
        "int shared_value"
        if initializer is None
        else f"int shared_value = {initializer}"
    )


def _first_source(initializer: int | None, nonzero: int) -> str:
    return (
        _PREFIX
        + _PRIMARY.replace("SHARED_DECL", _declaration(initializer)).replace(
            "NONZERO", str(nonzero)
        )
        + _SUFFIX
    )


def _compile(directory: Path, cc: str, profile: Profile, source: str) -> Path:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    proc = run([cc, *profile.argv, "-fPIC", "-c", "-", "-o", obj], directory, source)
    if proc.stderr or proc.stdout:
        raise ValueError(f"{profile.name}: unexpected compile diagnostics: {proc}")
    return obj


def _language(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    proc = run([cc, *profile.argv, "-dM", "-E", "-"], work, "")
    macros = {
        macro: " ".join(values)
        for _, macro, *values in map(str.split, proc.stdout.splitlines())
        if macro in _MACROS
    }
    expected = "__cplusplus" if profile.is_cxx else "__STDC_VERSION__"
    if proc.stderr or macros.keys() != {expected} or not macros[expected]:
        raise ValueError(f"{profile.name}: unexpected language macros {macros}")
    return macros


def _locations(
    path: Path, table_name: str, expected: dict[str, str]
) -> dict[str, dict[str, Any]]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name(table_name)
        if not isinstance(table, SymbolTableSection):
            raise ValueError(f"{path}: missing ELF symbol table {table_name}")
        observations = {}
        for symbol, location in expected.items():
            symbols = table.get_symbol_by_name(symbol) or []
            if len(symbols) != 1:
                raise ValueError(f"{path}: expected a definition of {symbol}")
            (entry,) = symbols
            index = entry["st_shndx"]
            section = elf.get_section(index) if isinstance(index, int) else None
            got_location, got_type = (
                (section.name, section["sh_type"])
                if section is not None
                else (index, None)
            )
            if (
                (got_location, got_type) != (location, _TYPES[location])
                or entry["st_info"]["type"] != "STT_OBJECT"
                or entry["st_size"] != 4
            ):
                raise ValueError(
                    f"{path}: expected {symbol} in {location}, "
                    f"got {(got_location, got_type, entry.entry)}"
                )
            observations[symbol] = {
                "section": got_location,
                "section_type": got_type,
                "size": entry["st_size"],
                "value": entry["st_value"],
            }
    return observations


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _link(
    directory: Path, cc: str, objects: tuple[Path, ...], *, rejected: bool
) -> Path | None:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    proc = run(
        [
            cc,
            "-shared",
            "-s",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            *objects,
            "-o",
            library,
        ],
        directory,
        check=False,
    )
    if proc.returncode != int(rejected) or proc.stdout or library.is_file() == rejected:
        raise ValueError(f"{directory}: unexpected link result: {proc}")
    if rejected:
        if "multiple definition of" not in proc.stderr or _SHARED not in proc.stderr:
            raise ValueError(
                f"{directory}: unexpected duplicate definition diagnostic {proc.stderr}"
            )
        return None
    if proc.stderr:
        raise ValueError(f"{directory}: unexpected link diagnostics: {proc.stderr}")
    return library


def _exports(library: Path) -> list[str]:
    symbols = dynamic_symbols(library, "--defined-only")
    if (
        symbols.keys() != {_SHARED, _ZERO, _NONZERO, "dep_probe"}
        or symbols["dep_probe"][0] != "T"
    ):
        raise ValueError(f"{library}: unexpected exports {symbols}")
    return sorted(symbols)


def _freeze(
    work: Path, cc: str
) -> tuple[Path, AbiSnapshot, dict[str, dict[str, Any]], int]:
    obj = _compile(
        work / "baseline-object", cc, Profile(("c",), (), ()), _first_source(17, 6)
    )
    library = _link(work / "baseline", cc, (obj,), rejected=False)
    assert library is not None
    _exports(library)
    client = work / "client"
    run(
        [cc, "-fPIC", "-x", "c++", "-", "-x", "none", library, "-o", client],
        work,
        _CLIENT,
    )
    imports = dynamic_symbols(client, "--undefined-only")
    if not {_SHARED, _ZERO, _NONZERO, "dep_probe"} <= imports.keys():
        raise ValueError("the frozen client is missing its original imports")
    control = run_exit_client(client, library.parent, 23)
    placement = _locations(
        library, ".dynsym", {_SHARED: ".data", _ZERO: ".bss", _NONZERO: ".data"}
    )
    return client, binary_snapshot(library, "old"), placement, control


def _layout(initializer: int | None, profile: Profile) -> dict[str, str]:
    return {
        _SHARED: ".bss" if initializer is None else profile.object_section(initializer),
        _ZERO: profile.zero_section,
        _NONZERO: ".data",
    }


def _address_alignment(address: int) -> int:
    # The ELF images load at page-aligned addresses.
    return min(address & -address, 4096)


def _expected_alignment_findings(
    before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]
) -> list[tuple[str, str, str, str, str]]:
    findings = []
    for name, old in before.items():
        old_alignment = _address_alignment(old["value"])
        new_alignment = _address_alignment(after[name]["value"])
        if new_alignment < old_alignment:
            findings.append(
                (
                    "EXPORTED_OBJECT_ALIGNMENT_REDUCED",
                    name,
                    "COMPATIBLE",
                    str(old_alignment),
                    str(new_alignment),
                )
            )
    return sorted(findings)


def _replacement(
    directory: Path,
    cc: str,
    profile: Profile,
    first: Path,
    definition: str,
    client: Path,
    previous: AbiSnapshot,
    before_placement: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    initializer = DEFINITIONS[definition]
    second = _compile(
        directory / "second",
        cc,
        profile,
        _PREFIX + _declaration(initializer) + ";\n" + _SUFFIX,
    )
    observation = {
        "second_object": {
            "sha256": _sha(second),
            "symbols": _locations(
                second, ".symtab", {_SHARED: profile.object_section(initializer)}
            ),
        },
    }
    library = _link(
        directory / "output", cc, (first, second), rejected=not profile.uses_common
    )
    if library is None:
        return {
            **observation,
            "link": {"exit": 1, "diagnostic": f"multiple definition of {_SHARED}"},
        }
    exports = _exports(library)
    execution = run_exit_client(client, library.parent, (initializer or 0) + 7)
    placement = _locations(library, ".dynsym", _layout(initializer, profile))
    verdict = CHECKER.judge(previous, binary_snapshot(library, "new"))
    expected = _expected_alignment_findings(before_placement, placement)
    findings = sorted(
        (f.kind, f.symbol, f.impact or "", str(f.old_value), str(f.new_value))
        for f in verdict.findings
    )
    if findings != expected or verdict.verdict != (
        "COMPATIBLE" if expected else "NO_CHANGE"
    ):
        raise ValueError(
            f"{profile.name}, {definition}: expected alignment findings {expected}, got {verdict}"
        )
    return {
        **observation,
        "link": {
            "exit": 0,
            "sha256": _sha(library),
            "symbols": placement,
            "exports": exports,
            "client_exit": execution,
            "checker_verdict": verdict.verdict,
            "checker_findings": findings,
        },
    }


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, previous, before_placement, control = _freeze(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        directory = work / profile.name
        first = _compile(directory / "first", cc, profile, _first_source(None, 7))
        rows[profile.name] = {
            "flags": profile.flags,
            "argv": profile.argv,
            "observation": {
                "language_macros": _language(work, cc, profile),
                "first_object": {
                    "sha256": _sha(first),
                    "symbols": _locations(
                        first,
                        ".symtab",
                        {
                            _SHARED: profile.object_section(None),
                            _ZERO: profile.zero_section,
                            _NONZERO: ".data",
                        },
                    ),
                },
                "links": {
                    definition: _replacement(
                        directory / definition,
                        cc,
                        profile,
                        first,
                        definition,
                        client,
                        previous,
                        before_placement,
                    )
                    for definition in DEFINITIONS
                },
            },
        }
    for profile in selected if compact else cover:
        rep = cover[profile].name
        if rows[profile.name]["observation"] != rows[rep]["observation"]:
            raise ValueError(f"{profile.name}: storage observation differs from {rep}")
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError(
            "two data-storage representatives produce identical observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c and c++",
        "mode": "compact" if compact else "reference",
        "control_client_exit": control,
        "baseline_symbols": before_placement,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: rep.name for p, rep in cover.items()},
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
