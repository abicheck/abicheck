"""Replay GCC LTO reports, type mismatch attribution and diagnostic policy."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_lto_diagnostics import (
    ODR_MERGING,
    ODR_ORDERS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_lto import compile_translation_unit, link_warnings
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "liblto_diag.so"
_EXPORTS = {"dep_probe", "read_hidden_slot"}
_HIDDEN = "hidden_slot"
_OWNER = """\
extern "C" {
__attribute__((visibility("hidden"), used)) unsigned long hidden_slot = 91;
int dep_probe(int value) { return value + 3; }
}
"""
_USE = """\
extern "C" __attribute__((visibility("hidden"))) SLOT_TYPE hidden_slot;
extern "C" unsigned long read_hidden_slot() { return hidden_slot; }
"""
_CLIENT = """\
extern "C" int dep_probe(int);
int main() { return dep_probe(41); }
"""
_PRIMARY = re.compile(
    r"^.*\buse\.cpp:(\d+):(\d+): (warning|error): "
    r"type of '(\w+)' does not match original declaration \[(.*?)\]$",
    re.MULTILINE,
)
_TYPE_NOTE = re.compile(
    r"^.*\bowner\.cpp:\d+:\d+: note: type '([^']+)' should match type '([^']+)'$",
    re.MULTILINE,
)
_DECLARATION_NOTE = re.compile(
    r"^.*\bowner\.cpp:\d+:\d+: note: '(\w+)' was previously declared here$",
    re.MULTILINE,
)
_REPORT_LINE = re.compile(
    r"^(?:WPA statistics|LTRANS statistics|\[WPA\] .*|\[LTRANS\] .*)$"
)
_LINK_FAILURES = (
    r"lto-wrapper: fatal error: .* returned 1 exit status",
    r".*ld: error: lto-wrapper failed",
    r"collect2: error: ld returned 1 exit status",
)


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _check_ignored_switch(cc: str, work: Path) -> list[dict[str, Any]]:
    results = []
    ignored = re.compile(rf"^\s+{ODR_MERGING}\s+\[ignored\]$")
    for order in ODR_ORDERS:
        proc = run([cc, "-Q", "--help=common", "-flto", *order], work)
        lines = [
            line.strip() for line in proc.stdout.splitlines() if ignored.fullmatch(line)
        ]
        if len(lines) != 1 or proc.stderr:
            raise ValueError(
                f"{order}: GCC did not report the ODR merging switch as ignored"
            )
        results.append({"flags": order, "status": "[ignored]"})
    return results


def _compile(work: Path, cc: str) -> dict[bool, tuple[Path, Path]]:
    directory = work / "objects"
    directory.mkdir(parents=True)
    owner = directory / "owner.o"
    compile_translation_unit(cc, "owner", _OWNER, owner, ("-flto",))
    objects = {}
    for mismatch, type_name in ((False, "unsigned long"), (True, "unsigned char")):
        obj = directory / ("mismatch.o" if mismatch else "matching.o")
        compile_translation_unit(
            cc, "use", _USE.replace("SLOT_TYPE", type_name), obj, ("-flto",)
        )
        objects[mismatch] = (owner, obj)
    if objects[False][1].read_bytes() == objects[True][1].read_bytes():
        raise ValueError(
            "matching and mismatched declarations produced identical objects"
        )
    return objects


def _reports(stderr: str, profile: Profile) -> dict[str, Any]:
    lines = [line for line in stderr.splitlines() if _REPORT_LINE.fullmatch(line)]
    headings = [
        line.removesuffix(" statistics")
        for line in lines
        if line.endswith(" statistics")
    ]
    expected = [phase for phase in profile.report_phases for _ in range(2)]
    wpa_files = [
        int(value)
        for value in re.findall(r"(?m)^\[WPA\] # of output files: (\d+)$", stderr)
    ]
    ltrans_files = [
        int(value)
        for value in re.findall(r"(?m)^\[LTRANS\] # of input files: (\d+)$", stderr)
    ]
    if (
        headings != expected
        or wpa_files != ([0, 1] if "WPA" in expected else [])
        or ltrans_files != ([1, 1] if "LTRANS" in expected else [])
    ):
        raise ValueError(
            f"{profile.name}: unexpected LTO reports: {headings}, {wpa_files}, {ltrans_files}"
        )
    sizes = [
        int(value)
        for value in re.findall(
            r"(?m)^\[LTRANS\] Size of mmap'd section decls: (\d+) bytes$", stderr
        )
    ]
    if len(sizes) != len(ltrans_files):
        raise ValueError(
            f"{profile.name}: unexpected LTRANS declaration sizes: {sizes}"
        )
    return {
        "headings": headings,
        "wpa_output_files": wpa_files,
        "ltrans_input_files": ltrans_files,
        "statistics_sha256": _digest("\n".join(lines).encode()),
        "ltrans_decl_bytes": sizes,
    }


def _diagnostics(stderr: str, profile: Profile) -> dict[str, Any]:
    warnings, banners = link_warnings(stderr)
    messages = list(_PRIMARY.finditer(stderr))
    notes = _TYPE_NOTE.findall(stderr)
    declarations = _DECLARATION_NOTE.findall(stderr)
    rejected = profile.severity == "error"
    expected_failures = (
        [
            line
            for pattern in _LINK_FAILURES
            for line in warnings
            if re.fullmatch(pattern, line)
        ]
        if rejected
        else []
    )
    if rejected and len(expected_failures) != len(_LINK_FAILURES):
        raise ValueError(
            f"{profile.name}: missing diagnostic from LTO link failure: {warnings}"
        )
    if sorted(warnings) != sorted([m.group() for m in messages] + expected_failures):
        raise ValueError(f"{profile.name}: unexpected GCC diagnostics {warnings}")
    result: dict[str, Any] = {
        "severity": profile.severity,
        "toolchain_banner_warnings": banners,
    }
    if profile.severity == "quiet":
        if messages or notes or declarations:
            raise ValueError(f"{profile.name}: unexpected type mismatch diagnostic")
        return result
    if (
        len(messages) != 1
        or notes != [("long unsigned int", "unsigned char")]
        or declarations != [_HIDDEN]
    ):
        raise ValueError(
            f"{profile.name}: missing or unexpected diagnostic for {_HIDDEN}: {stderr}"
        )
    match = messages[0]
    number, column, severity, symbol, option = match.groups()
    expected_option = "-Werror=lto-type-mismatch" if rejected else "-Wlto-type-mismatch"
    if (severity, symbol, option) != (profile.severity, _HIDDEN, expected_option):
        raise ValueError(
            f"{profile.name}: unexpected mismatch attribution {match.group()}"
        )
    return {
        **result,
        "symbol": symbol,
        "diagnostic_option": option,
        "use_location": ["use.cpp", int(number), int(column)],
        "declared_types": notes[0],
    }


def _link(
    work: Path, cc: str, objects: tuple[Path, Path], profile: Profile
) -> tuple[Path | None, dict[str, Any]]:
    work.mkdir(parents=True)
    library = work / _LIBRARY
    # The linker working directory contributes to serialized LTRANS data.
    proc = run(
        [
            cc,
            "-O2",
            "-shared",
            "-flto",
            *profile.flags,
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            *objects,
            "-o",
            library,
        ],
        Path("/"),
        check=False,
    )
    rejected = profile.severity == "error"
    if proc.stdout or proc.returncode != int(rejected) or library.is_file() == rejected:
        raise ValueError(f"{profile.name}: unexpected link result {proc}")
    result = {
        "exit": proc.returncode,
        "reports": _reports(proc.stderr, profile),
        "diagnostics": _diagnostics(proc.stderr, profile),
    }
    if rejected:
        return None, result
    exports = dynamic_symbols(library, "--defined-only")
    if exports.keys() != _EXPORTS or any(
        fields[0] != "T" for fields in exports.values()
    ):
        raise ValueError(f"{library}: unexpected exports {exports}")
    return (
        library,
        {
            **result,
            "sha256": _digest(library.read_bytes()),
            "exports": sorted(exports),
        },
    )


def _freeze(
    work: Path, cc: str, objects: tuple[Path, Path]
) -> tuple[Path, AbiSnapshot, int]:
    library, _ = _link(work / "baseline", cc, objects, Profile(False, (), (), (), ()))
    assert library is not None
    client = work / "client"
    run([cc, "-x", "c++", "-", "-x", "none", library, "-o", client], work, _CLIENT)
    imports = dynamic_symbols(client, "--undefined-only")
    if "dep_probe" not in imports or "read_hidden_slot" in imports:
        raise ValueError("the frozen client must import only the independent probe")
    return (
        client,
        binary_snapshot(library, "old"),
        run_exit_client(client, library.parent, 44),
    )


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    objects = _compile(work, cc)
    ignored_switch = _check_ignored_switch(cc, work)
    client, previous, control = _freeze(work, cc, objects[False])
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    profiles = selected if compact else cover
    rows = {}
    for profile in profiles:
        directory = work / "links" / profile.name
        library, linked = _link(directory, cc, objects[profile.mismatch], profile)
        if library is not None:
            verdict = CHECKER.judge(previous, binary_snapshot(library, "new"))
            if verdict.verdict != "NO_CHANGE" or verdict.findings:
                raise ValueError(f"{profile.name}: unexpected ABI result {verdict}")
            linked.update(
                client_exit=run_exit_client(client, directory, 44),
                checker_verdict=verdict.verdict,
                checker_findings=[],
            )
        rows[profile.name] = {"flags": profile.flags, "observation": linked}
    for profile in profiles:
        rep = cover[profile]
        if rows[profile.name]["observation"] != rows[rep.name]["observation"]:
            raise ValueError(
                f"{profile.name}: LTO diagnostic observation differs from {rep.name}"
            )
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError(
            "two LTO diagnostic representatives produce identical observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "mode": "compact" if compact else "reference",
        "control_client_exit": control,
        "odr_help_status": ignored_switch,
        "objects": {
            path.name: _digest(path.read_bytes())
            for inputs in objects.values()
            for path in inputs
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                profile.name: rep.name for profile, rep in cover.items()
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
