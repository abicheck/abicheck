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

"""ABICC full-parity type/variable detectors: global data value changes,
struct/union kind transitions, reserved-field use, and removed const
overloads (``Global_Data_Value_Changed``/``StructToUnion``/
``Used_Reserved_Field``/``Removed_Const_Overload`` in ABICC's own vocabulary).

Split out of ``diff_types.py`` to stay under its line-count cap — a genuine
leaf module (must not import from ``diff_types`` at all, to avoid an import
cycle: ``diff_types.py`` imports these detectors back for registration).
``_is_abi_surface_type``/``_directly_referenced``/``RESERVED_FIELD``
were originally private to ``diff_types.py``; an earlier version of this
split imported them back function-locally, which the AI-readiness
import-cycle-growth check correctly flagged as a real cycle in the static
import graph even though it never deadlocks at runtime — fixed by promoting
them to their own leaf module, ``diff_types_surface.py``, that both
``diff_types.py`` and this module import at the ordinary top level.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable

from .compare.overload_set_key import function_overload_set_key
from .compare.public_surface import reconciled_variable_surfaces
from .compare.template_surface import (
    qualified_name_lookup,
    reconciled_abi_visible_functions,
)
from .compare.variable_names import qualified_variable_name
from .detector_registry import registry
from .diff_helpers import (
    lookup_matched_type as _lookup_matched_type,
    make_change,
)
from .diff_types_surface import (
    RESERVED_FIELD,
    surface_type_maps,
)
from .model import AbiSnapshot, Function, TypeField, Variable
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind
from .model.identity import EntityKind
from .model.semantic_ir_legacy_adapter import render_display_name_or_leaf


def _resolved_literal_initializers(snapshot: AbiSnapshot) -> dict[str, tuple[str, str]]:
    """Unambiguous constant evidence, keyed by the qualified variable name."""
    if not snapshot.from_headers or snapshot.semantic_ir is None:
        return {}
    values: dict[str, tuple[str, str]] = {}
    seen: set[str] = set()
    for occurrence, entity in snapshot.semantic_ir.occurrences.items():
        if occurrence.entity_id.kind is not EntityKind.CONSTANT:
            continue
        name = render_display_name_or_leaf(occurrence.entity_id)
        value = entity.resolved_literal_value()
        if name in seen:
            values.pop(name, None)
        elif value is not None:
            values[name] = value
        seen.add(name)
    return values


@registry.detector("var_values")
def _diff_var_values(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Detect global data value changes (ABICC: Global_Data_Value_Changed).

    When a global const variable's initial value changes, old binaries may
    use stale compile-time-inlined values (constant propagation).
    """
    changes: list[Change] = []
    # The shared evidence-gap-reconciled join, not a bare `public_variables`
    # pair: a promised-but-unexported variable whose captured value moved
    # from 1 to 2 reported nothing at all when only one side's run
    # established contract evidence, because the surviving pair never met
    # (Codex review, P1). See abicheck.compare.surface_reconcile.
    old_map, new_map = reconciled_variable_surfaces(old, new)
    old_literals, new_literals = (
        _resolved_literal_initializers(snapshot) for snapshot in (old, new)
    )

    for mangled, v_old in old_map.items():
        v_new = new_map.get(mangled)
        if v_new is None:
            continue
        name = qualified_variable_name(v_old.entity_id, v_old.name, mangled=mangled)
        old_value, new_value = v_old.value, v_new.value
        if (
            old_literals
            and new_literals
            and old_value is not None
            and new_value is not None
        ):
            # Use the same paired value evidence as the constant detector.
            new_name = qualified_variable_name(
                v_new.entity_id, v_new.name, mangled=mangled
            )
            if name == new_name and name in old_literals and name in new_literals:
                before, after = old_literals[name], new_literals[name]
                if before[0] == after[0]:
                    old_value, new_value = before[1], after[1]
        if old_value is not None and new_value is not None and old_value != new_value:
            changes.append(
                make_change(
                    ChangeKind.VAR_VALUE_CHANGED,
                    symbol=mangled,
                    # The qualified name, not the leaf: a class-static
                    # `K_S::K_V` is reported as `K_S::K_V` (see
                    # compare.variable_names).
                    name=name,
                    entity_id=v_old.entity_id,
                    old=repr(old_value),
                    new=repr(new_value),
                    old_value=old_value,
                    new_value=new_value,
                )
            )
        elif _initializer_bytes_changed(v_old, v_new):
            # Generation 82: both sides read the object's own section bytes.
            # Same length only -- a size change is SYMBOL_SIZE_CHANGED's
            # finding -- and never a header ``value`` compared to raw bytes.
            changes.append(
                make_change(
                    ChangeKind.VAR_VALUE_CHANGED,
                    symbol=mangled,
                    name=name,
                    entity_id=v_old.entity_id,
                    old=v_old.initializer_hex,
                    new=v_new.initializer_hex,
                    old_value=v_old.initializer_hex,
                    new_value=v_new.initializer_hex,
                )
            )
    return changes


def _initializer_bytes_changed(v_old: Variable, v_new: Variable) -> bool:
    """Both sides carry section-read bytes of one length, and they differ.

    ``None`` on either side is *not read*, so no comparison happens: a
    castxml-only side (a source-text ``init``) against a binary side (raw
    bytes) is never compared, because those two spellings are not comparable.
    """
    old_hex, new_hex = v_old.initializer_hex, v_new.initializer_hex
    if old_hex is None or new_hex is None:
        return False
    return len(old_hex) == len(new_hex) and old_hex != new_hex


@registry.detector("type_kind_changes")
def _diff_type_kind_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Detect struct↔union kind changes (ABICC: StructToUnion / DataType_Type)."""
    changes: list[Change] = []
    old_map, new_map = surface_type_maps(old, new)

    for t_old in old_map.values():
        t_new = _lookup_matched_type(old_map, new_map, t_old)
        if t_new is None:
            continue
        # Bare, not the qualified matching key — see _diff_types's comment.
        name = t_old.name
        if t_old.kind != t_new.kind:
            # Union-involving transitions are binary-breaking (layout changes);
            # struct↔class transitions are source-level only (identical ABI).
            union_involved = t_old.kind == "union" or t_new.kind == "union"
            ck = (
                ChangeKind.TYPE_KIND_CHANGED
                if union_involved
                else ChangeKind.SOURCE_LEVEL_KIND_CHANGED
            )
            changes.append(
                make_change(
                    ck,
                    symbol=name,
                    name=name,
                    old=t_old.kind,
                    new=t_new.kind,
                )
            )
    return changes


@registry.detector("reserved_fields")
def _diff_reserved_fields(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Detect reserved fields put into use (ABICC: Used_Reserved_Field).

    NOTE: Primary detection is now integrated into _diff_type_fields() which
    suppresses TYPE_FIELD_REMOVED + TYPE_FIELD_ADDED for reserved-field renames.
    This standalone detector is kept for backward compatibility but now requires
    both offset AND type match to avoid false positives (M5 fix).
    """
    changes: list[Change] = []
    old_map, new_map = surface_type_maps(old, new, records_only=True)

    for t_old in old_map.values():
        t_new = _lookup_matched_type(old_map, new_map, t_old)
        if t_new is None or t_new.is_opaque:
            continue
        # Bare, not the qualified matching key — see _diff_types's comment.
        name = t_old.name

        old_names = {f.name for f in t_old.fields}
        new_names = {f.name for f in t_new.fields}

        removed = [
            f
            for f in t_old.fields
            if f.name not in new_names and RESERVED_FIELD.matches(f.name)
        ]
        added = [
            f
            for f in t_new.fields
            if f.name not in old_names and not RESERVED_FIELD.matches(f.name)
        ]

        added_by_offset = {f.offset_bits: f for f in added if f.offset_bits is not None}
        # Fallback index by type for DWARF-only mode (no offsets)
        added_by_type: dict[str, list[TypeField]] = {}
        for f in added:
            added_by_type.setdefault(f.type, []).append(f)
        matched: set[str] = set()
        for f_old in removed:
            candidate = None
            # Primary: match by offset + type
            if f_old.offset_bits is not None:
                c = added_by_offset.get(f_old.offset_bits)
                if c is not None and f_old.type == c.type:
                    candidate = c
            # Fallback: match by type when offsets unavailable (DWARF-only)
            if candidate is None and f_old.offset_bits is None:
                for c in added_by_type.get(f_old.type, []):
                    if c.name not in matched:
                        candidate = c
                        break
            if candidate is not None:
                matched.add(candidate.name)
                changes.append(
                    make_change(
                        ChangeKind.USED_RESERVED_FIELD,
                        symbol=name,
                        name=name,
                        old=f_old.name,
                        new=candidate.name,
                        entity_id=t_old.entity_id or t_new.entity_id,
                    )
                )
    return changes


@registry.detector("const_overloads")
def _diff_const_overloads(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Detect removed const method overloads (ABICC: Removed_Const_Overload).

    A const overload removal occurs when both const and non-const versions
    existed in old, but only the non-const version remains in new. Members of
    two classes are not overloads of each other, and a const member whose symbol
    is still declared was at most respelled.
    """
    changes: list[Change] = []
    # Reconciled, not raw -- see compare/template_surface.py.
    old_funcs, new_funcs = reconciled_abi_visible_functions(old, new)

    # Group by (qualified name, param_signature) to find const/non-const pairs
    _ParamSig = tuple[str, int, str]  # (type, pointer_depth, kind)
    _GroupKey = tuple[str, tuple[_ParamSig, ...]]

    def _group_key(
        f: Function, name_of: Callable[[Function | Variable], str]
    ) -> _GroupKey:
        return (
            function_overload_set_key(f, name_of(f)),
            tuple((p.type, p.pointer_depth, p.kind.value) for p in f.params),
        )

    old_groups: dict[_GroupKey, list[Function]] = defaultdict(list)
    new_groups: dict[_GroupKey, list[Function]] = defaultdict(list)
    for snap, funcs, groups in (
        (old, old_funcs, old_groups),
        (new, new_funcs, new_groups),
    ):
        name_of = qualified_name_lookup(snap)
        for f in funcs:
            groups[_group_key(f, name_of)].append(f)

    for key, old_fns in old_groups.items():
        old_const = [
            f for f in old_fns if f.is_const and f.mangled not in new.function_map
        ]
        old_nonconst = [f for f in old_fns if not f.is_const]
        if not old_const or not old_nonconst:
            continue  # no const overload pair in old

        new_fns = new_groups.get(key, [])
        new_const = [f for f in new_fns if f.is_const]
        new_nonconst = [f for f in new_fns if not f.is_const]
        if not new_const and new_nonconst:
            # Const overload removed, non-const kept
            f_removed = old_const[0]
            changes.append(
                make_change(
                    ChangeKind.REMOVED_CONST_OVERLOAD,
                    symbol=f_removed.mangled,
                    name=f_removed.name,
                    old_value="const overload present",
                    new_value="const overload removed",
                )
            )
    return changes
