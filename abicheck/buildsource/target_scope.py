# Copyright 2026 Nikolay Petrov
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

"""Which of a build's compile and link steps produce the library under test.

A build tree compiles more than the library: tests, examples, tools, other
libraries. Their flags say nothing about the library's ABI, so comparing every
flag in the tree reports a changed test flag as a risk to the library.

Two entry points, for the two ways the library is known:

- :func:`scope_to_targets` applies an explicit ``build.targets``: evidence of
  every other target is removed, as a scoped ``bazel query`` would.
- :func:`attribute_library` matches the analyzed binary's file name to the
  target that outputs it. Nothing is removed. Build options no library unit
  carries are marked :data:`OTHER_TARGETS_SCOPE`, and the build-evidence diff
  reports their changes as informational (:mod:`.build_diff`).

A unit whose target is unknown always counts as the library's: missing
evidence must not hide a flag change.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from ..model.link_facts import link_key, normalize_source_path
from .adapters.adapter_shared import derive_build_options
from .build_evidence import (
    OTHER_TARGETS_SCOPE,
    BuildEvidence,
    TargetKind,
    TargetScope,
)
from .target_members import Members, split_units

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot
    from .pack import BuildSourcePack
    from .source_abi import SourceAbiTu

#: What the collectors prefix a note about the user's own input with.
_ADVISORY_PREFIXES = ("build_dirs:", "build.targets:", "build.configure_args")

_VERSIONED_SO_RE = re.compile(r"\.so(?:\.[\w.]+)?$")
_DYLIB_RE = re.compile(r"(?:\.\d[\w.]*)?\.dylib$")


def scope_to_targets(ev: BuildEvidence, requested: Sequence[str]) -> None:
    """Keep only what *requested* targets and their static dependencies build.

    A target is named by its build-system name (``foo``), its ``target://`` id,
    or its output file (``libfoo.so``; the only name Make has). When none of
    them resolves, the evidence is left whole and the miss recorded: an empty
    build would read as "no flags" rather than as a mistyped name.
    """
    if not requested or ev.target_scope is not None:
        return
    resolved: list[str] = []
    roots: set[str] = set()
    for name in requested:
        matches = _named(ev, name)
        if matches:
            resolved.append(name)
            roots |= matches
    if not roots:
        ev.target_scope = TargetScope(requested=list(requested))
        known = sorted({t.name or t.id for t in ev.targets} | _output_names(ev))
        ev.diagnostics.append(
            f"build.targets: none of {list(requested)} matches a target in the "
            "build evidence, so nothing was scoped"
            + (
                f" (known: {', '.join(known[:20])})"
                if known
                else " (this build describes no targets)"
            )
        )
        return
    missing = sorted(set(requested) - set(resolved))
    if missing:
        ev.diagnostics.append(f"build.targets: no target matches {missing}")
    members = Members(ev, roots)
    before = len(ev.compile_units)
    ev.compile_units = [u for u in ev.compile_units if members.owns(u) is not False]
    ev.link_units = [u for u in ev.link_units if members.owns_link(u)]
    ev.targets = [t for t in ev.targets if t.id in members.targets]
    ev.build_options = derive_build_options(ev.compile_units)
    ev.target_scope = TargetScope(
        requested=list(requested),
        resolved=resolved,
        transitive_count=len(ev.targets) if ev.targets else None,
    )
    if dropped := before - len(ev.compile_units):
        ev.diagnostics.append(
            f"build.targets: {dropped} compile unit(s) of other targets excluded"
        )


def operator_advisories(ev: BuildEvidence) -> list[str]:
    """Diagnostics about the user's own input, worth showing as it is collected."""
    return [d for d in ev.diagnostics if d.startswith(_ADVISORY_PREFIXES)]


def library_file_names(snap: AbiSnapshot) -> list[str]:
    """The file names the analyzed binary goes by: its own, and its SONAME."""
    names = [snap.library]
    if snap.elf is not None:
        names.append(snap.elf.soname)
    if snap.macho is not None:
        names.append(snap.macho.install_name)
    return [n for n in names if n]


def attribute_pack(
    pack: BuildSourcePack | None, snap: AbiSnapshot | None
) -> BuildSourcePack | None:
    """*pack*, marked with the target of its build evidence that *snap* is.

    A dump does it for the evidence it embeds; evidence given to ``compare``
    beside the snapshot was collected without a binary and needs it as well.
    Evidence already marked is left alone. The pack may share its evidence
    with a snapshot (``compare`` backfills a layer from the embedded pack), so
    a copy is marked.
    """
    if pack is None or snap is None or pack.build_evidence is None:
        return pack
    if pack.build_evidence.library_targets:
        return pack
    marked = replace(
        pack.build_evidence,
        build_options=[replace(o) for o in pack.build_evidence.build_options],
        diagnostics=list(pack.build_evidence.diagnostics),
    )
    if attribute_library(marked, library_file_names(snap)):
        pack.build_evidence = marked
        pack.manifest.artifacts = []  # digests of the evidence before marking
    return pack


def attribute_library(ev: BuildEvidence, names: Iterable[str]) -> bool:
    """Mark the options that only targets other than the analyzed library use.

    *names* are the file names the binary is known by (its path's basename, its
    SONAME). Does nothing when no single target outputs such a file. Returns
    whether *ev* was changed.
    """
    roots = _library_roots(ev, [n for n in names if n])
    if not roots:
        return False
    own, foreign = split_units(ev, roots)
    if not own:
        return False
    ev.library_targets = sorted(roots)
    if not foreign:
        return True
    own_options = {(o.key, o.value) for o in derive_build_options(own)}
    foreign_options = {(o.key, o.value) for o in derive_build_options(foreign)}
    for option in ev.build_options:
        signature = (option.key, option.value)
        if signature in foreign_options and signature not in own_options:
            option.scope = OTHER_TARGETS_SCOPE
    ev.diagnostics.append(
        f"build_scope: {len(own)} of {len(ev.compile_units)} compile unit(s) "
        f"belong to {', '.join(sorted(roots))}; flags used only by the other "
        f"{len(foreign)} are not attributed to the library"
    )
    return True


def library_target(build: BuildEvidence, tus: Iterable[SourceAbiTu]) -> str:
    """The one target the compared library is, among those its sources name.

    ``""`` when several could be: attributing exports to the wrong target
    would be worse than attributing them to none.
    """
    present = {tu.target_id for tu in tus if tu.target_id}
    if len(present) > 1:
        shared = {t.id for t in build.targets if t.kind is TargetKind.SHARED_LIBRARY}
        present &= shared
    return next(iter(present)) if len(present) == 1 else ""


def _basename(path: str) -> str:
    # A Bazel output is a label (``//pkg:libfoo.so``).
    return PurePosixPath(normalize_source_path(path)).name.rsplit(":", 1)[-1]


def _stem(name: str) -> str:
    """A shared library's name without its version and platform suffix."""
    low = name.lower()
    if low.endswith(".la"):  # libtool's name for the library it links
        return name[: -len(".la")]
    if low.endswith((".dll", ".pyd")):
        return name[: -len(".dll")]
    return _DYLIB_RE.sub("", _VERSIONED_SO_RE.sub("", name))


def _outputs_by_root(ev: BuildEvidence) -> dict[str, set[str]]:
    """Root id to the file names it produces."""
    out: dict[str, set[str]] = {}
    for target in ev.targets:
        out.setdefault(target.id, set()).update(_basename(o) for o in target.outputs)
    for unit in ev.link_units:
        out.setdefault(link_key(unit), set()).add(_basename(unit.output))
    return out


def _output_names(ev: BuildEvidence) -> set[str]:
    return {_basename(u.output) for u in ev.link_units if u.output}


def _named(ev: BuildEvidence, name: str) -> set[str]:
    """Root ids an explicit target *name* means."""
    exact = {t.id for t in ev.targets if name in (t.id, t.id.removeprefix("target://"))}
    if exact:
        return exact
    by_name = {t.id for t in ev.targets if t.name == name}
    if by_name:
        return by_name
    outputs = _outputs_by_root(ev)
    return {root for root, files in outputs.items() if _basename(name) in files}


def _library_roots(ev: BuildEvidence, names: list[str]) -> set[str]:
    """The one root that outputs the analyzed binary, or an empty set."""
    outputs = {
        root: files
        for root, files in _outputs_by_root(ev).items()
        if _is_shared_root(ev, root)
    }
    wanted = [_basename(n) for n in names]
    for match in (lambda f: f in wanted, lambda f: _stem(f) in map(_stem, wanted)):
        roots = {root for root, files in outputs.items() if any(map(match, files))}
        if roots:
            # Two targets writing the same file name: which one was analyzed is
            # not known, so nothing is attributed.
            return roots if len(roots) == 1 else set()
    return set()


def _is_shared_root(ev: BuildEvidence, root: str) -> bool:
    kinds = {t.kind for t in ev.targets if t.id == root}
    links = {u.kind for u in ev.link_units if link_key(u) == root}
    return TargetKind.SHARED_LIBRARY in kinds or "shared_library" in links
