# SPDX-License-Identifier: Apache-2.0
"""Fresh public C++ callers for the supported contextual SysV interfaces."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from subprocess import TimeoutExpired, run
from tempfile import TemporaryDirectory

from abiforge.checkers.sysv_contextual import staged_builds, staged_environment
from abiforge.model.sysv_contextual import ConditionalFinding
from abiforge.model.sysv_contextual_scenarios import Reachability

PROBE_SOURCES = Path(__file__).with_name("sysv_probes")


@dataclass(frozen=True)
class PublicProbe:
    source: str
    label: str
    old: str
    replacement: str
    args: tuple[str, ...] = ()
    flags: tuple[str, ...] = ()
    opens_dsos: bool = False


PUBLIC_PROBES = {
    "cxx-local-nested-vtt-routes": PublicProbe(
        "vtt", "construct M as a base of D", "20 30 40", "10 30 40"
    ),
    "static-guard-weak-import-with-version-need": PublicProbe(
        "weak-guard", "initialize without a rescue definition", "17", "91"
    ),
    "hidden-exception-retention": PublicProbe(
        "exception-retention",
        "release the last caller-owned exception reference for selector 0",
        "0",
        "1",
        ("first",),
    ),
    "hidden-exception-destruction-thread": PublicProbe(
        "exception-destruction-thread",
        "release on the worker and drain on the main thread",
        "1 1",
        "2 3",
        flags=("-pthread",),
    ),
    "hidden-placement-cleanup": PublicProbe(
        "destruction-route",
        "destroy a placement object before draining",
        "321 0",
        "21 0",
        ("placement",),
    ),
    "hidden-virtual-deallocation": PublicProbe(
        "destruction-route",
        "delete an owned object before draining",
        "3214 24",
        "3215 24",
    ),
    "hidden-tls-thread-exit-callback": PublicProbe(
        "tls-callback",
        "register a callback on a fresh worker",
        "17 1 1",
        "17 0 1",
        ("callback",),
        ("-pthread",),
    ),
    "tls-initializer-weak-first-access": PublicProbe(
        "tls-first-access", "read TLS before provider access", "83", "0"
    ),
    "elf-tls-weak-version-need-lifecycle": PublicProbe(
        "tls-version-lifecycle",
        "use the legacy TLS initializer alone",
        "83 1",
        "83 0",
        flags=("-pthread", "-ldl"),
    ),
    "hidden-cross-dso-tls-destructor-membership": PublicProbe(
        "tls-membership",
        "arm both providers on a fresh worker",
        "0 2 21 0\n0 2 21 0",
        "0 1 2 0\n0 1 2 0",
        flags=("-pthread", "-ldl"),
        opens_dsos=True,
    ),
    "hidden-cross-dso-tls-destructor-order": PublicProbe(
        "tls-order",
        "arm both providers without prior initialization",
        "0 2 21 0\n0 2 21 0",
        "0 2 12 0\n0 2 12 0",
        flags=("-pthread", "-ldl"),
        opens_dsos=True,
    ),
}


def probe_public_paths(
    pairs: dict[str, tuple[Path, Path]],
    headers: dict[str, tuple[Path, Path]],
    requests: list[tuple[str, str]],
    findings: list[ConditionalFinding],
    *,
    compiler: str = "g++",
) -> list[Reachability]:
    """Compile the release interface once and replay the same caller on each build."""
    witnesses = []
    with TemporaryDirectory(prefix="sysv-public-") as temporary:
        work = Path(temporary)
        old_build, new_build = staged_builds(work, pairs)
        for index, (check, role) in enumerate(dict.fromkeys(requests)):
            if check not in PUBLIC_PROBES or role not in pairs or role not in headers:
                raise ValueError(
                    f"{check}/{role}: expected a supported probe and paired public headers for the root role"
                )
            probe = PUBLIC_PROBES[check]
            before, after = (build[role][0] for build in (old_build, new_build))
            eligible_roles = {role}
            if check == "static-guard-weak-import-with-version-need":
                eligible_roles.update(
                    name
                    for name, (_, elf) in new_build.items()
                    if elf.soname and elf.soname in new_build[role][1].needed
                )
            matches = {
                (finding.check, finding.component, finding.subject)
                for finding in findings
                if finding.check == check and finding.component in eligible_roles
            }
            if len(matches) != 1 or before.name != after.name:
                continue
            left_header, right_header = headers[role]
            # Require the same declaration surface. Supporting changed headers
            # needs an independent check of the caller's replacement ABI.
            header = left_header.read_bytes()
            if header != right_header.read_bytes():
                continue
            source = (PROBE_SOURCES / f"{probe.source}.cpp").read_text(encoding="utf-8")
            directory = work / f"probe-{index}"
            directory.mkdir()
            (directory / "api.h").write_bytes(header)
            unit = directory / "probe.cpp"
            unit.write_text(source, encoding="utf-8")
            executable = directory / "probe"
            libraries = (
                []
                if probe.opens_dsos
                else [
                    f"-L{before.parent}",
                    f"-Wl,-rpath-link,{before.parent}",
                    f"-l:{before.name}",
                ]
            )
            try:
                compiled = run(
                    [
                        compiler,
                        "-std=c++17",
                        str(unit),
                        *libraries,
                        *probe.flags,
                        "-o",
                        str(executable),
                    ],
                    capture_output=True,
                    timeout=45,
                    check=False,
                )
                if compiled.returncode:
                    continue
                observations = [
                    run(
                        [str(executable), *probe.args],
                        cwd=binary.parent,
                        env=staged_environment(binary.parent),
                        capture_output=True,
                        text=True,
                        timeout=15,
                        check=False,
                    )
                    for binary in (before, after)
                ]
            except TimeoutExpired:
                continue
            if any(result.returncode for result in observations):
                continue
            old, new = (result.stdout.strip() for result in observations)
            if (old, new) == (probe.old, probe.replacement):
                witnesses.append(
                    Reachability(
                        f"{role}: {probe.label}",
                        "native_control",
                        probe.old,
                        old,
                        new,
                        next(iter(matches)),
                    )
                )
    return witnesses
