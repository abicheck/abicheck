# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Load-time requirements a new ELF build places on every consumer process.

ELF runtime findings read from the binary or its resolved dependency graph:

* ``SANITIZER_RUNTIME_REQUIRED`` — the library gained a DT_NEEDED on a
  sanitizer runtime that must be the first library in the process (ASan,
  TSan, HWASan), or gained strong imports of a sanitizer runtime's own
  interface that no sanitizer runtime among its DT_NEEDED libraries
  provides. The reserved ``__asan_``/``__ubsan_``/... prefixes are defined
  only by a sanitizer runtime, so no uninstrumented process provides them,
  and each runtime defines only its own families (``libubsan`` does not
  define ``__asan_*``): provision is judged per interface family, not by the
  presence of *some* sanitizer runtime. UBSan's shared runtime
  (``libubsan``) loads into any process and is not a finding by itself.
  SanitizerCoverage callbacks (``__sanitizer_cov_*``) are not reserved: the
  user (a fuzzing host) supplies them, so they are ordinary imports.
* ``IMPORTED_SYMBOL_UNPROVIDED`` — with complete ``--follow-deps`` evidence
  on both sides: a library whose old build was self-contained (no strong
  import missing from its DT_NEEDED closure) gained a strong import nothing
  in the new closure provides. A library that already relied on its host (a
  plugin) is not judged: the host may provide the new symbol as well. This
  is a separate detector behind an evidence gate, so a run without that
  evidence records the analysis as not evaluated rather than as a zero.
  On SysV AMD64 the same kind covers a retained import with a mandatory GNU
  version that disappears from its resolved direct provider, including imports
  in transitive dependencies. The version requirement applies to weak bindings
  as well.
* ``RUNTIME_NEEDED_UNRESOLVED`` — a retained DT_NEEDED edge loses its target
  in the captured search environment, so the loader cannot start there.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING, Any

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model.call_interface import SYSV_AMD64
from ..model.change_catalog.kinds import ChangeKind
from ..model.elf_facts import SymbolBinding
from .call_axis_shadow import abi_of
from .declined_comparisons import record_declined
from .elf_capture_identity import both_captured_elf_identity

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change
    from ..model.extraction_contract import DependencyInfo

__all__ = ["preload_runtime", "sanitizer_runtime_name"]

#: Sanitizer runtimes that must be the first library in the process: loading
#: one later (dlopen, or as a dependency of a library an uninstrumented
#: executable links) aborts with "runtime does not come first".
_PRELOAD_RUNTIME = re.compile(
    r"^(?:lib(?:asan|tsan|hwasan)|libclang_rt\.(?:asan|tsan|hwasan)[-_.][^/]*)"
    r"(?:\.so(?:\.\d+)*)?$"
)
#: Any sanitizer runtime (it defines reserved interface symbols); the
#: ``gnu``/``clang`` group names which runtime it is.
_ANY_RUNTIME = re.compile(
    r"^(?:lib(?P<gnu>asan|tsan|hwasan|ubsan|msan|lsan)"
    r"|libclang_rt\.(?P<clang>asan|tsan|hwasan|ubsan|msan|lsan)[-_.][^/]*)"
    r"(?:\.so(?:\.\d+)*)?$"
)
#: Reserved interface prefix -> its family. ``__sanitizer_`` is the common
#: interface every runtime carries.
_FAMILY_PREFIXES: tuple[tuple[str, str], ...] = (
    ("__asan_", "asan"),
    ("__ubsan_", "ubsan"),
    ("__tsan_", "tsan"),
    ("__msan_", "msan"),
    ("__hwasan_", "hwasan"),
    ("__lsan_", "lsan"),
    ("__sanitizer_", "common"),
)
#: The families each runtime defines. Every runtime embeds the common
#: interface; ASan and HWASan embed LeakSanitizer; clang's ASan/TSan/MSan/
#: HWASan runtimes embed the UBSan handlers (GCC's do not -- crediting them
#: errs toward not reporting, never toward fabricating a break).
_RUNTIME_FAMILIES: dict[str, frozenset[str]] = {
    "asan": frozenset({"asan", "lsan", "ubsan", "common"}),
    "hwasan": frozenset({"hwasan", "lsan", "ubsan", "common"}),
    "tsan": frozenset({"tsan", "ubsan", "common"}),
    "msan": frozenset({"msan", "ubsan", "common"}),
    "ubsan": frozenset({"ubsan", "common"}),
    "lsan": frozenset({"lsan", "common"}),
}
#: SanitizerCoverage callbacks: implemented by the user (e.g. a fuzzer),
#: not reserved to a sanitizer runtime.
_USER_SUPPLIED_PREFIX = "__sanitizer_cov_"


def preload_runtime(soname: str) -> bool:
    """Whether *soname* is a sanitizer runtime that must load first."""
    return bool(_PRELOAD_RUNTIME.match(soname))


def sanitizer_runtime_name(soname: str) -> bool:
    """Whether *soname* is any sanitizer runtime library."""
    return bool(_ANY_RUNTIME.match(soname))


def _runtime_family(soname: str) -> str | None:
    m = _ANY_RUNTIME.match(soname)
    return (m.group("gnu") or m.group("clang")) if m else None


def _reserved_family(symbol: str) -> str | None:
    """The sanitizer family whose runtime alone defines *symbol*, or ``None``
    for an ordinary symbol (including a user-supplied coverage callback)."""
    if symbol.startswith(_USER_SUPPLIED_PREFIX):
        return None
    for prefix, family in _FAMILY_PREFIXES:
        if symbol.startswith(prefix):
            return family
    return None


def _strong_imports(elf: Any) -> dict[str, Any]:
    return {
        i.name: i
        for i in (getattr(elf, "imports", None) or [])
        if i.binding != SymbolBinding.WEAK
    }


def _sanitizer_changes(old_elf: Any, new_elf: Any) -> list[Change]:
    changes: list[Change] = []
    old_needed = set(old_elf.needed or ())
    new_needed = list(new_elf.needed or ())
    for lib in new_needed:
        if lib not in old_needed and preload_runtime(lib):
            changes.append(
                make_change(
                    ChangeKind.SANITIZER_RUNTIME_REQUIRED,
                    symbol="DT_NEEDED",
                    detail=f"{lib} must be the first library loaded",
                    new_value=lib,
                )
            )
    provided: set[str] = set()
    for lib in new_needed:
        runtime = _runtime_family(lib)
        if runtime is not None:
            provided |= _RUNTIME_FAMILIES[runtime]
    old_imports = _strong_imports(old_elf)
    gained = sorted(
        name
        for name in _strong_imports(new_elf)
        if name not in old_imports
        and (family := _reserved_family(name)) is not None
        and family not in provided
    )
    if gained:
        shown = ", ".join(gained[:3]) + (", ..." if len(gained) > 3 else "")
        changes.append(
            make_change(
                ChangeKind.SANITIZER_RUNTIME_REQUIRED,
                symbol="<sanitizer-runtime>",
                detail=(
                    f"{len(gained)} sanitizer-runtime import(s) ({shown}) and "
                    "no sanitizer runtime among DT_NEEDED that defines them"
                ),
                new_value=gained[0],
            )
        )
    return changes


def _root_missing(snapshot: AbiSnapshot) -> set[str] | None:
    """Strong symbols the snapshot's own binary imports that no dependency
    provides, or ``None`` without complete ``--follow-deps`` evidence.

    A dependency the resolver could not open contributes no exports, so its
    symbols read as missing: an incomplete closure proves nothing."""
    info = snapshot.dependency_info
    if info is None or not info.nodes or info.unresolved:
        return None
    root = str(info.nodes[0].get("soname") or "")
    root_path = str(info.nodes[0].get("path") or "")
    return {
        str(m.get("symbol"))
        for m in info.missing_symbols
        if str(m.get("consumer") or "") in {root, root_path}
    }


def _closure_support(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str]:
    """Evidence gate for ``IMPORTED_SYMBOL_UNPROVIDED``: complete dependency
    closures (``--follow-deps``) on both sides."""
    if old.elf is None or new.elf is None:
        return False, "missing ELF metadata"
    for side, snap in (("old", old), ("new", new)):
        info = snap.dependency_info
        if info is None or not info.nodes:
            return False, f"no --follow-deps dependency evidence on the {side} side"
        if info.unresolved:
            return False, f"incomplete dependency closure on the {side} side"
    return True, ""


def _unprovided_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    old_missing = _root_missing(old)
    new_missing = _root_missing(new)
    if old_missing is None or new_missing is None or old_missing:
        return []
    assert new.elf is not None and old.elf is not None
    old_imports = _strong_imports(old.elf)
    new_imports = _strong_imports(new.elf)
    changes: list[Change] = []
    for name in sorted(new_missing):
        imp = new_imports.get(name)
        if imp is None or name in old_imports:
            continue
        if _reserved_family(name) is not None:
            continue  # judged by the sanitizer-runtime analysis
        version = getattr(imp, "version", "")
        detail = f"@{version}" if version else ""
        changes.append(
            make_change(
                ChangeKind.IMPORTED_SYMBOL_UNPROVIDED,
                symbol=name,
                name=name,
                detail=detail,
                new_value=f"{name}{detail}",
            )
        )
    return changes


def _retained_import_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if abi_of(old) != SYSV_AMD64 or abi_of(new) != SYSV_AMD64:
        return []
    old_info, new_info = old.dependency_info, new.dependency_info
    if old_info is None or new_info is None:
        return []
    before, after = old_info.unversioned_imports, new_info.unversioned_imports
    if before is None or after is None:
        record_declined(
            "<unversioned-dependency-providers>",
            "unversioned binding evidence is missing from one or both snapshots",
        )
        return []

    def identity(row: dict[str, str]) -> tuple[str, str, str]:
        return row["consumer"], row["symbol"], row.get("binding", "strong")

    old_rows = {identity(row): row for row in before}
    changes = []
    for row in after:
        consumer, symbol, strength = identity(row)
        previous = old_rows.get((consumer, symbol, strength))
        if previous is None or _reserved_family(symbol) is not None:
            continue
        if strength == "weak" and previous["status"] != row["status"]:
            changes.append(
                make_change(
                    ChangeKind.RUNTIME_WEAK_RESOLUTION_CHANGED,
                    symbol=symbol,
                    name=consumer,
                    old=previous["status"],
                    new=row["status"],
                    entity_discriminator=consumer,
                )
            )
            continue
        if previous["status"] != "provided":
            continue
        if row["status"] == "missing":
            changes.append(
                make_change(
                    ChangeKind.IMPORTED_SYMBOL_UNPROVIDED,
                    symbol=symbol,
                    description=f"{consumer} still imports {symbol}, but its resolved dependency closure no longer provides it",
                    old_value=symbol,
                    entity_discriminator=consumer,
                )
            )
            continue
        old_provider, new_provider = (
            previous.get("provider", ""),
            row.get("provider", ""),
        )
        if old_provider and new_provider and old_provider != new_provider:
            changes.append(
                make_change(
                    ChangeKind.RUNTIME_SYMBOL_PROVIDER_CHANGED,
                    symbol=symbol,
                    name=consumer,
                    old=old_provider,
                    new=new_provider,
                    entity_discriminator=consumer,
                )
            )
    return changes


def _unprovided_versions(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Detect a retained GNU version requirement dropped by its provider."""
    if abi_of(old) != SYSV_AMD64 or abi_of(new) != SYSV_AMD64:
        return []
    old_info, new_info = old.dependency_info, new.dependency_info
    if old_info is None or new_info is None:
        return []
    old_versions, new_versions = old_info.version_imports, new_info.version_imports
    if old_versions is None or new_versions is None:
        record_declined(
            "<versioned-dependency-providers>",
            "versioned provider evidence is missing from one or both snapshots",
        )
        return []
    identity = ("consumer", "provider", "symbol", "version")
    provided = {
        tuple(row.get(field) for field in identity): row
        for row in old_versions
        if row.get("status") == "provided"
    }
    changes: list[Change] = []
    for row in new_versions:
        key = tuple(row.get(field, "") for field in identity)
        if not all(key) or key not in provided:
            continue
        consumer, provider, symbol, version = key
        previous = provided[key]
        if row["status"] == "missing":
            detail = "the named dependency no longer defines that version"
        elif (
            previous.get("binding") != "weak"
            and row.get("binding") != "weak"
            and previous.get("symbol_status") == "provided"
            and row.get("symbol_status") == "missing"
        ):
            detail = (
                "the resolved dependency closure no longer exports that symbol version"
            )
        else:
            if change := _version_binding_change(
                previous, row, f"{consumer}:{provider}:{version}"
            ):
                changes.append(change)
            continue
        changes.append(
            make_change(
                ChangeKind.IMPORTED_SYMBOL_UNPROVIDED,
                symbol=symbol,
                description=(
                    f"{consumer} requires {symbol}@{version} from {provider}, but {detail}"
                ),
                old_value=f"{provider}:{version}",
                entity_discriminator=f"{consumer}:{provider}:{version}",
            )
        )
    return changes


def _version_binding_change(
    before: dict[str, str], after: dict[str, str], identity: str
) -> Change | None:
    strength = before.get("binding")
    if not strength or strength != after.get("binding"):
        return None
    old_status, new_status = before.get("symbol_status"), after.get("symbol_status")
    if strength == "weak" and old_status and new_status and old_status != new_status:
        return make_change(
            ChangeKind.RUNTIME_WEAK_RESOLUTION_CHANGED,
            symbol=after["symbol"],
            name=after["consumer"],
            old=old_status,
            new=new_status,
            entity_discriminator=identity,
        )
    old_provider = before.get("resolved_provider")
    new_provider = after.get("resolved_provider")
    if old_provider and new_provider and old_provider != new_provider:
        return make_change(
            ChangeKind.RUNTIME_SYMBOL_PROVIDER_CHANGED,
            symbol=after["symbol"],
            name=after["consumer"],
            old=old_provider,
            new=new_provider,
            entity_discriminator=identity,
        )
    return None


def _dependency_graph_support(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str]:
    if abi_of(old) != SYSV_AMD64 or abi_of(new) != SYSV_AMD64:
        return False, "requires SysV AMD64 ELF evidence"
    for side, snapshot in (("old", old), ("new", new)):
        if snapshot.dependency_info is None or not snapshot.dependency_info.nodes:
            return False, f"no --follow-deps dependency graph on the {side} side"
    if old.dependency_info is not None and old.dependency_info.unresolved:
        return False, "incomplete baseline dependency closure"
    return True, ""


def _needed_consumers(info: DependencyInfo) -> dict[str, tuple[str, set[str]]]:
    counts = Counter(
        node.get("soname") for node in info.nodes if node.get("depth") != 0
    )
    consumers = {}
    for node in info.nodes:
        path, soname, needed = node.get("path"), node.get("soname"), node.get("needed")
        if not isinstance(path, str) or not isinstance(needed, list):
            continue
        if node.get("depth") == 0:
            consumer = "<root>"
        elif isinstance(soname, str) and soname and counts[soname] == 1:
            consumer = soname
        else:
            continue
        consumers[path] = (consumer, {name for name in needed if isinstance(name, str)})
    return consumers


@registry.detector(
    "runtime_needed_unresolved", requires_support=_dependency_graph_support
)
def _diff_unresolved_needed(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.dependency_info, new.dependency_info
    if before is None or after is None or not after.unresolved:
        return []
    if (
        old.elf is None
        or new.elf is None
        or not both_captured_elf_identity(old.elf, new.elf)
    ):
        return []
    retained = {
        (consumer, soname)
        for consumer, needed in _needed_consumers(before).values()
        for soname in needed
    }
    new_consumers = _needed_consumers(after)
    unresolved = set()
    for row in after.unresolved:
        captured = new_consumers.get(row.get("consumer", ""))
        if captured is None:
            continue
        consumer, needed = captured
        soname = row.get("soname", "")
        if soname in needed and (consumer, soname) in retained:
            unresolved.add((consumer, soname))
    return [
        make_change(
            ChangeKind.RUNTIME_NEEDED_UNRESOLVED,
            symbol=soname,
            name=consumer,
            old="resolved",
            new="unresolved",
            entity_discriminator=consumer,
        )
        for consumer, soname in sorted(unresolved)
    ]


@registry.detector("runtime_requirements")
def _diff_runtime_requirements(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Report a sanitizer runtime no existing consumer process provides."""
    if old.elf is None or new.elf is None:
        return []
    if not both_captured_elf_identity(old.elf, new.elf):
        return []
    return _sanitizer_changes(old.elf, new.elf)


@registry.detector("imported_symbols_unprovided", requires_support=_closure_support)
def _diff_imported_symbols_unprovided(
    old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Report a strong import nothing in the new dependency closure provides."""
    if old.elf is None or new.elf is None:
        return []
    if not both_captured_elf_identity(old.elf, new.elf):
        return []
    return (
        _unprovided_changes(old, new)
        + _unprovided_versions(old, new)
        + _retained_import_changes(old, new)
    )
