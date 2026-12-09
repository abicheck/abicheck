"""Replay GCC format diagnostics and certify schedules from complete native observations."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_format_warnings import LEVEL_OPTIONS, PROFILES, Profile
from abiforge.model.compiler_multilib import MODES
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
from abiforge.run.compiler_warning_fixtures import WARNING_FIXTURE_FLAGS
from abiforge.run.single_factors import run

# The declarations and calls are compile-only witnesses. The provider and
# frozen client use a separate translation unit with a bounded formatter.
_PROBE = r"""\
#include <stdarg.h>
#include <stdio.h>
#include <time.h>

extern int format_sink(const char *, ...) __attribute__((format(printf, 1, 2)));
extern void diagnostic_sink(const char *, ...) __attribute__((format(gcc_diag, 1, 2)));
int mismatch(void) { return format_sink("%d", "text"); }
int extra(void) { return format_sink("%d", 1, 2); }
int empty(void) { return format_sink(""); }
int embedded_nul(void) { return format_sink("%s\0more", "sample"); }
int signedness(unsigned value) { return format_sink("%d", value); }
int year(char *out, const struct tm *sample) { return (int)strftime(out, 32, "%y", sample); }
int formatted_argument(const char *format, int n) { return format_sink(format, n); }
int no_arguments(const char *format) { return format_sink(format); }
void format_diag(void) { diagnostic_sink("A diagnostic sentence.  lower case continuation"); }
int passthrough(char *buf, unsigned long size, const char *format, va_list values) {
    return vsnprintf(buf, size, format, values);
}
int checked_width(void) {
    char buffer[32];
    return __builtin___sprintf_chk(buffer, 1, 4, "%6d", 1);
}
int checked_range(int value) {
    char buffer[32];
    return __builtin___sprintf_chk(buffer, 1, 8, "%d", value);
}
int bounded_width(void) {
    char buffer[4];
    return snprintf(buffer, sizeof buffer, "%s", "sample");
}
int bounded_range(int value) {
    char buffer[8];
    return snprintf(buffer, sizeof buffer, "%d", value);
}
""".removeprefix("\\\n")
_FORMATTER = """\
#include <stdio.h>
#ifdef __cplusplus
extern "C"
#endif
int format_score(int number) {
    char buffer[32];
    int count = snprintf(buffer, sizeof buffer, "value %d", number);
    return count < 0 ? count : count + (unsigned char)buffer[0];
}
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"

int format_score(int);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %d\\n", mode_score(&packet), format_score(13));
    return 0;
}
"""
_EXPORTS = {SYMBOL, "format_score"}
# Some GCC builds inject format warnings through driver specs. The empty
# expansion lets GCC resolve the supplied bundles and selectors on their own.
_SPECS = "*distro_defaults:\n%{Wformat:}\n\n"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _compile(
    work: Path,
    cc: str,
    profile: Profile,
    source: str,
    obj: Path,
    *,
    swapped: bool = False,
) -> tuple[int, list[dict[str, Any]]]:
    proc = run(
        [
            cc,
            "-m64",
            "-x",
            profile.language,
            "-specs=warning-baseline.specs",
            *WARNING_FIXTURE_FLAGS,
            *profile.flags,
            "-fdiagnostics-format=json",
            "-fPIC",
            "-gdwarf-5",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/format-warnings",
            *(("-DREORDER_FIELDS",) if swapped else ()),
            "-c",
            source,
            "-o",
            obj,
        ],
        work,
        check=False,
    )
    diagnostics: list[dict[str, Any]] = json.loads(proc.stderr)
    if (
        proc.stdout
        or proc.returncode not in (0, 1)
        or obj.is_file() != (proc.returncode == 0)
        or proc.returncode != int(any(row["kind"] == "error" for row in diagnostics))
        or any(row["kind"] not in ("error", "warning", "note") for row in diagnostics)
    ):
        raise ValueError(f"{profile.name}: unexpected {source} compilation {proc}")
    return proc.returncode, diagnostics


def _provider(
    work: Path,
    cc: str,
    profile: Profile,
    directory: Path,
    invocation_diagnostics: list[dict[str, Any]],
    *,
    swapped: bool,
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir()
    obj = directory / "provider.o"
    code, diagnostics = _compile(work, cc, profile, "provider.c", obj, swapped=swapped)
    if code or diagnostics != invocation_diagnostics:
        raise ValueError(
            f"{profile.name}: unexpected safe-provider diagnostics {diagnostics}"
        )
    lib = directory / LIBRARY
    link = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj, "-lc", "-o", lib],
        directory,
    )
    imports = dynamic_symbols(lib, "--undefined-only")
    exports = dynamic_symbols(lib, "--defined-only")
    if (
        link.stdout
        or link.stderr
        or set(exports) != _EXPORTS
        or {symbol.partition("@")[0] for symbol in imports} != {"snprintf"}
    ):
        raise ValueError(
            f"{profile.name}: unexpected provider link {link}, {imports}, {exports}"
        )
    mode = MODES["-m64"]
    return lib, {
        "object": inspect_provider(
            obj, mode, "ET_REL", language=profile.language, swapped=swapped
        ),
        "library": inspect_provider(
            lib, mode, "ET_DYN", language=profile.language, swapped=swapped
        ),
        "imports": sorted(imports),
    }


def _client(client: Path, library: Path, expected: int) -> list[int]:
    result = subprocess.run(
        [client],
        cwd=library.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
    )
    if result.returncode or result.stderr or result.stdout != f"{expected} 126\n":
        raise ValueError(f"{library}: unexpected formatted result {result}")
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
    probe = directory / "format.o"
    code, diagnostics = _compile(work, cc, profile, "format.c", probe)
    artifact: dict[str, Any] = {
        "compile_exit": code,
        "probe_object_sha256": None,
        "providers": None,
        "client": None,
        "checker": None,
    }
    if not code:
        invocation = [row for row in diagnostics if not row["locations"]]
        old, before = _provider(
            work, cc, profile, directory / "original", invocation, swapped=False
        )
        new, after = _provider(
            work, cc, profile, directory / "swapped", invocation, swapped=True
        )
        key = (before["library"]["sha256"], after["library"]["sha256"])
        if key not in comparisons:
            comparisons[key] = check_layout(old, new)
        artifact.update(
            probe_object_sha256=_digest(probe),
            providers={"original": before, "swapped": after},
            client={
                "original": _client(client, old, 24),
                "swapped": _client(client, new, 34),
            },
            checker=comparisons[key],
        )
    return {
        "flags": list(profile.flags),
        "observation": {"diagnostics": diagnostics, **artifact},
        "artifact_observation": artifact,
    }


def _controls(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    no_warnings = Profile("c", "-O2", ())
    enabled = Profile(
        "c", "-O2", ("-Wformat=2", "-Wformat-overflow=2", "-Wformat-truncation=2")
    )
    baseline, _ = _provider(work, cc, no_warnings, work / "baseline", [], swapped=False)
    same, _ = _provider(work, cc, enabled, work / "same", [], swapped=False)
    reordered, _ = _provider(work, cc, enabled, work / "reordered", [], swapped=True)
    if baseline.read_bytes() != same.read_bytes():
        raise ValueError("format warnings changed the equal-layout provider bytes")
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
    refused = {}
    for option in LEVEL_OPTIONS:
        result = run(
            [cc, "-x", "c", f"{option}=3", "-c", "-", "-o", "invalid.o"],
            work,
            "int witness;\n",
            check=False,
        )
        if (
            result.stdout
            or result.returncode != 1
            or (work / "invalid.o").exists()
            or f"argument to '{option}=' is not between 0 and 2" not in result.stderr
        ):
            raise ValueError(f"{option}: unexpected out-of-range result {result}")
        refused[f"{option}=3"] = {"exit": result.returncode, "stderr": result.stderr}
    return client, {
        "frozen_client_sha256": _digest(client),
        "out_of_range": refused,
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
    if reference is None and artifacts_only:
        raise ValueError(
            "an artifact schedule requires complete format-warning reference evidence"
        )
    work = work.resolve()
    prepare_fixture(work)
    (work / "warning-baseline.specs").write_text(_SPECS)
    provider = work / "provider.c"
    provider.write_text(provider.read_text() + _FORMATTER)
    (work / "format.c").write_text(_PROBE)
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
