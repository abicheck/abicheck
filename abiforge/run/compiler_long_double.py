"""Prove GCC x86-64 long-double formats with DWARF, machine code and an old client."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_long_double import (
    FORMATS,
    REJECTED_STORAGE,
    Format,
    Profile,
    minimum_cover,
    profile_name,
    selected_format,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "liblong_double.so"
_REJECTION = f"'{REJECTED_STORAGE}' is not compatible with this target"
_MACROS = ("__SIZEOF_LONG_DOUBLE__", "__LDBL_MANT_DIG__", "__LDBL_MAX_EXP__")
_DECLARATIONS = """struct Payload { char before; long double value; char after; };
extern "C" long double ld_echo(long double);
extern "C" int payload_size(const Payload*);
extern "C" int release_id();
extern "C" void ld_report(int*);
static void local_contract(int* v) {
    v[0] = sizeof(long double);
    v[1] = alignof(long double);
    v[2] = __LDBL_MANT_DIG__;
    v[3] = __LDBL_MAX_EXP__;
    v[4] = sizeof(Payload);
    v[5] = __builtin_offsetof(Payload, value);
    v[6] = __builtin_offsetof(Payload, after);
}
"""
_PROVIDER = (
    _DECLARATIONS
    + """long double ld_echo(long double value) { return value; }
int payload_size(const Payload*) { return sizeof(Payload); }
int release_id() { return RELEASE_ID; }
void ld_report(int* values) { local_contract(values); }
"""
)
_CLIENT = (
    _DECLARATIONS
    + """#include <cstdio>
int main() {
    int old[7], actual[7];
    local_contract(old);
    ld_report(actual);
    std::printf("%d %d\\n", release_id(), payload_size(nullptr));
    bool matches = true;
    for (int i = 0; i != 7; ++i) {
        std::printf("%d %d\\n", old[i], actual[i]);
        matches &= old[i] == actual[i];
    }
    if (!matches) return 2;
    bool echoed = ld_echo(1.25L) == 1.25L;
    std::printf("echo %d\\n", echoed);
    return !echoed;
}
"""
)
_EXPORTS = {"ld_echo", "ld_report", "payload_size", "release_id"}


def _macros(
    cc: str, directory: Path, profile: Profile, mode: Format | None
) -> dict[str, Any]:
    proc = run(
        [cc, *profile, "-x", "c++", "-E", "-dM", "-"], directory, "", check=False
    )
    if mode is None:
        if proc.returncode != 1 or _REJECTION not in proc.stderr or proc.stdout:
            raise ValueError(
                f"{profile_name(profile)}: unexpected preprocessing rejection: {proc}"
            )
        return {"exit": proc.returncode, "diagnostic": _REJECTION}
    macros = {
        name: int(" ".join(values))
        for _, name, *values in map(str.split, proc.stdout.splitlines())
        if name in _MACROS
    }
    expected = dict(
        zip(_MACROS, (mode.size, mode.mantissa, mode.max_exponent), strict=True)
    )
    if proc.returncode or proc.stderr or macros != expected:
        raise ValueError(
            f"{profile_name(profile)}: expected macros {expected}, got {macros}, {proc.stderr}"
        )
    return {"exit": proc.returncode, "macros": macros}


def _build(
    directory: Path, cc: str, profile: Profile, release: int, *, accepted: bool
) -> Path | None:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    proc = run(
        [
            cc,
            "-std=c++17",
            "-g",
            "-O0",
            *profile,
            "-shared",
            "-fPIC",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        directory,
        _PROVIDER.replace("RELEASE_ID", str(release)),
        check=False,
    )
    if (
        proc.returncode != int(not accepted)
        or library.is_file() != accepted
        or proc.stdout
    ):
        raise ValueError(f"{profile_name(profile)}: unexpected build result: {proc}")
    if not accepted:
        if _REJECTION not in proc.stderr:
            raise ValueError(
                f"{profile_name(profile)}: expected the target rejection: {proc.stderr}"
            )
        return None
    exports = dynamic_symbols(library, "--defined-only")
    if (
        proc.stderr
        or exports.keys() != _EXPORTS
        or any(fields[0] != "T" for fields in exports.values())
    ):
        raise ValueError(
            f"{profile_name(profile)}: unexpected exports or diagnostics: {exports}, {proc.stderr}"
        )
    return library


def _dwarf(library: Path, mode: Format) -> dict[str, Any]:
    with library.open("rb") as stream:
        dwarf = ELFFile(stream).get_dwarf_info()
        types = {
            (die.tag, die.attributes["DW_AT_name"].value): die
            for unit in dwarf.iter_CUs()
            for die in unit.iter_DIEs()
            if die.tag in ("DW_TAG_base_type", "DW_TAG_structure_type")
            and "DW_AT_name" in die.attributes
        }
        base = types["DW_TAG_base_type", b"long double"].attributes
        record = types["DW_TAG_structure_type", b"Payload"]
        observed = {
            "long_double_size": base["DW_AT_byte_size"].value,
            "long_double_encoding": base["DW_AT_encoding"].value,
            "payload_size": record.attributes["DW_AT_byte_size"].value,
            "payload_offsets": {
                child.attributes["DW_AT_name"].value.decode(): child.attributes[
                    "DW_AT_data_member_location"
                ].value
                for child in record.iter_children()
                if child.tag == "DW_TAG_member"
            },
        }
    expected = {
        "long_double_size": mode.size,
        "long_double_encoding": 4,
        "payload_size": 3 * mode.size,
        "payload_offsets": {"before": 0, "value": mode.size, "after": 2 * mode.size},
    }
    if observed != expected:
        raise ValueError(f"{library}: expected DWARF {expected}, got {observed}")
    return observed


def _echo_moves(library: Path, mode: Format) -> list[str]:
    output = run(
        ["objdump", "-d", "--no-show-raw-insn", "--disassemble=ld_echo", library],
        library.parent,
    ).stdout
    moves = []
    for line in output.splitlines():
        _, _, instruction = line.partition(":")
        if "%xmm0" in instruction or "fldt" in instruction:
            moves.append(" ".join(instruction.split()))
    if tuple(moves) != mode.echo_moves:
        raise ValueError(f"{library}: unexpected ld_echo instructions: {moves}")
    return moves


def _run_client(
    client: Path, library: Path, mode: Format, release: int
) -> dict[str, Any]:
    proc = run(
        ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={library.parent}", client],
        library.parent,
        check=False,
    )
    old, new = FORMATS[80].layout(), mode.layout()
    matches = old == new
    expected = [
        f"{release} {new[4]}",
        *(f"{a} {b}" for a, b in zip(old, new, strict=True)),
    ]
    if matches:
        expected.append("echo 1")
    if (
        proc.returncode != (0 if matches else 2)
        or proc.stdout.splitlines() != expected
        or proc.stderr
    ):
        raise ValueError(f"{library}: unexpected old client result: {proc}")
    return {
        "exit": proc.returncode,
        "original_contract": old,
        "provider_contract": new,
        "matched_echo": True if matches else None,
    }


def _strip(library: Path) -> Path:
    stripped = library.with_name("stripped.so")
    run(["strip", "--strip-all", "-o", stripped, library], library.parent)
    return stripped


def _checker(library: Path, previous: AbiSnapshot) -> dict[str, Any]:
    judgement = CHECKER.judge(previous, binary_snapshot(library, "new"))
    return {
        "verdict": judgement.verdict,
        "findings": [asdict(finding) for finding in judgement.findings],
    }


def _observe_provider(
    library: Path,
    stripped: Path,
    client: Path,
    before: AbiSnapshot,
    before_stripped: AbiSnapshot,
    fmt: int,
) -> dict[str, Any]:
    mode = FORMATS[fmt]
    dwarf = _dwarf(library, mode)
    moves = _echo_moves(library, mode)
    execution = _run_client(client, library, mode, 73)
    typed, plain = _checker(library, before), _checker(stripped, before_stripped)
    width_break = any(
        f["kind"] == "LONG_DOUBLE_ABI_CHANGED" and f["symbol"] == "ld_echo"
        for f in typed["findings"]
    )
    if (
        plain != {"verdict": "NO_CHANGE", "findings": []}
        or (fmt == 64 and (typed["verdict"] != "BREAKING" or not width_break))
        or (fmt == 80 and typed != {"verdict": "NO_CHANGE", "findings": []})
    ):
        raise ValueError(f"{library}: unexpected checker results: {typed}, {plain}")
    # The observed checker may distinguish the equal-sized formats as its
    # evidence improves. Their actual format and call locations are checked above.
    return {
        "stripped_sha256": hashlib.sha256(stripped.read_bytes()).hexdigest(),
        "dwarf": dwarf,
        "echo_moves": moves,
        "client": execution,
        "typed_checker": typed,
        "stripped_checker": plain,
    }


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    baseline = _build(work / "baseline", cc, (), 17, accepted=True)
    assert baseline is not None
    client = baseline.with_name("client")
    run(
        [cc, "-std=c++17", "-x", "c++", "-", "-x", "none", baseline, "-o", client],
        baseline.parent,
        _CLIENT,
    )
    if {"ld_echo", "ld_report", "payload_size", "release_id"} - dynamic_symbols(
        client, "--undefined-only"
    ).keys():
        raise ValueError("the frozen client is missing a fixture import")
    control = _run_client(client, baseline, FORMATS[80], 17)
    before = binary_snapshot(baseline, "old")
    before_stripped = binary_snapshot(_strip(baseline), "old")
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    images: dict[int, bytes] = {}
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        name = profile_name(profile)
        fmt = selected_format(profile)
        preprocessed = _macros(cc, work, profile, None if fmt is None else FORMATS[fmt])
        library = _build(work / name, cc, profile, 73, accepted=fmt is not None)
        observation: dict[str, Any] = {
            "preprocess": preprocessed,
            "build_exit": int(library is None),
        }
        if fmt is not None and library is not None:
            stripped = _strip(library)
            image = stripped.read_bytes()
            if images.setdefault(fmt, image) != image:
                raise ValueError(
                    f"{name}: stripped ELF bytes differ within the selected format"
                )
            observation["abi"] = _observe_provider(
                library, stripped, client, before, before_stripped, fmt
            )
        rows[name] = {"flags": profile, "observation": observation}
    for profile in selected if compact else cover:
        name, representative = profile_name(profile), profile_name(cover[profile])
        if rows[name]["observation"] != rows[representative]["observation"]:
            raise ValueError(f"{name}: observation differs from {representative}")
    if len(
        {
            json.dumps(rows[profile_name(p)]["observation"], sort_keys=True)
            for p in selected
        }
    ) != len(selected):
        raise ValueError(
            "two long-double representatives produce identical observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control": control,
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
