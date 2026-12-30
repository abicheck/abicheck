# SPDX-License-Identifier: Apache-2.0
"""Compare Linux x86-64 build artifacts for conditional compatibility risks."""

from __future__ import annotations

import sys
from collections import Counter, deque
from dataclasses import dataclass, field, replace
from os import environ
from pathlib import Path
from shutil import copyfile
from subprocess import TimeoutExpired, run
from tempfile import TemporaryDirectory

from elftools.elf.elffile import ELFFile
from elftools.elf.enums import ENUM_RELOC_TYPE_x64
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection

from abicheck.elf_metadata import parse_elf_metadata
from abicheck.extract.parse_failures import recording_export_read_failures
from abicheck.model.elf_facts import BENIGN_OSABI, ElfMetadata
from abiforge.checkers.sysv_contextual_elf import elf_contextual_findings
from abiforge.checkers.sysv_contextual_source import (
    collect_source,
    inaccessible_cast,
    source_contextual_findings,
)
from abiforge.model.sysv_contextual import ConditionalFinding
from abiforge.model.sysv_contextual_contracts import CONTEXT_RULES
from abiforge.model.sysv_contextual_scenarios import (
    Fact,
    Reachability,
    Scenario,
    Verdict,
    evaluate_scenario,
)


def _lazy_slots(path: Path) -> set[str]:
    """The symbol names actually used by x86-64 JUMP_SLOT relocations."""
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if elf["e_type"] != "ET_DYN" or elf.get_section_by_name(".dynsym") is None:
            raise ValueError(f"{path}: expected a dynamically linked shared library")
        names = set()
        for section in elf.iter_sections():
            if not isinstance(section, RelocationSection):
                continue
            symbols = elf.get_section(section["sh_link"])
            if not isinstance(symbols, SymbolTableSection) or symbols.name != ".dynsym":
                continue
            for row in section.iter_relocations():
                if row["r_info_type"] == ENUM_RELOC_TYPE_x64["R_X86_64_JUMP_SLOT"]:
                    names.add(symbols.get_symbol(row["r_info_sym"]).name)
        return names


def _parse_binary(
    path: Path, *, startup_root: bool = False, runtime_dso: bool = False
) -> ElfMetadata:
    if not path.is_file():
        raise ValueError(f"{path}: expected a shared library")
    with recording_export_read_failures() as failures:
        elf = parse_elf_metadata(path)
    if failures:
        raise ValueError(f"{path}: ELF evidence is incomplete ({'; '.join(failures)})")
    if (
        (elf.machine, elf.elf_class, elf.ei_data) != ("EM_X86_64", 64, "LSB")
        or elf.osabi not in BENIGN_OSABI
        or (not startup_root and elf.is_pie)
        or (
            not startup_root
            and elf.interpreter
            and not (
                runtime_dso
                and elf.soname
                and Path(elf.interpreter).name == "ld-linux-x86-64.so.2"
            )
        )
        or (startup_root and Path(elf.interpreter).name != "ld-linux-x86-64.so.2")
    ):
        kind = "glibc executable" if startup_root else "shared library"
        raise ValueError(f"{path}: expected an x86-64 SysV LP64 {kind}")
    return elf


def compare_builds(
    pairs: dict[str, tuple[Path, Path]],
    *,
    source_pairs: dict[str, tuple[Path, Path]] | None = None,
    clang: str = "clang",
) -> list[ConditionalFinding]:
    """Compare matching provider roles. No code from the providers is executed."""
    findings, *_ = _compare(pairs, source_pairs, clang)
    return findings


@dataclass
class _PublicRoutes:
    casts: dict[str, frozenset[tuple[str, str, str]]] = field(default_factory=dict)
    wrappers: dict[str, frozenset[tuple[str, str, str]]] = field(default_factory=dict)
    sealed_retries: dict[str, set[str]] = field(default_factory=dict)
    exception_paths: dict[str, set[tuple[str, str, str, str]]] = field(
        default_factory=dict
    )


def _compare(
    pairs: dict[str, tuple[Path, Path]],
    source_pairs: dict[str, tuple[Path, Path]] | None,
    clang: str,
    public_headers: dict[str, tuple[Path, Path]] | None = None,
) -> tuple[
    list[ConditionalFinding],
    dict[str, ElfMetadata],
    dict[str, ElfMetadata],
    _PublicRoutes,
]:
    old, new = {}, {}
    for component, (left, right) in pairs.items():
        old[component], new[component] = _parse_binary(left), _parse_binary(right)
    lazy = {
        role: _lazy_slots(left) & _lazy_slots(right)
        for role, (left, right) in pairs.items()
    }
    findings = list(elf_contextual_findings(old, new, lazy))
    routes = _PublicRoutes()
    headers = public_headers or {}
    if invalid := headers.keys() - (source_pairs or {}).keys():
        raise ValueError(
            f"public headers require matching compile databases: {', '.join(sorted(invalid))}"
        )
    for component, (old_db, new_db) in (source_pairs or {}).items():
        if component not in pairs:
            raise ValueError(f"source role {component!r} has no matching ELF pair")
        left_header, right_header = None, None
        if component in headers:
            left, right = (path.resolve() for path in headers[component])
            if left.read_bytes() == right.read_bytes():
                left_header, right_header = left, right
        before = collect_source(old_db, old[component], clang, header=left_header)
        after = collect_source(new_db, new[component], clang, header=right_header)
        findings.extend(source_contextual_findings(component, before, after))
        routes.wrappers[component] = before.cast_routes & after.cast_routes
        routes.casts[component] = before.header_casts & after.header_casts
        routes.sealed_retries[component] = {
            name
            for name, sealed in before.header_retry
            if not sealed and (name, True) in after.header_retry
        }
        types = before.public_throwables & after.public_throwables
        routes.exception_paths[component] = {
            (
                name,
                category,
                before.header_exceptions[name, category],
                after.header_exceptions[name, category],
            )
            for name, category in before.header_exceptions.keys()
            & after.header_exceptions.keys()
            if before.header_exceptions.get((name, "exception-type")) in types
            and after.header_exceptions.get((name, "exception-type")) in types
        }
    return sorted(set(findings)), old, new, routes


def _missing_strong_need(
    finding: ConditionalFinding,
    scenario: Scenario,
    build: dict[str, ElfMetadata],
    *,
    previous_closure: dict[str, ElfMetadata] | None = None,
) -> Fact | None:
    provider = build[finding.component]
    soname = provider.soname
    if (
        not soname
        or not provider.versions_defined
        or sum(elf.soname == soname for elf in build.values()) != 1
    ):
        return None
    symbol, separator, version = finding.subject.rpartition("@")
    for role in scenario.loaded_dependents:
        if role == finding.component:
            continue
        dependent = build[role]
        if soname not in dependent.needed:
            continue
        missing = {
            needed
            for name, needed in dependent.strong_version_needs
            if name == soname and needed not in provider.versions_defined
        }
        if separator:
            missing &= {
                imported.version
                for imported in dependent.imports
                if (imported.name, imported.version, imported.version_soname)
                == (symbol, version, soname)
            }
        if missing and previous_closure is not None:
            previous = previous_closure[finding.component]
            prior_dependent = previous_closure.get(role)
            if (
                previous.soname != soname
                or prior_dependent is None
                or soname not in prior_dependent.needed
            ):
                continue
            # Compare the admission check on the same dependency edge. A
            # missing version in both builds is not a replacement regression.
            if previous.versions_defined:
                if any(
                    name == soname and needed not in previous.versions_defined
                    for name, needed in prior_dependent.strong_version_needs
                ):
                    continue
                missing.intersection_update(previous.versions_defined)
            else:
                missing &= {
                    imported.version
                    for imported in dependent.imports
                    if imported.version_soname == soname
                    and any(
                        row.sym_type == imported.sym_type and not row.version
                        for row in previous.symbol_aliases.get(imported.name, ())
                    )
                }
        if missing:
            return Fact(
                True,
                f"loaded role {role}, replacement ELF DT_NEEDED/DT_VERNEED for "
                f"{soname} ({', '.join(sorted(missing))})",
            )
    return None


def _artifact_facts(
    finding: ConditionalFinding,
    scenario: Scenario,
    build: dict[str, ElfMetadata],
) -> dict[str, Fact]:
    flags = build[finding.component].dynamic_flags
    result = {}
    if (
        "replacement_nodelete" in CONTEXT_RULES[finding.check].facts
        and flags is not None
    ):
        result["replacement_nodelete"] = Fact(
            "NODELETE" in flags, "replacement ELF DT_FLAGS_1"
        )
    if (
        finding.check == "template-static-gnu-unique-lookup-retention"
        and flags is not None
        and "NODELETE" in flags
    ):
        result["replacement_pinned"] = Fact(True, "replacement ELF DT_FLAGS_1 NODELETE")
    if scenario.loaded_dependents:
        if unknown := set(scenario.loaded_dependents) - build.keys():
            raise ValueError(
                f"{scenario.name}: unknown loaded roles: {', '.join(sorted(unknown))}"
            )
        if need := _missing_strong_need(finding, scenario, build):
            result["loaded_dependent_requires_missing_version"] = need
    return result


def _dependency_closure(
    role: str,
    root: ElfMetadata,
    build: dict[str, ElfMetadata],
) -> dict[str, ElfMetadata]:
    counts = Counter(elf.soname for elf in build.values())
    by_soname = {
        elf.soname: (name, elf)
        for name, elf in build.items()
        if elf.soname and counts[elf.soname] == 1
    }
    queue = deque([(role, root)])
    reachable = {}
    while queue:
        name, elf = queue.popleft()
        if name in reachable:
            continue
        reachable[name] = elf
        queue.extend(by_soname[soname] for soname in elf.needed if soname in by_soname)
    return reachable


def _load_verdicts(
    findings: list[ConditionalFinding],
    old: dict[str, ElfMetadata],
    new: dict[str, ElfMetadata],
    roots: dict[str, tuple[Path, Path]],
) -> list[Verdict]:
    results: list[Verdict] = []
    root_metadata = []
    for role, (left_path, right_path) in roots.items():
        if role in new:
            raise ValueError(
                f"startup root role {role!r} collides with a provider role"
            )
        root_metadata.append(
            (
                f"compared startup closure: {role}",
                role,
                _parse_binary(left_path, startup_root=True),
                _parse_binary(right_path, startup_root=True),
            )
        )
    version_findings = [
        finding
        for finding in findings
        if finding.check == "static-guard-unversioned-needed-fallback"
    ]
    if not version_findings:
        return results
    root_metadata.extend(
        (f"compared DSO load closure: {role}", role, old[role], elf)
        for role, elf in new.items()
        if elf.needed
    )
    for name, role, left, right in root_metadata:
        old_closure = _dependency_closure(role, left, old)
        new_closure = _dependency_closure(role, right, new)
        shared_roles = old_closure.keys() & new_closure.keys()
        for finding in version_findings:
            component = finding.component
            if component not in shared_roles:
                continue
            scenario = Scenario(
                name,
                finding.check,
                component,
                finding.subject,
                {},
                tuple(sorted(shared_roles)),
            )
            if need := _missing_strong_need(
                finding, scenario, new | new_closure, previous_closure=old_closure
            ):
                results.append(
                    evaluate_scenario(
                        finding,
                        scenario,
                        {
                            "loaded_dependent_requires_missing_version": Fact(
                                True,
                                f"{name}: {need.source}",
                            ),
                        },
                    )
                )
    return results


def decide_builds(
    pairs: dict[str, tuple[Path, Path]],
    scenarios: list[Scenario],
    *,
    source_pairs: dict[str, tuple[Path, Path]] | None = None,
    clang: str = "clang",
    startup_roots: dict[str, tuple[Path, Path]] | None = None,
    public_headers: dict[str, tuple[Path, Path]] | None = None,
) -> tuple[list[ConditionalFinding], list[Verdict]]:
    findings, old, build, routes = _compare(pairs, source_pairs, clang, public_headers)
    verdicts = []
    covered: set[ConditionalFinding] = set()
    for scenario in scenarios:
        if scenario.component not in build:
            raise ValueError(
                f"{scenario.name}: unknown component {scenario.component!r}"
            )
        candidates = [
            row
            for row in findings
            if (row.check, row.component, row.subject) == scenario.target
            and (
                scenario.new_observation is None or row.new == scenario.new_observation
            )
        ]
        if not candidates:
            verdicts.append(Verdict.unobserved(scenario))
            continue
        if len(candidates) > 1:
            raise ValueError(
                f"{scenario.name}: expected one observed finding for {scenario.target!r}, found {len(candidates)}"
            )
        finding = candidates[0]
        covered.add(finding)
        verdicts.append(
            evaluate_scenario(
                finding, scenario, _artifact_facts(finding, scenario, build)
            )
        )
    for finding in findings:
        if finding not in covered:
            scenario = Scenario(
                "unspecified", finding.check, finding.component, finding.subject, {}
            )
            verdicts.append(
                evaluate_scenario(
                    finding, scenario, _artifact_facts(finding, scenario, build)
                )
            )
        if finding.check == "hidden-dynamic-cast":
            for factory, root, target in sorted(
                routes.casts.get(finding.component, ())
            ):
                if (
                    factory == finding.subject
                    and inaccessible_cast(target) == finding.new
                ):
                    scenario = Scenario(
                        f"dynamic_cast<{target}*>({factory}())",
                        finding.check,
                        finding.component,
                        finding.subject,
                        {},
                    )
                    result = evaluate_scenario(
                        finding,
                        scenario,
                        {
                            "requires_cast_to_affected_target": Fact(
                                True,
                                f"paired public declarations, ELF RTTI for {root} and {target}, and L4 factory return paths",
                            ),
                        },
                    )
                    verdicts.append(replace(result, reachable_from_builds=True))
            for wrapper, factory, target in sorted(
                routes.wrappers.get(finding.component, ())
            ):
                if (factory, inaccessible_cast(target)) == (
                    finding.subject,
                    finding.new,
                ):
                    scenario = Scenario(
                        f"public return path: {wrapper}",
                        finding.check,
                        finding.component,
                        finding.subject,
                        {},
                    )
                    verdicts.append(
                        replace(
                            evaluate_scenario(
                                finding,
                                scenario,
                                {
                                    "requires_cast_to_affected_target": Fact(
                                        True,
                                        f"paired L4 return expressions and exact L5 call edges from {wrapper} to ELF-protected {factory}",
                                    ),
                                },
                            ),
                            reachable_from_builds=True,
                        )
                    )
        if (
            finding.check == "hidden-static-guard-exception-retry"
            and finding.subject in routes.sealed_retries.get(finding.component, set())
        ):
            scenario = Scenario(
                f"{finding.subject}: call twice with an initializer that throws once, then returns 73",
                finding.check,
                finding.component,
                finding.subject,
                {},
            )
            result = evaluate_scenario(
                finding,
                scenario,
                {
                    "initializer_throws": Fact(
                        True,
                        "the paired public interface accepts a throwing C++ callback",
                    ),
                    "guard_retried": Fact(
                        True,
                        "paired L4 paths: the second call returns 73 after an Itanium guard abort in the release and -1 after guard publication in the replacement",
                    ),
                },
            )
            verdicts.append(replace(result, reachable_from_builds=True))
        if finding.check in {"hidden-exception-selection", "hidden-unwind-cleanup"}:
            exception_type = finding.check == "hidden-exception-selection"
            category = "exception-type" if exception_type else "exception-cleanup-phase"
            key = (finding.subject, category, finding.old, finding.new)
            if key in routes.exception_paths.get(finding.component, set()):
                if exception_type:
                    name = f"{finding.subject}: catch const {finding.old}& with a no-op callback"
                    source = "paired public unrelated exception types, ELF RTTI, and closed L4 throw paths"
                    facts = {
                        "old_exception_accepted": Fact(True, source),
                        "new_exception_accepted": Fact(False, source),
                    }
                else:
                    name = f"{finding.subject}: observe std::uncaught_exceptions() in the cleanup callback"
                    facts = {
                        "requires_callback_during_unwind": Fact(
                            True,
                            "paired L4 paths through a public callback and an automatic cleanup record",
                        )
                    }
                scenario = Scenario(
                    name, finding.check, finding.component, finding.subject, {}
                )
                verdicts.append(
                    replace(
                        evaluate_scenario(finding, scenario, facts),
                        reachable_from_builds=True,
                    )
                )
    verdicts.extend(_load_verdicts(findings, old, build, startup_roots or {}))
    return findings, verdicts


_LOAD_PROBE = """
import ctypes
import os
import sys

try:
    ctypes.CDLL(sys.argv[1], mode=os.RTLD_NOW | os.RTLD_LOCAL)
except OSError as exc:
    print(exc, file=sys.stderr)
    sys.exit(23)
print('loaded')
"""


def staged_builds(
    root: Path, pairs: dict[str, tuple[Path, Path]]
) -> tuple[dict[str, tuple[Path, ElfMetadata]], dict[str, tuple[Path, ElfMetadata]]]:
    """Stage each side under its loader-visible names."""
    builds = []
    for side in (0, 1):
        directory = root / str(side)
        directory.mkdir()
        artifacts = {}
        for role, paths in pairs.items():
            path = paths[side]
            elf = _parse_binary(path)
            name = elf.soname or path.name
            if not name or Path(name).name != name or name in {".", ".."}:
                raise ValueError(f"{path}: invalid ELF load name")
            staged = directory / name
            if staged.exists():
                raise ValueError(f"duplicate ELF load name {name!r}")
            copyfile(path, staged)
            artifacts[role] = (staged, elf)
        builds.append(artifacts)

    return builds[0], builds[1]


def staged_environment(directory: Path) -> dict[str, str]:
    env = {key: value for key, value in environ.items() if not key.startswith("LD_")}
    env.update(LC_ALL="C", LD_LIBRARY_PATH=str(directory))
    env.pop("GLIBC_TUNABLES", None)
    return env


def probe_loads(
    pairs: dict[str, tuple[Path, Path]],
    roles: list[str],
    findings: list[ConditionalFinding],
) -> list[Reachability]:
    """Test declared loadable roots in fresh processes with only paired DSOs staged."""
    if unknown := set(roles) - pairs.keys():
        raise ValueError(f"unknown load roots: {', '.join(sorted(unknown))}")
    witnesses = []
    with TemporaryDirectory(prefix="sysv-load-") as root:
        builds = staged_builds(Path(root), pairs)

        for role in dict.fromkeys(roles):
            results = []
            for build in builds:
                path, _ = build[role]
                try:
                    results.append(
                        run(
                            [sys.executable, "-I", "-S", "-c", _LOAD_PROBE, str(path)],
                            env=staged_environment(path.parent),
                            capture_output=True,
                            text=True,
                            timeout=15,
                            check=False,
                        )
                    )
                except TimeoutExpired:
                    break
            if len(results) != 2:
                continue
            left, right = results
            if (left.returncode, left.stdout) != (
                0,
                "loaded\n",
            ) or right.returncode != 23:
                continue
            old_build, new_build = builds
            old_elf, new_elf = old_build[role][1], new_build[role][1]
            new_closure = _dependency_closure(
                role, new_elf, {key: elf for key, (_, elf) in new_build.items()}
            )
            old_needed = set(old_elf.needed)
            new_needed = set(new_elf.needed)
            # Accept a loader diagnostic only for a cause identified in the build pair.
            missing = {
                ("dependency-dso-unavailable", role, name)
                for name in new_needed - old_needed
                if right.stderr.startswith(f"{name}: cannot open shared object file:")
            }
            unresolved = {
                (finding.check, finding.component, finding.subject)
                for finding in findings
                if finding.component in new_closure
                and finding.check
                in {
                    "static-guard-needed-version-symbol-resolution",
                    "static-guard-transitive-version-needs-only-provider",
                    "static-guard-unversioned-needed-fallback",
                }
                and (symbol_version := finding.subject.rpartition("@"))[1]
                and (
                    f"undefined symbol: {symbol_version[0]}, version {symbol_version[2]}"
                    in right.stderr
                    or f"version `{symbol_version[2]}' not found" in right.stderr
                )
            }
            for target in sorted(missing | unresolved):
                witnesses.append(
                    Reachability(
                        f"dlopen({role}, RTLD_NOW | RTLD_LOCAL)",
                        "native_control",
                        "loaded",
                        "loaded",
                        f"load rejected: {target[2]}",
                        target,
                    )
                )
    return witnesses
