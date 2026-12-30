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

"""Cross-generation operand handling for one comparison (ADR-062 D2).

Joins the storage-owned generation stamp
(:func:`~abicheck.storage.generation_migrations.extractor_generation_of`)
with the policy-owned demotion
(:func:`~abicheck.policy.generation_drift_demotion.demote_generation_spelling_drift`),
and owns the opt-in ``--require-same-generation`` refusal.
"""

from __future__ import annotations

from ..model.change import Change
from ..model.snapshot import AbiSnapshot
from ..policy.alignment_generation_drift import demote_pre74_builtin_alignment_drift
from ..policy.bitfield_generation_drift import (
    demote_gcc_byte_bitfield_drift,
    demote_legacy_bit_offset_drift,
)
from ..policy.comparison_deletion_generation_drift import (
    qualify_comparison_deletion_drift,
)
from ..policy.conversion_specifier_generation_drift import (
    qualify_conversion_specifier_drift,
)
from ..policy.generation_drift_demotion import (
    demote_erased_extent_drift,
    demote_generation_spelling_drift,
    demote_old_callable_type_drift,
    demote_restrict_depth_drift,
)
from ..policy.pe_export_generation_drift import qualify_pe_export_reclassification
from ..policy.retired_function_drift import demote_retired_function_drift
from ..policy.specialization_chain_drift import demote_specialization_chain_drift
from ..storage.generation_migrations import (
    erased_extents_restored_between,
    extractor_generation_of,
    pending_extent_shift,
    retired_function_prefixes_between,
)

__all__ = [
    "demote_cross_generation_drift",
    "generation_mismatch_message",
    "operand_extractor_generations",
]


def operand_extractor_generations(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[int, int]:
    """``(old, new)`` extractor generations; a live dump reads as current and
    an unstated stamp as 0."""
    return (
        extractor_generation_of(old.fact_generations),
        extractor_generation_of(new.fact_generations),
    )


def _extent_generation(snapshot: AbiSnapshot, generation: int) -> int:
    """The generation whose array extents *snapshot* carries: a castxml
    snapshot whose extents were already rewritten on load
    (``storage/castxml_array_migration.py``) owes no extent shift, so a real
    ``[N]`` -> ``[N + 1]`` resize against it is not demoted as drift."""
    if snapshot.ast_producer == "castxml" and snapshot.spellings_generation:
        return max(generation, snapshot.spellings_generation)
    return generation


def demote_cross_generation_drift(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    # Identical stamps (the common case: two live dumps, both ``None``) are
    # one extractor generation by construction -- skip resolving them, which
    # ran once per compared pair (per package member) for a known no-op.
    if old.fact_generations == new.fact_generations:
        return changes
    old_generation, new_generation = operand_extractor_generations(old, new)
    qualify_pe_export_reclassification(
        changes, old, new, old_generation, new_generation
    )
    qualify_comparison_deletion_drift(changes, old, new, old_generation, new_generation)
    qualify_conversion_specifier_drift(
        changes, old, new, old_generation, new_generation
    )
    demote_old_callable_type_drift(changes, old, new, old_generation, new_generation)
    changes = demote_generation_spelling_drift(
        changes,
        old,
        old_generation,
        new_generation,
        extent_shift=pending_extent_shift(
            _extent_generation(old, old_generation),
            _extent_generation(new, new_generation),
        ),
    )
    changes = demote_erased_extent_drift(
        changes,
        old,
        new,
        old_generation,
        new_generation,
        restored=erased_extents_restored_between(old_generation, new_generation),
    )
    changes = demote_restrict_depth_drift(
        changes, old, new, old_generation, new_generation
    )
    changes = demote_gcc_byte_bitfield_drift(
        changes, old, new, old_generation, new_generation
    )
    demote_legacy_bit_offset_drift(changes, old, new, old_generation, new_generation)
    demote_specialization_chain_drift(changes, old, new, old_generation, new_generation)
    changes = demote_pre74_builtin_alignment_drift(
        changes, old, new, old_generation, new_generation
    )
    return demote_retired_function_drift(
        changes,
        retired_function_prefixes_between(old_generation, new_generation),
        old_generation,
        new_generation,
    )


def generation_mismatch_message(old: AbiSnapshot, new: AbiSnapshot) -> str | None:
    """The ``--require-same-generation`` usage error, or ``None`` when both
    operands were extracted by the same extractor generation."""
    old_generation, new_generation = operand_extractor_generations(old, new)
    if old_generation == new_generation:
        return None

    def _label(generation: int) -> str:
        return str(generation) if generation else "unstated (pre-stamp)"

    return (
        "--require-same-generation: the operands were extracted by different "
        f"extractor generations (old {_label(old_generation)}, new "
        f"{_label(new_generation)}); re-dump baseline with this abicheck "
        "build before comparing"
    )
