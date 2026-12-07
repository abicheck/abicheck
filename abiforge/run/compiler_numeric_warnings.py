"""Replay ordered GCC numeric diagnostics, code emission and frozen ABI clients."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_multilib import MODES
from abiforge.model.compiler_numeric_warnings import (
    STRICT_LEVELS,
    Diagnostic,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import (
    LIBRARY,
    SYMBOL,
    check_layout,
    inspect_provider,
    prepare_fixture,
    shared_flags,
)
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.compiler_stack_options import (
    check_observation_cover,
    disassembled_functions,
)
from abiforge.run.single_factors import run

_ElfInspections = dict[tuple[bytes, bytes, str, bool, bool], dict[str, Any]]

_PROBES = """\
#ifdef __cplusplus
extern "C" {
#endif
double promote(float x, double y) { return x + y; }
float narrow(double x) { return x; }
int equal(double x, double y) { return x == y; }
unsigned int change_sign(int x) { return x; }
char arithmetic(char x, char y) { return x + y; }
short integer_narrow(int x) { return x; }
int constant_overflow(void) { return 2147483647 + 1; }
int strict_four(int x) { return (x * 10) / 5; }
int strict_five(int x, int y) { return x + 2 > y; }
#ifdef __cplusplus
}
#endif
"""
_CLIENT = """\
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include "packet.h"

double promote(float, double);
float narrow(double);
int equal(double, double);
unsigned int change_sign(int);
char arithmetic(char, char);
short integer_narrow(int);
int strict_four(int);
int strict_five(int, int);

static void on_trap(int signal_number) { _Exit(signal_number == SIGABRT ? 65 : 66); }

int main(int argc, char **argv) {
    if (argc == 2) {
        if (signal(SIGABRT, on_trap) == SIG_ERR)
            return 67;
        printf("%d\\n", strict_five(INT_MAX, 1));
        return 0;
    }
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %a %a %d %u %d %d %d %d\\n", mode_score(&packet),
        promote(0.5f, 2.), (double)narrow(2.5), equal(2.5, 2.5), change_sign(-1),
        arithmetic(3, 4), integer_narrow(200), strict_four(4), strict_five(3, 4));
    return 0;
}
"""
_DEFINITION = re.compile(r"^[\w ]+ (\w+)\([^)\n]*\) \{", re.MULTILINE)
_EXPORTS = {SYMBOL, *_DEFINITION.findall(_PROBES)}
_TRAP_HELPERS = {"__addvsi3", "__mulvsi3"}
_PROBES_USED = ("strict_four", "strict_five")
_CLIENT_VALUES = ("0x1.4p+1", "0x1.4p+1", "1", "4294967295", "7", "200", "8", "1")


def _command(cc: str, profile: Profile) -> list[str]:
    return [cc, "-m64", "-x", profile.language, *profile.flags]


def _prepare(work: Path) -> dict[int, str]:
    prepare_fixture(work)
    provider = work / "provider.c"
    text = provider.read_text() + "\n" + _PROBES
    provider.write_text(text)
    (work / "client.c").write_text(_CLIENT)
    return {
        number: found[1]
        for number, line in enumerate(text.splitlines(), 1)
        if (found := _DEFINITION.match(line)) and found[1] != SYMBOL
    }


def _diagnostics(stderr: str, source_lines: dict[int, str]) -> tuple[Diagnostic, ...]:
    diagnostics = []
    for item in json.loads(stderr):
        option = item.get("option", "")
        kind = item["kind"]
        prefix = "-Werror=" if kind == "error" else "-W"
        site = item["locations"][0]["caret"]
        if (
            kind not in ("warning", "error")
            or not option.startswith(prefix)
            or site["file"] != "provider.c"
            or site["line"] not in source_lines
        ):
            raise ValueError(f"unexpected numeric diagnostic {item}")
        diagnostics.append(
            (kind, option.removeprefix(prefix), source_lines[site["line"]])
        )
    return tuple(sorted(diagnostics))


def _built_elf(
    obj: Path,
    library: Path,
    profile: Profile,
    inspections: _ElfInspections,
    *,
    swapped: bool,
) -> dict[str, Any]:
    expects_traps = profile.arithmetic == "trap"
    # Each profile builds independently. Reuse the inspection when both
    # artifacts and the expectations used to validate them match exactly.
    key = (
        obj.read_bytes(),
        library.read_bytes(),
        profile.language,
        swapped,
        expects_traps,
    )
    if key in inspections:
        return inspections[key]
    mode = MODES["-m64"]
    imports = dynamic_symbols(library, "--undefined-only")
    exports = dynamic_symbols(library, "--defined-only")
    trap_helpers = {name.partition("@")[0] for name in imports}
    if set(exports) != _EXPORTS or trap_helpers != (
        _TRAP_HELPERS if expects_traps else set()
    ):
        raise ValueError(
            f"{profile.name}: unexpected numeric symbols {imports}, {exports}"
        )
    result = {
        "object": inspect_provider(
            obj, mode, "ET_REL", language=profile.language, swapped=swapped
        ),
        "library": inspect_provider(
            library, mode, "ET_DYN", language=profile.language, swapped=swapped
        ),
        "instructions": disassembled_functions(obj, _PROBES_USED),
        "trap_imports": sorted(imports),
    }
    inspections[key] = result
    return result


def _build(
    work: Path,
    cc: str,
    profile: Profile,
    source_lines: dict[int, str],
    output: Path,
    inspections: _ElfInspections,
    *,
    swapped: bool,
) -> tuple[Path, tuple[Diagnostic, ...], dict[str, Any] | None]:
    output.mkdir(parents=True)
    obj = output / "provider.o"
    lib = output / LIBRARY
    compiled = run(
        [
            *_command(cc, profile),
            "-fdiagnostics-format=json",
            "-fPIC",
            "-gdwarf-5",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/numeric-warnings",
            *(("-DREORDER_FIELDS",) if swapped else ()),
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
        check=False,
    )
    diagnostics = _diagnostics(compiled.stderr, source_lines)
    expected = profile.diagnostics
    rejected = any(kind == "error" for kind, _, _ in expected)
    if (
        diagnostics != expected
        or compiled.stdout
        or compiled.returncode != int(rejected)
        or obj.exists() == rejected
    ):
        raise ValueError(f"{profile.name}: expected {expected}, observed {diagnostics}")
    if rejected:
        return lib, diagnostics, None
    linked = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj, "-lgcc_s", "-o", lib],
        output,
    )
    if linked.stdout or linked.stderr:
        raise ValueError(f"{profile.name}: unexpected linker output {linked}")
    return lib, diagnostics, _built_elf(obj, lib, profile, inspections, swapped=swapped)


def _freeze(work: Path, cc: str, lib: Path) -> Path:
    client = work / "client"
    proc = run(
        [
            cc,
            "-m64",
            "-O2",
            "-x",
            "c",
            "-std=c11",
            "client.c",
            "-x",
            "none",
            lib,
            "-Wl,-z,now",
            "-Wl,--build-id=none",
            "-o",
            client,
        ],
        work,
    )
    imports = dynamic_symbols(client, "--undefined-only")
    if proc.stdout or proc.stderr or _EXPORTS - {"constant_overflow"} - imports.keys():
        raise ValueError(f"unexpected frozen client build {proc}, {imports}")
    return client


def _execute(client: Path, lib: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [client, *args],
        cwd=lib.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(lib.parent)},
    )


def _client(client: Path, lib: Path, profile: Profile, score: int) -> dict[str, Any]:
    proc = _execute(client, lib)
    values = tuple(proc.stdout.split())
    if proc.returncode or proc.stderr or values != (str(score), *_CLIENT_VALUES):
        raise ValueError(f"{lib}: unexpected numeric client result {proc}")
    boundary = None
    if profile.arithmetic in ("wrap", "trap"):
        probe = _execute(client, lib, "signed-boundary")
        expected = (0, "0\n") if profile.arithmetic == "wrap" else (65, "")
        if probe.stderr or (probe.returncode, probe.stdout) != expected:
            raise ValueError(f"{lib}: unexpected signed boundary result {probe}")
        boundary = {"exit": probe.returncode, "output": probe.stdout.strip()}
    return {"values": values, "signed_boundary": boundary}


def _observe(
    work: Path,
    cc: str,
    profile: Profile,
    source_lines: dict[int, str],
    client: Path,
    inspections: _ElfInspections,
    comparisons: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    directory = work / "profiles" / profile.name
    original, diagnostics, before = _build(
        work,
        cc,
        profile,
        source_lines,
        directory / "original",
        inspections,
        swapped=False,
    )
    replacement, _, after = _build(
        work,
        cc,
        profile,
        source_lines,
        directory / "swapped",
        inspections,
        swapped=True,
    )
    artifact: dict[str, Any] = {
        "compile_exit": int(before is None),
        "providers": None,
        "client": None,
        "checker": None,
    }
    if before is not None and after is not None:
        key = (before["library"]["sha256"], after["library"]["sha256"])
        if key not in comparisons:
            comparisons[key] = check_layout(original, replacement)
        artifact.update(
            providers={"original": before, "swapped": after},
            client={
                "original": _client(client, original, profile, 24),
                "swapped": _client(client, replacement, profile, 34),
            },
            checker=comparisons[key],
        )
    return {
        "flags": profile.flags,
        "observation": {"diagnostics": diagnostics, **artifact},
        "artifact_observation": artifact,
    }


def _controls(
    work: Path, cc: str, source_lines: dict[int, str], inspections: _ElfInspections
) -> tuple[Path, dict[str, Any]]:
    base = Profile()
    baseline, _, _ = _build(
        work, cc, base, source_lines, work / "baseline", inspections, swapped=False
    )
    quiet = Profile(warnings=("-Wno-overflow",))
    same, _, _ = _build(
        work, cc, quiet, source_lines, work / "quiet", inspections, swapped=False
    )
    reordered, _, _ = _build(
        work, cc, quiet, source_lines, work / "reordered", inspections, swapped=True
    )
    if baseline.read_bytes() != same.read_bytes():
        raise ValueError("disabling overflow diagnostics changed the same-layout ELF")
    invalid = run(
        [cc, "-x", "c", "-Wstrict-overflow=6", "-c", "-", "-o", "invalid.o"],
        work,
        "int witness;\n",
        check=False,
    )
    if (
        invalid.returncode != 1
        or invalid.stdout
        or (work / "invalid.o").exists()
        or "argument to '-Wstrict-overflow='" not in invalid.stderr
        or f"between {min(STRICT_LEVELS)} and {max(STRICT_LEVELS)}"
        not in invalid.stderr
    ):
        raise ValueError(f"unexpected strict overflow level control {invalid}")
    return _freeze(work, cc, baseline), {
        "out_of_range": {"exit": invalid.returncode, "diagnostic": invalid.stderr},
        "public_comparisons": public_controls(
            work,
            (
                ("quiet_equal_layout", baseline, same),
                ("quiet_reordered_layout", baseline, reordered),
            ),
        ),
    }


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    source_lines = _prepare(work)
    inspections: _ElfInspections = {}
    client, controls = _controls(work, cc, source_lines, inspections)
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    comparisons: dict[tuple[str, str], dict[str, Any]] = {}
    rows = {
        profile.name: _observe(
            work, cc, profile, source_lines, client, inspections, comparisons
        )
        for profile in profiles
    }
    if not artifacts_only:
        check_observation_cover(rows, joint, "observation")
    check_observation_cover(rows, artifacts, "artifact_observation")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {
            **controls,
            "client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in joint.items()},
            "minimum_replacements": len(set(joint.values())),
            "artifact_profile_to_representative": {
                p.name: r.name for p, r in artifacts.items()
            },
            "minimum_artifact_replacements": len(set(artifacts.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--artifacts", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp), args.cc, compact=args.compact, artifacts_only=args.artifacts
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
