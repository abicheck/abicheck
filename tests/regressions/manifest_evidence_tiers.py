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
"""Bug classes where richer evidence restates a fact a weaker tier already read."""

from __future__ import annotations

from .bug_class_schema import BugClass

EVIDENCE_TIER_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="evidence.richer_tier_raises_an_unchanged_fact",
        invariant=(
            "Supplying build data or sources may add facts or refine an opaque "
            "reading; it may not raise the verdict of an edit the weaker tier "
            "already read correctly, and it may not report a change in an "
            "entity the edit left alone. Each defect read an entity's identity "
            "through something the edit moves without changing it: a default "
            "argument's add/change/remove collapsed to one API_BREAK kind, a "
            "body fingerprint keyed on a lambda's source line or on the "
            "instantiations nested in a template, a gained export read as a "
            "remapping, and a GCC-only codegen flag replayed into a clang parse "
            "that then failed outright."
        ),
        fixed_by=(2258,),
        seed_tests=(
            "tests/test_source_default_argument_semantics.py",
            "tests/test_checkout_stable_hashing.py",
            "tests/test_template_body_hash_ignores_instantiations.py",
            "tests/test_l5_producer_coverage.py",
            "tests/test_codegen_only_flag_replay.py",
            "tests/test_changekind_decision_conformance.py",
        ),
        axes={
            "edit": (
                "default argument",
                "moved lambda",
                "added instantiation",
                "outlined inline",
                "codegen flag",
            ),
            "evidence": ("{B,H}", "{B,H,BD}", "{B,H,S}"),
            "frontend": ("castxml", "clang"),
        },
    ),
)
