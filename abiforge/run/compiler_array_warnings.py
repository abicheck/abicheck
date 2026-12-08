"""Replay GCC array diagnostics, bounded arrays, and stack allocation thresholds."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_array_warnings import (
    LEVEL_OPTIONS,
    PROFILES,
    SIZE_OPTIONS,
    Profile,
)
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import SYMBOL, check_layout, prepare_fixture
from abiforge.run.compiler_observation_schedules import measure_schedule
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.compiler_warning_fixtures import (
    compile_warning_source,
    link_warning_provider,
)
from abiforge.run.single_factors import run

# These diagnostic witnesses are compiled only. The executable provider
# uses a separate source file with checked bounds and a small allocation.
_PROBE = """\
#include <stddef.h>
#include <string.h>
extern void consume(void *);

size_t sizeof_argument(int items[8]) { return sizeof items; }
size_t pointer_division(int *items) { return sizeof items / sizeof items[0]; }
size_t array_division(void) { int items[8]; return sizeof items / sizeof(short); }
void pointer_memaccess(int *dest, const int *source) { memcpy(dest, source, sizeof source); }
int compare_arrays(int left, int right) {
    int first[2] = {left, 0};
    int second[2] = {right, 0};
    return first == second;
}
#ifndef __cplusplus
void static_extent(int items[static 5]);
void static_extent(int *items) { consume(items); }
void vla_extent(int length, int items[length]);
void vla_extent(int length, int *items) { if (length > 0) consume(items); }
#endif
void array_extent(int items[8]);
void array_extent(int items[4]) { consume(items); }

extern int fixed_items[3];
struct Interior { int no_elements[0]; int tail; };
int index_case(void) { return fixed_items[4]; }
int zero_length_case(struct Interior *value) { return value->no_elements[1]; }

int intermediate_position(unsigned offset) {
    if (offset < 1 || offset > 2)
        return 0;
    const char *first = "yz";
    const char *second = first + offset;
    const char *third = second + offset;
    const char *fourth = third + offset;
    const char *last = fourth + offset;
    return last[-3];
}
void bounded_vla(unsigned count) {
    if (0 < count && count <= 120) {
        char items[count];
        consume(items);
    }
}
void unit_vla(unsigned count) {
    if (0 < count && count <= 1010) {
        char items[count];
        consume(items);
    }
}
void fixed_alloca(void) { consume(__builtin_alloca(128)); }
void unit_alloca(void) { consume(__builtin_alloca(1010)); }
void bounded_alloca(unsigned count) {
    if (0 < count && count <= 120)
        consume(__builtin_alloca(count));
}
"""
_ARRAY_PROVIDER = """\
#ifdef __cplusplus
extern "C"
#endif
int array_score(unsigned count) {
    if (count == 0 || count > 4)
        return -1;
    volatile unsigned char values[count];
    for (unsigned i = 0; i < count; ++i)
        values[i] = (unsigned char)(2 + 3 * i);
    return values[0] + values[count - 1];
}
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"

int array_score(unsigned);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %d %d %d %d\\n", mode_score(&packet),
           array_score(0), array_score(1), array_score(4), array_score(5));
    return 0;
}
"""
_EXPORTS = {SYMBOL, "array_score"}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _compile(
    work: Path,
    cc: str,
    profile: Profile,
    obj: Path,
    *,
    source: str = "provider.c",
    swapped: bool = False,
) -> dict[str, Any]:
    return compile_warning_source(
        work, cc, profile, obj, fixture="array-warnings", source=source, swapped=swapped
    )


def _provider(
    work: Path, cc: str, profile: Profile, directory: Path, *, swapped: bool
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    directory.mkdir()
    obj = directory / "provider.o"
    compiled = _compile(work, cc, profile, obj, swapped=swapped)
    if compiled["compile_exit"]:
        raise ValueError(
            f"{profile.name}: unexpected bounded-provider rejection {compiled}"
        )
    library, artifact = link_warning_provider(
        cc, profile, obj, _EXPORTS, swapped=swapped
    )
    return library, artifact, compiled


def _client(client: Path, library: Path, layout: int) -> list[int]:
    result = subprocess.run(
        [client],
        cwd=library.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
    )
    if result.returncode or result.stderr or result.stdout != f"{layout} -1 4 13 -1\n":
        raise ValueError(f"{library}: unexpected bounded-array results {result}")
    return [int(value) for value in result.stdout.split()]


def _observe(
    work: Path,
    cc: str,
    client: Path,
    profile: Profile,
    comparisons: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    directory = work / "profiles" / profile.name
    directory.mkdir(parents=True)
    obj = directory / "array.o"
    probe = _compile(work, cc, profile, obj, source="array.c")
    artifact: dict[str, Any] = {
        "compile_exit": probe["compile_exit"],
        "probe_object_sha256": None,
        "providers": None,
        "client": None,
        "checker": None,
    }
    provider_diagnostics = None
    if probe["compile_exit"] == 0:
        old, before, left = _provider(
            work, cc, profile, directory / "original", swapped=False
        )
        new, after, right = _provider(
            work, cc, profile, directory / "swapped", swapped=True
        )
        if left != right:
            raise ValueError(
                f"{profile.name}: provider diagnostics differ between layouts"
            )
        provider_diagnostics = left
        key = (before["library"]["sha256"], after["library"]["sha256"])
        if key not in comparisons:
            comparisons[key] = check_layout(old, new)
        artifact.update(
            probe_object_sha256=_digest(obj),
            providers={"original": before, "swapped": after},
            client={
                "original": _client(client, old, 24),
                "swapped": _client(client, new, 34),
            },
            checker=comparisons[key],
        )
    return {
        "flags": list(profile.flags),
        "observation": {
            "probe": probe,
            "provider_diagnostics": provider_diagnostics,
            **artifact,
        },
        "artifact_observation": artifact,
    }


def _controls(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    quiet = Profile("c", "-O2", ())
    enabled = Profile("c", "-O2", ("-Warray-bounds=2", "-Wvla", "-Wvla-larger-than=0"))
    baseline, _, _ = _provider(work, cc, quiet, work / "baseline", swapped=False)
    same, _, active = _provider(work, cc, enabled, work / "same", swapped=False)
    reordered, _, _ = _provider(work, cc, enabled, work / "reordered", swapped=True)
    if baseline.read_bytes() != same.read_bytes():
        raise ValueError("array warning flags changed the equal-layout provider bytes")
    if not any(row.get("option") == "-Wvla" for row in active["diagnostics"]):
        raise ValueError("the bounded VLA control did not produce a VLA diagnostic")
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

    rejected = {}
    controls = (
        *((f"{flag}=3", "is not between 0 and 2") for flag in LEVEL_OPTIONS),
        *(
            (f"{flag}=1k", "non-negative integer optionally followed by a size unit")
            for flag in SIZE_OPTIONS
        ),
    )
    for flag, message in controls:
        result = run(
            [cc, "-x", "c", flag, "-c", "-", "-o", "invalid.o"],
            work,
            "int witness;\n",
            check=False,
        )
        if (
            result.stdout
            or result.returncode != 1
            or (work / "invalid.o").exists()
            or message not in result.stderr
        ):
            raise ValueError(
                f"{flag}: unexpected invalid-size or invalid-level result {result}"
            )
        rejected[flag] = {"exit": result.returncode, "stderr": result.stderr}
    units = {}
    for option in SIZE_OPTIONS:
        for spelling, expected in (("1kB", 1000), ("1KB", 1024), ("1KiB", 1024)):
            flag = f"{option}={spelling}"
            result = run([cc, "-Q", "--help=warnings", flag], work)
            values = [
                line.split(maxsplit=1)[1]
                for line in result.stdout.splitlines()
                if line.strip().startswith(f"{option}=<number>")
            ]
            if result.stderr or values != [f"{expected} bytes"]:
                raise ValueError(
                    f"{flag}: unexpected GCC threshold {values}, {result.stderr}"
                )
            units[flag] = expected
    return client, {
        "frozen_client_sha256": _digest(client),
        "invalid_options": rejected,
        "threshold_units_in_bytes": units,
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
    sample: tuple[Profile, ...] | None = None,
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    prepare_fixture(work)
    provider = work / "provider.c"
    provider.write_text(provider.read_text() + _ARRAY_PROVIDER)
    (work / "array.c").write_text(_PROBE)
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
        sample=sample,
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
