# SPDX-License-Identifier: Apache-2.0
"""Compare Linux x86-64 build artifacts for conditional compatibility risks."""

from __future__ import annotations

from collections import Counter, deque
from pathlib import Path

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


def _parse_binary(path: Path, *, startup_root: bool = False) -> ElfMetadata:
    if not path.is_file():
        raise ValueError(f"{path}: expected a shared library")
    with recording_export_read_failures() as failures:
        elf = parse_elf_metadata(path)
    if failures:
        raise ValueError(f"{path}: ELF evidence is incomplete ({'; '.join(failures)})")
    if (
        (elf.machine, elf.elf_class, elf.ei_data) != ("EM_X86_64", 64, "LSB")
        or elf.osabi not in BENIGN_OSABI
        or (not startup_root and (elf.is_pie or elf.interpreter))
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


def _compare(
    pairs: dict[str, tuple[Path, Path]],
    source_pairs: dict[str, tuple[Path, Path]] | None,
    clang: str,
) -> tuple[
    list[ConditionalFinding],
    dict[str, ElfMetadata],
    dict[str, ElfMetadata],
    dict[str, frozenset[tuple[str, str, str]]],
]:
    old, new = {}, {}
    for component, (left, right) in pairs.items():
        old[component], new[component] = _parse_binary(left), _parse_binary(right)
    lazy = {
        role: _lazy_slots(left) & _lazy_slots(right)
        for role, (left, right) in pairs.items()
    }
    findings = list(elf_contextual_findings(old, new, lazy))
    source_routes = {}
    for component, (old_db, new_db) in (source_pairs or {}).items():
        if component not in pairs:
            raise ValueError(f"source role {component!r} has no matching ELF pair")
        before = collect_source(old_db, old[component], clang)
        after = collect_source(new_db, new[component], clang)
        findings.extend(source_contextual_findings(component, before, after))
        source_routes[component] = before.cast_routes & after.cast_routes
    return sorted(set(findings)), old, new, source_routes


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
    results = []
    root_metadata = []
    for role, (left, right) in roots.items():
        if role in new:
            raise ValueError(
                f"startup root role {role!r} collides with a provider role"
            )
        root_metadata.append(
            (
                f"compared startup closure: {role}",
                role,
                _parse_binary(left, startup_root=True),
                _parse_binary(right, startup_root=True),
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
) -> tuple[list[ConditionalFinding], list[Verdict]]:
    findings, old, build, routes = _compare(pairs, source_pairs, clang)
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
            for wrapper, factory, target in sorted(routes.get(finding.component, ())):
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
                        evaluate_scenario(
                            finding,
                            scenario,
                            {
                                "requires_cast_to_affected_target": Fact(
                                    True,
                                    f"paired L4 return expressions and exact L5 call edges from {wrapper} to ELF-protected {factory}",
                                ),
                            },
                        )
                    )
    verdicts.extend(_load_verdicts(findings, old, build, startup_roots or {}))
    return findings, verdicts
