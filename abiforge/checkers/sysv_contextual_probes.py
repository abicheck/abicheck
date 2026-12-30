# SPDX-License-Identifier: Apache-2.0
"""Fresh public C++ callers for the supported contextual SysV interfaces."""

from __future__ import annotations

from dataclasses import dataclass
from filecmp import cmp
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
    changed_dso: str | None = None


_GUARD_ACQUIRE = "-Wl,--export-dynamic-symbol=__cxa_guard_acquire"
_GUARD_THREADS = (
    "-pthread",
    "-ldl",
    _GUARD_ACQUIRE,
    "-Wl,--export-dynamic-symbol=__cxa_guard_abort",
)

PUBLIC_PROBES = {
    "hidden-static-guard-concurrent-publication": PublicProbe(
        "guard-contention",
        "hold the initializer open while another caller enters the guard",
        "73 73 73 1 0 0",
        "73 -1 73 1 -1 1",
        ("overlap",),
        _GUARD_THREADS,
    ),
    "hidden-static-guard-abort-with-waiter": PublicProbe(
        "guard-contention",
        "throw on the first initialization with a caller waiting",
        "-1 73 73 2 1 0 1",
        "-1 -1 -1 1 0 0 0",
        ("throws",),
        _GUARD_THREADS,
    ),
    "hidden-static-guard-repeated-abort-with-waiters": PublicProbe(
        "guard-contention",
        "fail initialization twice with two waiting callers before retry",
        "-1 -1 1 73 1 73 3 2 2",
        "-1 -1 0 -1 0 -1 1 0 2",
        ("2-failures",),
        _GUARD_THREADS,
    ),
    "hidden-static-guard-cross-slot-reentry": PublicProbe(
        "guard-reentry",
        "reenter through the other slot during initialization",
        "0 1 100 71 100 71 1 1 1 1",
        "0 1 100 -1 100 71 1 0 1 0",
        ("peer", "0"),
        ("-ldl", _GUARD_ACQUIRE),
    ),
    "cxx-local-nested-vtt-routes": PublicProbe(
        "vtt", "construct M as a base of D", "20 30 40", "10 30 40"
    ),
    "static-guard-weak-import-with-version-need": PublicProbe(
        "weak-guard", "initialize without a rescue definition", "17", "91"
    ),
    "static-guard-late-plt-initializer-preemption": PublicProbe(
        "guard-lazy-binding",
        "load a global competitor before the first lazy initializer call",
        "17 17",
        "41 41",
        flags=("-ldl",),
        opens_dsos=True,
        changed_dso="liblate.so",
    ),
    "static-guard-versioned-late-plt-preemption": PublicProbe(
        "guard-lazy-binding",
        "load a version-matched competitor before the first lazy initializer call",
        "17 17",
        "41 41",
        flags=("-ldl",),
        opens_dsos=True,
        changed_dso="liblate.so",
    ),
    "template-static-gnu-unique-lookup-retention": PublicProbe(
        "unique-retention",
        "look up the exported static before the last close and then reopen",
        "17 1 43",
        "17 0 17",
        ("lookup",),
        ("-ldl",),
        opens_dsos=True,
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
    "hidden-exception-provider-unload": PublicProbe(
        "exception-unload",
        "close the final loader handle while holding a public exception",
        "1 1",
        "0 0",
        flags=("-ldl",),
        opens_dsos=True,
    ),
    "hidden-tls-pending-dlclose": PublicProbe(
        "tls-pending-close",
        "drop the last loader handle while the worker is alive",
        "1 0 0 1 0 0",
        "0 0 0 0 0 0",
        flags=("-pthread", "-ldl"),
        opens_dsos=True,
    ),
    "hidden-tls-dlmopen-close-and-reload": PublicProbe(
        "tls-namespace-close",
        "close, join and reload in a separate glibc namespace",
        "0 0 1 0 0 1 0 1 1 0",
        "0 0 0 2 2 0 2 0 0 2",
        ("new", "ordinary-open"),
        ("-pthread", "-ldl"),
        opens_dsos=True,
    ),
    "hidden-tls-two-worker-close-and-reload": PublicProbe(
        "tls-two-workers",
        "exit the first worker before reloading, with no second callback",
        "0 1 1 1 1 1 1 1 1 0 0",
        "0 1 1 1 1 0 1 0 1 0 0",
        ("first-first", "null"),
        ("-pthread", "-ldl"),
        opens_dsos=True,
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
            if probe.changed_dso is not None:
                # Hold the consumer and the rest of its staged binding scope
                # fixed. Only the selected competitor may differ.
                eligible_roles = {
                    name
                    for name, (staged, _) in old_build.items()
                    if staged.name == new_build[name][0].name == probe.changed_dso
                }
                if not eligible_roles or any(
                    left.name != new_build[name][0].name
                    or not cmp(left, new_build[name][0], shallow=False)
                    for name, (left, _) in old_build.items()
                    if name not in eligible_roles
                ):
                    continue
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
