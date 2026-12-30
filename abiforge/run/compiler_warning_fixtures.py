"""Build warning fixtures while retaining both GCC diagnostic streams."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Protocol, TypeVar

from abiforge.model.compiler_multilib import MODES
from abiforge.run.compiler_multilib import LIBRARY, inspect_provider, shared_flags
from abiforge.run.compiler_observation_schedules import measure_schedule
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.single_factors import run

# Warning probes control their own compiler flags and link selected imports.
# Distro defaults can add CET notes and libc calls outside that domain.
WARNING_FIXTURE_FLAGS = (
    "-fcf-protection=none",
    "-fno-stack-protector",
    "-U_FORTIFY_SOURCE",
)


class _WarningProfile(Protocol):
    @property
    def language(self) -> str: ...

    @property
    def flags(self) -> tuple[str, ...]: ...

    @property
    def name(self) -> str: ...


_DRIVER_LINE = re.compile(
    r"cc1(?:plus)?: (?:(?:warning|error): .+|(?:all|some) warnings being treated as errors)"
)
_DRIVER_ERROR = re.compile(r"cc1(?:plus)?: error:")


def _diagnostic_kinds(rows: list[dict[str, Any]]) -> Iterator[str]:
    for row in rows:
        yield row["kind"]
        yield from _diagnostic_kinds(row.get("children", []))


def compile_warning_source(
    work: Path,
    cc: str,
    profile: _WarningProfile,
    obj: Path,
    *,
    fixture: str,
    source: str,
    swapped: bool,
) -> dict[str, Any]:
    proc = run(
        [
            cc,
            "-m64",
            "-x",
            profile.language,
            *WARNING_FIXTURE_FLAGS,
            *profile.flags,
            "-fdiagnostics-format=json",
            "-fPIC",
            "-gdwarf-5",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/{fixture}",
            *(("-DREORDER_FIELDS",) if swapped else ()),
            "-c",
            source,
            "-o",
            obj,
        ],
        work,
        check=False,
    )
    driver: list[str] = []
    lines = proc.stderr.splitlines()
    unsupported_switch = re.compile(
        rf"{re.escape(Path(cc).name)}: warning: switch '-[a-z0-9-]+' is no longer supported"
    )
    while lines and any(
        pattern.fullmatch(lines[0]) for pattern in (_DRIVER_LINE, unsupported_switch)
    ):
        driver.append(lines.pop(0))
    diagnostics: list[dict[str, Any]] = json.loads("\n".join(lines))
    kinds = set(_diagnostic_kinds(diagnostics))
    errors = "error" in kinds or any(_DRIVER_ERROR.match(line) for line in driver)
    if (
        proc.stdout
        or proc.returncode != int(errors)
        or obj.is_file() != (proc.returncode == 0)
        or kinds.difference(("error", "warning", "note"))
    ):
        raise ValueError(f"{profile.name}: unexpected {source} compilation {proc}")
    return {
        "compile_exit": proc.returncode,
        "driver_diagnostics": driver,
        "diagnostics": diagnostics,
    }


def link_warning_provider(
    cc: str,
    profile: _WarningProfile,
    obj: Path,
    exports: set[str],
    *,
    swapped: bool,
) -> tuple[Path, dict[str, Any]]:
    lib = obj.with_name(LIBRARY)
    linked = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj, "-o", lib],
        obj.parent,
    )
    undefined = dynamic_symbols(lib, "--undefined-only")
    defined = dynamic_symbols(lib, "--defined-only")
    if linked.stdout or linked.stderr or undefined or set(defined) != exports:
        raise ValueError(
            f"{profile.name}: unexpected provider link {linked}, {undefined}, {defined}"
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


def freeze_c11_client(
    work: Path,
    cc: str,
    baseline: Path,
    required_exports: set[str],
    *,
    description: str = "frozen client",
) -> Path:
    """Build the baseline client and verify the expected imports."""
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
        or not required_exports <= dynamic_symbols(client, "--undefined-only").keys()
    ):
        raise ValueError(f"unexpected {description} build {frozen}")
    return client


_WarningProfileT = TypeVar("_WarningProfileT", bound=_WarningProfile)


def measure_warning_profiles(
    work: Path,
    toolchain: tuple[str, str, str],
    profiles: tuple[_WarningProfileT, ...],
    build_controls: Callable[[Path, str], tuple[Path, dict[str, Any]]],
    observe: Callable[
        [Path, str, Path, _WarningProfileT, dict[tuple[str, str], dict[str, Any]]],
        dict[str, Any],
    ],
    *,
    reference: dict[str, Any] | None,
    artifacts_only: bool,
    sample: tuple[_WarningProfileT, ...] | None,
) -> dict[str, Any]:
    cc, compiler, target = toolchain
    client, controls = build_controls(work, cc)
    comparisons: dict[tuple[str, str], dict[str, Any]] = {}
    return measure_schedule(
        profiles,
        lambda profile: observe(work, cc, client, profile, comparisons),
        compiler=compiler,
        target=target,
        controls=controls,
        reference=reference,
        artifacts_only=artifacts_only,
        sample=sample,
    )
