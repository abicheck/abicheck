#!/usr/bin/env python3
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

"""L2 capability rows for aggregate, friend template, and base witnesses."""

from __future__ import annotations

from backend_capability_model import _NONE, _PARTIAL, FactRow

VARIABLE_AGGREGATE_ROW = FactRow(
    "Variable",
    "embedded_aggregate",
    _PARTIAL,
    _PARTIAL,
    note="Both parsers preserve members of supported unnamed aggregate variable types.",
)

RECORD_EXTENSION_ROWS: tuple[FactRow, ...] = (
    FactRow(
        "RecordType",
        "native_record_layout",
        _PARTIAL,
        _NONE,
        note=(
            "Supported CastXML builds report the declared argument-passing kind, "
            "virtual-base adjustments and complete-object Itanium or Microsoft "
            "vtable groups, including address points, slots and thunk adjustments."
        ),
    ),
    FactRow(
        "RecordType",
        "embedded_aggregates",
        _PARTIAL,
        _PARTIAL,
        note="Both parsers preserve supported named members of embedded aggregates.",
    ),
    FactRow(
        "RecordType",
        "anonymous_aggregates",
        _PARTIAL,
        _PARTIAL,
        note="Both frontends record supported injected anonymous-aggregate groups.",
    ),
    FactRow(
        "RecordType",
        "cxx_friend_templates",
        _PARTIAL,
        _PARTIAL,
        note="Clang reads supported class-template grants from JSON. CastXML reads friend template references when the XML producer reports them.",
    ),
    FactRow(
        "RecordType",
        "instantiated_base_patterns",
        _NONE,
        _PARTIAL,
        hybrid_backfilled=True,
        note="Clang resolves selected base patterns when the AST and compiler witness establish their identity.",
    ),
    FactRow(
        "RecordType",
        "witnessed_base_members",
        _NONE,
        _PARTIAL,
        hybrid_backfilled=True,
        note="Clang records public members witnessed in supported instantiated bases.",
    ),
)
