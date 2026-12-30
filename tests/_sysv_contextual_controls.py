# SPDX-License-Identifier: Apache-2.0
"""Run two contexts against an unchanged pair of freshly built SysV fixtures."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from subprocess import check_output, run
from typing import Any

from abiforge.checkers.sysv_contextual import compare_builds, decide_builds, probe_loads
from abiforge.checkers.sysv_contextual_load import static_load_witnesses
from abiforge.checkers.sysv_contextual_probes import PUBLIC_PROBES, probe_public_paths
from abiforge.model.sysv_contextual_scenarios import artifact_witnesses
from abiforge.run.sysv_cxx_reports import compile_frozen_client, observe_frozen_client


@dataclass(frozen=True)
class Control:
    name: str
    old: object
    new: object


def _staged_header(binary: Path, fixture: Path) -> Path:
    for header in sorted(fixture.glob("*/api.h")):
        provider = header.with_name("libpilot.so")
        if provider.is_file() and provider.samefile(binary):
            return header
    raise ValueError(f"{binary}: no public header for the staged provider")


@dataclass(frozen=True)
class Case:
    name: str
    old: Path
    new: Path
    run_controls: Callable[[], Iterable[Control]]
    source_roots: tuple[Path, Path] | None = None
    source_binary: str = "libpilot.so"
    load_root: str | None = None
    load_inputs: dict[str, tuple[Path, Path]] | None = None

    def verify(self, expected: dict[str, bool]) -> dict[str, Any]:
        pairs = {
            left.name: (left, self.new / left.name)
            for left in sorted(self.old.glob("*.so"))
            if (self.new / left.name).is_file()
        }
        if not pairs:
            raise ValueError(f"{self.name}: no matched provider artifacts")
        if self.source_roots is None:
            source_pairs = {
                role: (
                    left.parent / "compile_commands.json",
                    right.parent / "compile_commands.json",
                )
                for role, (left, right) in pairs.items()
                if left.name == "libpilot.so"
                and all(
                    path.parent.joinpath("compile_commands.json").is_file()
                    for path in (left, right)
                )
            }
        else:
            left, right = self.source_roots
            source_pairs = {
                self.source_binary: (
                    left / "compile_commands.json",
                    right / "compile_commands.json",
                )
            }

        def fingerprints() -> dict[str, tuple[str, str]]:
            return {
                role: (
                    sha256(left.read_bytes()).hexdigest(),
                    sha256(right.read_bytes()).hexdigest(),
                )
                for role, (left, right) in pairs.items()
            }

        artifacts = fingerprints()
        headers = {
            role: (left.with_name("api.h"), right.with_name("api.h"))
            for role, (left, right) in source_pairs.items()
            if all(path.with_name("api.h").is_file() for path in (left, right))
        }
        findings, verdicts = decide_builds(
            pairs, [], source_pairs=source_pairs, public_headers=headers
        )
        rows = [row for row in verdicts if row.target[0] == self.name]
        if not rows:
            raise ValueError(
                f"{self.name}: the two-build checker did not find the class"
            )
        if any(
            row.scenario == "unspecified" and row.outcome != "unknown" for row in rows
        ):
            raise ValueError(
                f"{self.name}: unconditional verdict on a context-dependent pair"
            )
        observations = {}
        for control in self.run_controls():
            if control.name in observations or fingerprints() != artifacts:
                raise ValueError(
                    f"{self.name}: repeated context or changed provider artifacts"
                )
            observations[control.name] = {
                "old": control.old,
                "new": control.new,
                "compatible": control.old == control.new,
            }
        actual = {key: row["compatible"] for key, row in observations.items()}
        if actual != expected or set(actual.values()) != {False, True}:
            raise ValueError(
                f"{self.name}: expected {expected}, observed {observations}"
            )
        load_routes = []
        static_load_routes = []
        if self.load_root is not None:
            load_pairs = pairs | (self.load_inputs or {})
            load_findings = compare_builds(load_pairs) if self.load_inputs else findings
            load_routes = [
                asdict(route)
                for route in probe_loads(load_pairs, [self.load_root], load_findings)
                if route.target is not None
                and route.target[0] == self.name
                and route.breaks
            ]
            if not load_routes or fingerprints() != artifacts:
                raise ValueError(
                    f"{self.name}: native checker did not establish the load failure"
                )
            if static_load_witnesses(load_pairs, [self.load_root], load_findings):
                raise ValueError(
                    f"{self.name}: static loader accepted an incomplete runtime scope"
                )
            runtime = {}
            for name in (
                "libc.so.6",
                "libm.so.6",
                "libstdc++.so.6",
                "libgcc_s.so.1",
                "ld-linux-x86-64.so.2",
            ):
                path = Path(
                    check_output(
                        ["g++", f"-print-file-name={name}"], text=True, timeout=15
                    ).strip()
                )
                if path.is_file():
                    runtime[name] = (path, path)
            static_load_routes = [
                asdict(route)
                for route in static_load_witnesses(
                    load_pairs,
                    [self.load_root],
                    load_findings,
                    runtime=runtime,
                )
                if route.target is not None
                and route.target[0] == self.name
                and route.breaks
            ]
            if not static_load_routes:
                raise ValueError(
                    f"{self.name}: checker did not prove the ELF admission failure"
                )
        public_routes = []
        if self.name in PUBLIC_PROBES:
            role = self.source_binary
            public_header = self.old / "api.h", self.new / "api.h"
            probe = PUBLIC_PROBES[self.name]
            if probe.scope_headers:
                roles = sorted(
                    {
                        finding.component
                        for finding in findings
                        if finding.check == self.name
                    }
                )
                role = roles[0]
                probe_headers = {
                    name: (
                        _staged_header(pairs[name][0], self.old.parent),
                        _staged_header(pairs[name][1], self.old.parent),
                    )
                    for name, _ in probe.scope_headers
                }
            elif self.name == "cxx-local-nested-vtt-routes":
                role = "libp.so"
                header = Path(__file__).parent / "data/vtt_nested_routes/api.hpp"
                public_header = header, header
            elif self.name == "static-guard-weak-import-with-version-need":
                role = "libconsumer.so"
                header = self.old.parents[1] / "weak-need-weak-import/api.h"
                public_header = header, header
            elif self.name in {
                "static-guard-late-plt-initializer-preemption",
                "static-guard-versioned-late-plt-preemption",
                "static-guard-concurrent-versioned-plt-retry",
            }:
                role = "libconsumer.so"
                header = self.old.parent / "consumer/api.h"
                public_header = header, header
            elif role in headers:
                public_header = headers[role]
            if not probe.scope_headers:
                probe_headers = {role: public_header}
            public_routes = [
                asdict(route)
                for route in probe_public_paths(
                    pairs,
                    probe_headers,
                    [(self.name, role)],
                    findings,
                )
            ]
            if not public_routes or fingerprints() != artifacts:
                raise ValueError(
                    f"{self.name}: checker did not establish the public breaking path"
                )
        return {
            "artifacts": artifacts,
            "evidence": sorted({row.finding.level for row in rows if row.finding}),
            "automatic_outcomes": {row.scenario: row.outcome for row in rows},
            "automatic_artifact_routes": [
                asdict(route) for route in artifact_witnesses(rows)
            ],
            "automatic_load_routes": load_routes,
            "static_load_routes": static_load_routes,
            "automatic_public_routes": public_routes,
            "missing_facts": sorted(
                {fact for row in rows for fact in row.missing_facts}
            ),
            "controls": observations,
            "verdicts": [asdict(row) for row in rows],
        }


def native_case(
    name: str,
    old: Path,
    new: Path,
    observe: Callable[[Path, Any], object],
    contexts: Iterable[tuple[str, object, object]],
    *,
    source_roots: tuple[Path, Path] | None = None,
    source_binary: str = "libpilot.so",
    load_root: str | None = None,
) -> Case:
    def controls() -> Iterable[Control]:
        for label, before, after in contexts:
            yield Control(label, observe(old, before), observe(new, after))

    return Case(name, old, new, controls, source_roots, source_binary, load_root)


def profiled(
    name: str,
    root: Path,
    old: str,
    new: str,
    profiles: Iterable[Any],
    observe: Callable[[Path, Path, Any], Any],
    labels: tuple[str, ...],
    *,
    baseline: dict[str, Any] | None = None,
    projection: Callable[[Any], Any] = lambda trace: trace,
    probe: str = "frozen",
    source_roots: tuple[Path, Path] | None = None,
    source_binary: str = "libpilot.so",
    load_root: str | None = None,
) -> Case:
    lookup = {profile.name: profile for profile in profiles}
    contexts = [
        (label, replace(lookup[label], **(baseline or {})), lookup[label])
        for label in labels
    ]
    return native_case(
        name,
        root / old,
        root / new,
        lambda folder, profile: projection(observe(root / probe, folder, profile)),
        contexts,
        source_roots=source_roots,
        source_binary=source_binary,
        load_root=load_root,
    )


def source_probe(
    directory: Path,
    old: Path,
    source: str,
    *,
    linked: bool = True,
    flags: tuple[str, ...] = (),
) -> Path:
    directory.mkdir()
    # The probe is generated afresh. The loader finds the chosen build at run time.
    (directory / "api.h").symlink_to(old / "api.h")
    if linked:
        (directory / "libpilot.so").symlink_to(old / "libpilot.so")
    return compile_frozen_client(
        directory, "probe", source, extra_flags=flags, link_provider=linked
    )


def run_probe(probe: Path, folder: Path, args: tuple[str, ...]) -> tuple[int, ...]:
    return observe_frozen_client(probe, folder, *args)


def run_process(probe: Path, folder: Path, args: tuple[str, ...]) -> str:
    return run(
        [probe, *args],
        cwd=folder,
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    ).stdout


class Builds:
    def __init__(self, roots: list[Path]) -> None:
        self.roots = roots

    def locate(
        self, marker: str, subdir: str = "", *, choose_first: bool = False
    ) -> Path:
        markers = sorted(p for root in self.roots for p in root.rglob(marker))
        if not markers or (len(markers) != 1 and not choose_first):
            raise ValueError(
                f"{marker}: expected one native replay, found {len(markers)}"
            )
        return (markers[0].parent / subdir).resolve()
