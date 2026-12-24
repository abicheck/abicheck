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

"""Export-policy findings of the build-evidence diff (ADR-029 D9).

A library's export policy is its export map (version script, exported-symbols
list or ``.def`` file) and its SONAME. The map usually changes in place, so its
recorded contents decide when both sides have them; its path decides otherwise.
"""

from __future__ import annotations

from pathlib import PurePosixPath, PureWindowsPath

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.link_facts import export_policy_from_argv, link_key, normalize_source_path
from .build_evidence import BuildEvidence, LinkUnit


def _policy(unit: LinkUnit) -> tuple[str, str]:
    """``(export map, soname)``; read from the argv of evidence that predates
    an adapter recording them, so an old baseline does not look policy-free."""
    if unit.version_script or unit.soname:
        return unit.version_script, unit.soname
    return export_policy_from_argv(unit.linker_argv)


def _output_name(unit: LinkUnit) -> str:
    return PurePosixPath(normalize_source_path(unit.output)).name


def _pair(
    old: list[LinkUnit], new: list[LinkUnit]
) -> list[tuple[LinkUnit | None, LinkUnit | None]]:
    """Match link steps by target, then by id, then by the file they write."""
    pairs: list[tuple[LinkUnit | None, LinkUnit | None]] = []
    left = list(new)
    unmatched = list(old)
    for key in (lambda u: u.target_id, lambda u: u.id, _output_name):
        still: list[LinkUnit] = []
        for unit in unmatched:
            wanted = key(unit)
            twin = next((n for n in left if wanted and key(n) == wanted), None)
            if twin is None:
                still.append(unit)
            else:
                left.remove(twin)
                pairs.append((unit, twin))
        unmatched = still
    pairs.extend((u, None) for u in unmatched)
    pairs.extend((None, u) for u in left)
    return pairs


def _same_map_path(old: str, new: str) -> bool:
    """Whether two recorded map paths name the same project file.

    An absolute path holds the checkout's own location, which differs between
    the two versions being compared, so only its file name is meaningful.
    """
    old, new = normalize_source_path(old), normalize_source_path(new)
    if old == new:
        return True
    if _is_absolute(old) or _is_absolute(new):
        return PurePosixPath(old).name == PurePosixPath(new).name
    return False


def _is_absolute(path: str) -> bool:
    # A redacted home path (``~/...``) was absolute when it was recorded.
    return path.startswith(("/", "~")) or bool(PureWindowsPath(path).drive)


def _map_changed(old: LinkUnit | None, new: LinkUnit | None) -> bool:
    if old is not None and new is not None:
        if old.export_map_digest and new.export_map_digest:
            return old.export_map_digest != new.export_map_digest
        return not _same_map_path(_policy(old)[0], _policy(new)[0])
    unit = old or new
    return unit is not None and bool(_policy(unit)[0])


def _describe(unit: LinkUnit | None, *, with_digest: bool) -> str | None:
    if unit is None:
        return None
    export_map, soname = _policy(unit)
    if not export_map and not soname:
        return None
    digest = unit.export_map_digest.removeprefix("sha256:")[:12]
    if with_digest and digest:
        export_map = f"{export_map}@{digest}"
    return f"{export_map}|{soname}"


def diff_export_policy(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    """``LINK_EXPORT_POLICY_CHANGED`` for each link step whose policy moved.

    When both sides know which target is the analyzed library, another target's
    change is reported as ``BUILD_CONTEXT_CHANGED``: true, but not about it.
    A side with no link evidence at all establishes nothing about its policy.
    """
    if not old.link_units or not new.link_units:
        return []
    scoped = bool(old.library_targets and new.library_targets)
    changes: list[Change] = []
    for before, after in _pair(old.link_units, new.link_units):
        soname_changed = (_policy(before)[1] if before else "") != (
            _policy(after)[1] if after else ""
        )
        map_changed = _map_changed(before, after)
        if not map_changed and not soname_changed:
            continue
        ov = _describe(before, with_digest=False)
        nv = _describe(after, with_digest=False)
        contents = ""
        if ov == nv:
            ov = _describe(before, with_digest=True)
            nv = _describe(after, with_digest=True)
            contents = " The export map's contents changed."
        unit = after or before
        assert unit is not None
        name = unit.target_id or unit.id
        own = not scoped or any(
            u is not None and link_key(u) in ev.library_targets
            for ev, u in ((old, before), (new, after))
        )
        changes.append(
            Change(
                kind=(
                    ChangeKind.LINK_EXPORT_POLICY_CHANGED
                    if own
                    else ChangeKind.BUILD_CONTEXT_CHANGED
                ),
                symbol=f"link:{name}",
                description=(
                    f"Export policy for {name} changed: {ov!r} -> {nv!r}.{contents} "
                    + (
                        "If exported symbols were removed, see the artifact diff "
                        "for the authoritative breaking findings."
                        if own
                        else "This target is not the analyzed library."
                    )
                ),
                old_value=ov,
                new_value=nv,
            )
        )
    return sorted(changes, key=lambda c: c.symbol)
