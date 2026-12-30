# SPDX-License-Identifier: Apache-2.0
"""Static glibc admission evidence for an explicitly closed ELF lookup scope."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path

from elftools.elf.dynamic import DynamicSegment
from elftools.elf.elffile import ELFFile
from elftools.elf.enums import ENUM_RELOC_TYPE_x64
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection

from abicheck.model.elf_facts import ElfImport, ElfMetadata, SymbolBinding
from abiforge.checkers.sysv_contextual import _parse_binary
from abiforge.model.sysv_contextual import ConditionalFinding
from abiforge.model.sysv_contextual_scenarios import Reachability

_LOAD_SEARCH_TAGS = {
    "DT_AUDIT",
    "DT_DEPAUDIT",
    "DT_FILTER",
    "DT_AUXILIARY",
    "DT_CONFIG",
}
_VERSION_CHECKS = {
    "static-guard-needed-version-symbol-resolution",
    "static-guard-transitive-version-needs-only-provider",
    "static-guard-unversioned-needed-fallback",
}
_SUPPORTED_EXTERNAL_RELOCS = {
    ENUM_RELOC_TYPE_x64[name]
    for name in (
        "R_X86_64_JUMP_SLOT",
        "R_X86_64_GLOB_DAT",
        "R_X86_64_64",
        "R_X86_64_DTPMOD64",
        "R_X86_64_DTPOFF64",
        "R_X86_64_TPOFF64",
    )
}


@dataclass(frozen=True)
class Image:
    elf: ElfMetadata
    name: str
    references: frozenset[str]
    supported: bool


def _image(path: Path, *, runtime: bool = False) -> Image:
    meta = _parse_binary(path, runtime_dso=runtime)
    with path.open("rb") as stream:
        data = ELFFile(stream)
        tables = [
            segment
            for segment in data.iter_segments()
            if isinstance(segment, DynamicSegment)
        ]
        supported = len(tables) == 1 and data.get_section_by_name(".dynsym") is not None
        for table in tables:
            for tag in table.iter_tags():
                if tag.entry.d_tag in _LOAD_SEARCH_TAGS:
                    supported = False
                # DF_1_NOOPEN / DF_1_DIRECT / DF_1_GLOBAUDIT / DF_1_SYMINTPOSE.
                if tag.entry.d_tag == "DT_FLAGS_1" and tag.entry.d_val & (
                    0x40 | 0x100 | 0x01000000 | 0x00800000
                ):
                    supported = False
        supported &= all(
            value in {"", "$ORIGIN", "${ORIGIN}"}
            for value in (meta.rpath, meta.runpath)
        )
        names = set()
        for section in data.iter_sections():
            if not isinstance(section, RelocationSection) or not (
                section["sh_flags"] & 2
            ):
                continue
            symbols = data.get_section(section["sh_link"])
            if not isinstance(symbols, SymbolTableSection) or symbols.name != ".dynsym":
                continue
            for relocation in section.iter_relocations():
                index = relocation["r_info_sym"]
                if index == 0:
                    continue
                symbol = symbols.get_symbol(index)
                if symbol["st_shndx"] != "SHN_UNDEF":
                    continue
                names.add(symbol.name)
                supported &= relocation["r_info_type"] in _SUPPORTED_EXTERNAL_RELOCS
        # Unmapped import names can be harmless (e.g. unrelocated declaration).
        # Their presence cannot certify a replacement relocation failure.
    return Image(meta, meta.soname or path.name, frozenset(names), supported)


def _closure(
    build: dict[str, Image], root: str
) -> tuple[dict[str, Image], set[tuple[str, str]]] | None:
    counts = Counter(image.name for image in build.values())
    if any(count > 1 for count in counts.values()):
        return None
    names = {image.name: role for role, image in build.items()}
    scope = {}
    missing = set()
    pending = deque([root])
    while pending:
        role = pending.popleft()
        if role in scope:
            continue
        image = build[role]
        if not image.supported:
            return None
        scope[role] = image
        for name in image.elf.needed:
            if (
                not name
                or Path(name).name != name
                or name in {".", ".."}
                or "$" in name
            ):
                return None
            if name in names:
                pending.append(names[name])
            else:
                missing.add((role, name))
    return scope, missing


def _imports(image: Image) -> list[ElfImport]:
    return [
        item
        for item in image.elf.imports
        if item.name in image.references and item.binding != SymbolBinding.WEAK
    ]


def _baseline_resolves(scope: dict[str, Image]) -> bool:
    providers = {image.name: image.elf for image in scope.values()}
    for image in scope.values():
        for soname, version in image.elf.strong_version_needs:
            if soname not in providers:
                return False
            definitions = providers[soname].versions_defined
            if definitions and version not in definitions:
                return False
        for ref in _imports(image):
            candidates = (
                [providers[ref.version_soname]]
                if ref.version_soname in providers
                else []
                if ref.version
                else providers.values()
            )
            if not any(
                (
                    alias.version == ref.version
                    or (
                        elf.soname == ref.version_soname
                        and not elf.versions_defined
                        and not alias.version
                        and image.elf.version_need_hidden.get(
                            (ref.version_soname, ref.version)
                        )
                        is False
                    )
                )
                if ref.version
                else not alias.version or alias.is_default
                for elf in candidates
                for alias in elf.symbol_aliases.get(ref.name, ())
            ):
                return False
    return True


def static_load_witnesses(
    pairs: dict[str, tuple[Path, Path]],
    roots: list[str],
    findings: list[ConditionalFinding],
    *,
    runtime: dict[str, tuple[Path, Path]] | None = None,
) -> list[Reachability]:
    """Prove a resolution regression before constructors, without executing ELF files.

    The caller declares the closed scope. Every old DT_NEEDED entry must be
    present in it, including runtime libraries. The model ignores ambient
    preloads, system directories and environment-dependent loaders.
    """
    if unknown := set(roots) - pairs.keys():
        raise ValueError(f"unknown load roots: {', '.join(sorted(unknown))}")
    scope_runtime = runtime or {}
    if duplicate := scope_runtime.keys() & pairs.keys():
        raise ValueError(
            f"runtime roles collide with components: {', '.join(sorted(duplicate))}"
        )
    old, new = (
        {
            role: _image(files[side], runtime=role in scope_runtime)
            for role, files in (pairs | scope_runtime).items()
        }
        for side in (0, 1)
    )
    results = []
    for root in dict.fromkeys(roots):
        before, after = _closure(old, root), _closure(new, root)
        if (
            before is None
            or after is None
            or before[1]
            or not _baseline_resolves(before[0])
        ):
            continue
        old_scope, _ = before
        new_scope, missing = after
        outcomes = {
            ("dependency-dso-unavailable", role, name)
            for role, name in missing
            if role in old_scope and name not in old_scope[role].elf.needed
        }
        by_soname = {image.name: image.elf for image in new_scope.values()}
        for finding in findings:
            if (
                finding.check not in _VERSION_CHECKS
                or finding.component not in new_scope
            ):
                continue
            name, at, version = finding.subject.rpartition("@")
            if not at:
                continue
            provider = new_scope[finding.component].elf
            active = any(
                (ref.name, ref.version, ref.version_soname)
                == (name, version, provider.soname)
                and any(
                    (prior.name, prior.version, prior.version_soname)
                    == (name, version, provider.soname)
                    for prior in _imports(old_scope[role])
                )
                for role, image in new_scope.items()
                if role in old_scope
                for ref in _imports(image)
            )
            if not active:
                continue
            required = (provider.soname, version)
            if (
                finding.check == "static-guard-unversioned-needed-fallback"
                and provider.versions_defined
                and version not in provider.versions_defined
                and any(
                    required in image.elf.strong_version_needs
                    and required in old_scope[role].elf.strong_version_needs
                    for role, image in new_scope.items()
                    if role in old_scope
                )
            ):
                # glibc checks the named provider's version table before
                # looking up relocations. Another definition cannot rescue
                # a missing strong version node at this point.
                outcomes.add((finding.check, finding.component, finding.subject))
                continue
            # An alternate exact or unversioned definition might rescue lookup.
            if any(
                alias.version in {"", version}
                for elf in by_soname.values()
                for alias in elf.symbol_aliases.get(name, ())
            ):
                continue
            outcomes.add((finding.check, finding.component, finding.subject))
        for target in sorted(outcomes):
            results.append(
                Reachability(
                    f"{root}: eager ELF admission in the declared closed scope",
                    "paired_artifacts",
                    "resolved",
                    "resolved",
                    f"unresolved: {target[2]}",
                    target,
                )
            )
    return results
