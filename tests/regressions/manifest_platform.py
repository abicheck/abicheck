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

"""Bug classes about platform-specific object and debug information.

A sibling of the ``manifest_*.py`` modules (see ``manifest.py``). Split out of
``manifest_evidence.py`` to keep that module under its test-file cap.
"""

from __future__ import annotations

from .bug_class_schema import BugClass

PLATFORM_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="platform.pdb_fieldlist_continuation_lost",
        invariant=(
            "A CodeView field list includes every member reachable through its "
            "LF_INDEX records in wire order regardless of chain length. "
            "Truncated, dangling, wrong-kind, or cyclic links fail parsing."
        ),
        fixed_by=(1876,),  # Established strict parsing of malformed continuations.
        seed_tests=("tests/test_pdb_truncation_exhaustive.py",),
        axes={
            "record": ("struct", "enum"),
            "chain": (
                "no link",
                "one link",
                "two links",
                "deep chain",
                "truncated link",
                "dangling link",
                "wrong leaf kind",
                "cycle",
            ),
            "enum value": ("inline", "numeric leaf"),
        },
    ),
    BugClass(
        id="platform.version_floor_judged_from_nothing_not_baseline",
        invariant=(
            "A newly linked provider's GLIBC_ version node is a deployment floor "
            "only above its architecture's baseline (the oldest node every glibc "
            "on that architecture provides). A node at or below the baseline "
            "raises no floor, and a floor that rises is measured from the "
            "baseline, not from no requirement. Judging a new provider's "
            "GLIBC_2.2.5 against nothing read the x86-64 baseline as a new floor "
            "(catalog case138_needed_added: COMPATIBLE became COMPATIBLE_WITH_RISK)."
        ),
        fixed_by=(2097,),
        seed_tests=("tests/test_version_floor_new_provider.py",),
        axes={"arch": ("EM_X86_64", "EM_386", "unmeasured")},
    ),
    BugClass(
        id="macho.layout_detector_blind",
        invariant=(
            "A layout detector runs on every object format whose facts it can "
            "read: a Mach-O pair yields the same VTABLE_SLOT_COUNT_CHANGED "
            "findings as the same logical change on ELF, under both fixup "
            "encodings, and a Mach-O side whose sizes were not derived is not "
            "evaluated, never a clean zero. Oracle: literal ELF sizes. Family F8."
        ),
        fixed_by=(2068,),
        seed_tests=(
            "tests/test_family_f8_macho_layout.py",
            "tests/test_macho_layout_detector.py",
        ),
        axes={
            "format": ("elf", "macho"),
            "sizes": ("grow", "shrink", "unchanged"),
            "fixup encoding": ("classic", "chained"),
        },
    ),
    BugClass(
        id="sycl.spirv_builtin_storage_class_read_as_type_change",
        invariant=(
            "A SPIR-V import's storage-class move is judged from its BuiltIn "
            "decoration, never from its name: a same-type CrossWorkgroup -> "
            "Input move of an import both images decorate with the same "
            "BuiltIn is compatible, a move against facts that did not "
            "record decorations is a named-missing-fact risk, and an "
            "undecorated import (whatever its name), a changed BuiltIn, a "
            "changed value type, an export or any other storage move stays "
            "var_type_changed. Oracle: SPIR-V spec BuiltIn numbers and "
            "hand-assembled modules. Family F4."
        ),
        fixed_by=(2334,),
        seed_tests=(
            "tests/test_sycl_spirv_builtin_storage.py",
            "tests/test_sycl_builtin_storage_icpx.py",
        ),
        public_surfaces=("cli",),
        axes={
            "builtin": tuple(
                "GlobalInvocationId GlobalOffset GlobalSize LocalInvocationId "
                "NumWorkgroups WorkgroupId WorkgroupSize NumSubgroups SubgroupId "
                "SubgroupLocalInvocationId SubgroupSize".split()
            ),
            "old evidence": (
                "decoration recorded",
                "facts without the decoration field",
            ),
            "control": (
                "ordinary import",
                "builtin-like name undecorated",
                "type changed",
                "BuiltIn changed",
                "old undecorated",
                "reverse move",
                "other storage",
                "export",
            ),
            "image": ("embedded", "standalone"),
            "operand": ("live", "stored", "gen7-shaped stored"),
        },
    ),
)
