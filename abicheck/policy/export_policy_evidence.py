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

"""Read a changed export policy beside the export tables it produced.

``link_export_policy_changed`` says that a version script, export map,
``.def`` file or SONAME changed, so the exported symbols *may* have changed.
That is a risk while nobody looked at the result. When both sides carry the
library itself with a completely read export table, the result was looked at:
every export the new policy removed, altered or added is a finding of its own,
with its own verdict, and so is a changed SONAME. ADR-029 D9 gives this kind
the job of explaining those findings, not of escalating beside them.

The finding is kept with its rule (ADR-067: annotated, never removed) at
``effective_verdict`` ``COMPATIBLE``. It stays a risk when

* either side has no binary, or its export table was not completely read;
* the build evidence does not say which link step made the analyzed library:
  the changed policy may be another library's, whose exports nobody compared.
"""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.export_read import ExportReadState
from ..model.snapshot import AbiSnapshot

__all__ = [
    "EXPORTS_COMPARED_REASON",
    "EXPORTS_COMPARED_RULE",
    "settle_export_policy_changes",
]

EXPORTS_COMPARED_RULE = "export-policy-result-compared"
EXPORTS_COMPARED_REASON = (
    "both libraries' export tables and SONAMEs were read and compared; whatever "
    "the new export policy changed is reported by its own finding"
)


def _exports_read(snap: AbiSnapshot) -> str | None:
    """The platform whose export table *snap* records as completely read."""
    for platform in ("elf", "pe", "macho"):
        block = getattr(snap, platform, None)
        if getattr(block, "export_read", None) is ExportReadState.COMPLETE:
            return platform
    return None


def _library_link_known(snap: AbiSnapshot) -> bool:
    """Whether the build evidence names the target that made *snap*'s library."""
    pack = snap.build_source
    evidence = getattr(pack, "build_evidence", None)
    return bool(getattr(evidence, "library_targets", None))


def settle_export_policy_changes(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Demote every ``link_export_policy_changed`` in *changes* whose result
    the export-table comparison already decided; mutates and returns it. A
    finding a prior rule modulated (an ``evidence_policy`` knob) is left alone."""
    findings = [
        c
        for c in changes
        if c.kind is ChangeKind.LINK_EXPORT_POLICY_CHANGED
        and c.effective_verdict is None
    ]
    if not findings:
        return changes
    platform = _exports_read(old)
    if platform is None or platform != _exports_read(new):
        return changes
    if not (_library_link_known(old) and _library_link_known(new)):
        return changes
    for change in findings:
        change.effective_verdict = Verdict.COMPATIBLE
        change.modulation_rule = EXPORTS_COMPARED_RULE
        change.modulation_reason = EXPORTS_COMPARED_REASON
    return changes
