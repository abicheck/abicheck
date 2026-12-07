"""Replay GCC switch diagnostics alongside emitted providers and a frozen client."""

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
from abiforge.model.compiler_switch_warnings import (
    FALLTHROUGH,
    FALLTHROUGH_LEVELS,
    PROFILES,
    Profile,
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
from abiforge.run.compiler_observation_schedules import measure_schedule
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.single_factors import run

_DISPATCH = """\
enum Choice { RED, GREEN, BLUE };
#ifdef __cplusplus
typedef bool SwitchBool;
#else
typedef _Bool SwitchBool;
#endif

static int missing_case(enum Choice choice) {
    switch (choice) { case RED: return 1; case GREEN: return 2; }
    return 0;
}
static int missing_with_default(enum Choice choice) {
    switch (choice) { case RED: return 1; default: return 0; }
}
static int all_without_default(enum Choice choice) {
    switch (choice) { case RED: return 1; case GREEN: return 2; case BLUE: return 3; }
    return 0;
}
static int boolean_case(SwitchBool value) {
    switch (value) { case 0: return 0; case 1: return 1; case 2: return 2; default: return 3; }
}
static int narrow_case(signed char value) {
    switch (value) { case 0: return 0; case 1024: return 1; default: return 2; }
}
static int unreachable_before_label(int n) {
    int value = 0;
    switch (n) { value = 4; case 1: return value; default: return n; }
}
static int skipped_initializer(int value) {
#ifndef __cplusplus
    switch (value) { int marker = 9; case 1: marker = 5; return marker; default: return 0; }
#else
    return value == 1 ? 5 : 0;
#endif
}
static int unmarked_fallthrough(int n) {
    switch (n) {
    case 1: n = 4;
    case 2: return n + 1;
    default: return 0;
    }
}
static int explanatory_fallthrough(int n) {
    switch (n) {
    case 1: n = 4;
        /* Continue to shared handling. */
    case 2: return n + 1;
    default: return 0;
    }
}
static int mixed_case_fallthrough(int n) {
    switch (n) {
    case 1: n = 4;
        /* fAlL ThRoUgH */
    case 2: return n + 1;
    default: return 0;
    }
}
static int lowercase_fallthrough(int n) {
    switch (n) {
    case 1: n = 4;
        /* fall through */
    case 2: return n + 1;
    default: return 0;
    }
}
static int uppercase_fallthrough(int n) {
    switch (n) {
    case 1: n = 4;
        /* FALLTHROUGH */
    case 2: return n + 1;
    default: return 0;
    }
}
static int attributed_fallthrough(int n) {
    switch (n) {
    case 1: n = 4;
#ifdef __cplusplus
        [[fallthrough]];
#else
        __attribute__((fallthrough));
#endif
    case 2: return n + 1;
    default: return 0;
    }
}
static int duplicated_branches(int n) {
    if (n) return 3;
    else return 3;
}
static int duplicated_condition(int n) {
    if (n == 1) return 3;
    else if (n == 1) return 4;
    return 0;
}

#ifdef __cplusplus
extern "C"
#endif
int dispatch_score(int route, int value) {
    switch (route) {
    case 0: return missing_case((enum Choice)value);
    case 1: return missing_with_default((enum Choice)value);
    case 2: return all_without_default((enum Choice)value);
    case 3: return boolean_case(value != 0);
    case 4: return narrow_case((signed char)value);
    case 5: return unreachable_before_label(value);
    case 6: return skipped_initializer(value);
    case 7: return unmarked_fallthrough(value);
    case 8: return explanatory_fallthrough(value);
    case 9: return mixed_case_fallthrough(value);
    case 10: return lowercase_fallthrough(value);
    case 11: return uppercase_fallthrough(value);
    case 12: return attributed_fallthrough(value);
    case 13: return duplicated_branches(value);
    case 14: return duplicated_condition(value);
    default: return -1;
    }
}
"""
_PROBES = (
    # Each entry gives a route, an in-domain value and its expected result.
    (0, 2, 0),
    (1, 1, 0),
    (2, 2, 3),
    (3, 1, 1),
    (4, -5, 2),
    (5, 1, 0),
    (6, 1, 5),
    (7, 1, 5),
    (8, 1, 5),
    (9, 1, 5),
    (10, 1, 5),
    (11, 1, 5),
    (12, 1, 5),
    (12, 2, 3),
    (13, 0, 3),
    (14, 1, 3),
    (15, 1, -1),
)
_CLIENT = (
    """\
#include <stdio.h>
#include "packet.h"

int dispatch_score(int, int);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    static const int inputs[][2] = {
"""
    + "".join(f"        {{{route}, {value}}},\n" for route, value, _ in _PROBES)
    + """\
    };
    printf("%d", mode_score(&packet));
    for (unsigned i = 0; i < sizeof inputs / sizeof inputs[0]; ++i)
        printf(" %d", dispatch_score(inputs[i][0], inputs[i][1]));
    putchar('\\n');
    return 0;
}
"""
)
_DRIVER_LINE = re.compile(
    r"cc1plus: (?:(?:warning|error): .+|(?:all|some) warnings being treated as errors)"
)
_EXPORTS = {SYMBOL, "dispatch_score"}
_QUIET = ("-Wno-switch-bool", "-Wno-switch-outside-range", "-Wno-switch-unreachable")


def _compile(
    work: Path, cc: str, profile: Profile, obj: Path, *, swapped: bool
) -> dict[str, Any]:
    proc = run(
        [
            cc,
            "-m64",
            "-x",
            profile.language,
            *profile.flags,
            "-fdiagnostics-format=json",
            "-fPIC",
            "-gdwarf-5",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/switch-warnings",
            *(("-DREORDER_FIELDS",) if swapped else ()),
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
        check=False,
    )
    driver: list[str] = []
    lines = proc.stderr.splitlines()
    while lines and _DRIVER_LINE.fullmatch(lines[0]):
        driver.append(lines.pop(0))
    diagnostics: list[dict[str, Any]] = json.loads("\n".join(lines))
    errors = any(row["kind"] == "error" for row in diagnostics) or any(
        line.startswith("cc1plus: error:") for line in driver
    )
    if (
        proc.stdout
        or proc.returncode != int(errors)
        or obj.is_file() != (proc.returncode == 0)
        or any(row["kind"] not in ("error", "warning", "note") for row in diagnostics)
    ):
        raise ValueError(f"{profile.name}: unexpected switch compilation {proc}")
    return {
        "compile_exit": proc.returncode,
        "driver_diagnostics": driver,
        "diagnostics": diagnostics,
    }


def _link(
    cc: str, profile: Profile, obj: Path, *, swapped: bool
) -> tuple[Path, dict[str, Any]]:
    lib = obj.with_name(LIBRARY)
    linked = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj, "-o", lib],
        obj.parent,
    )
    imports = dynamic_symbols(lib, "--undefined-only")
    exports = dynamic_symbols(lib, "--defined-only")
    if linked.stdout or linked.stderr or imports or set(exports) != _EXPORTS:
        raise ValueError(
            f"{profile.name}: unexpected switch provider {linked}, {imports}, {exports}"
        )
    mode = MODES["-m64"]
    return lib, {
        "object": inspect_provider(
            obj, mode, "ET_REL", language=profile.language, swapped=swapped
        ),
        "library": inspect_provider(
            lib, mode, "ET_DYN", language=profile.language, swapped=swapped
        ),
    }


def _client(client: Path, library: Path, expected_layout: int) -> list[int]:
    result = subprocess.run(
        [client],
        cwd=library.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
    )
    expected = (expected_layout, *(expected for _, _, expected in _PROBES))
    if (
        result.returncode
        or result.stderr
        or result.stdout != " ".join(map(str, expected)) + "\n"
    ):
        raise ValueError(f"{library}: unexpected frozen switch results {result}")
    return [int(value) for value in result.stdout.split()]


def _compile_and_link(
    work: Path, cc: str, profile: Profile, directory: Path, *, swapped: bool
) -> Path:
    directory.mkdir()
    obj = directory / "provider.o"
    row = _compile(work, cc, profile, obj, swapped=swapped)
    if row["compile_exit"]:
        raise ValueError(f"{profile.name}: control refused compilation {row}")
    lib, _ = _link(cc, profile, obj, swapped=swapped)
    return lib


def _observe(
    work: Path,
    cc: str,
    client: Path,
    profile: Profile,
    comparisons: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    directory = work / "profiles" / profile.name
    left = directory / "original" / "provider.o"
    right = directory / "swapped" / "provider.o"
    left.parent.mkdir(parents=True)
    right.parent.mkdir()
    original = _compile(work, cc, profile, left, swapped=False)
    swapped = _compile(work, cc, profile, right, swapped=True)
    if original != swapped:
        raise ValueError(
            f"{profile.name}: diagnostic observations differ between layouts"
        )
    artifact: dict[str, Any] = {
        "compile_exit": original["compile_exit"],
        "providers": None,
        "client": None,
        "checker": None,
    }
    if original["compile_exit"] == 0:
        old, before = _link(cc, profile, left, swapped=False)
        new, after = _link(cc, profile, right, swapped=True)
        key = (before["library"]["sha256"], after["library"]["sha256"])
        if key not in comparisons:
            comparisons[key] = check_layout(old, new)
        artifact.update(
            providers={"original": before, "swapped": after},
            client={
                "original": _client(client, old, 24),
                "swapped": _client(client, new, 34),
            },
            checker=comparisons[key],
        )
    return {
        "flags": list(profile.flags),
        "observation": {**original, **artifact},
        "artifact_observation": artifact,
    }


def _controls(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    quiet = Profile("c", "-O2", _QUIET)
    enabled = Profile(
        "c", "-O2", ("-Wswitch-enum", "-Wswitch-default", f"{FALLTHROUGH}=5")
    )
    baseline = _compile_and_link(work, cc, quiet, work / "baseline", swapped=False)
    same = _compile_and_link(work, cc, enabled, work / "same", swapped=False)
    reordered = _compile_and_link(work, cc, enabled, work / "reordered", swapped=True)
    if baseline.read_bytes() != same.read_bytes():
        raise ValueError(
            "switch warning levels changed the equal-layout provider bytes"
        )
    client = work / "client"
    frozen = run(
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
            baseline,
            "-Wl,-z,now",
            "-Wl,--build-id=none",
            "-o",
            client,
        ],
        work,
    )
    if (
        frozen.stdout
        or frozen.stderr
        or not _EXPORTS <= dynamic_symbols(client, "--undefined-only").keys()
    ):
        raise ValueError(f"unexpected frozen client build {frozen}")
    first_invalid = max(FALLTHROUGH_LEVELS) + 1
    result = run(
        [cc, "-x", "c", f"{FALLTHROUGH}={first_invalid}", "-c", "-", "-o", "invalid.o"],
        work,
        "int witness;\n",
        check=False,
    )
    if (
        result.stdout
        or result.returncode != 1
        or (work / "invalid.o").exists()
        or f"argument to '{FALLTHROUGH}=' is not between 0 and {first_invalid - 1}"
        not in result.stderr
    ):
        raise ValueError(f"unexpected out-of-range result {result}")
    return client, {
        "frozen_client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
        "out_of_range": {"exit": result.returncode, "stderr": result.stderr},
        "public_comparisons": public_controls(
            work,
            (
                ("same_layout", baseline, same),
                ("reordered_layout", baseline, reordered),
            ),
        ),
    }


def replay(
    work: Path,
    cc: str = "g++",
    *,
    reference: dict[str, Any] | None = None,
    artifacts_only: bool = False,
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    prepare_fixture(work)
    provider = work / "provider.c"
    provider.write_text(provider.read_text() + _DISPATCH)
    (work / "client.c").write_text(_CLIENT)
    client, controls = _controls(work, cc)
    comparisons: dict[tuple[str, str], dict[str, Any]] = {}
    return measure_schedule(
        PROFILES,
        lambda profile: _observe(work, cc, client, profile, comparisons),
        compiler=compiler,
        target=target,
        controls=controls,
        reference=reference,
        artifacts_only=artifacts_only,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument(
        "--reference",
        type=Path,
        help="rebuild representatives from this complete report",
    )
    parser.add_argument(
        "--artifacts",
        action="store_true",
        help="preserve artifact and outcome observations",
    )
    args = parser.parse_args()
    if args.artifacts and args.reference is None:
        parser.error("--artifacts requires --reference")
    reference = json.loads(args.reference.read_text()) if args.reference else None
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp), args.cc, reference=reference, artifacts_only=args.artifacts
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
