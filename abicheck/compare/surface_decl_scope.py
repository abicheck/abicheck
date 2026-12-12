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

"""Declaration-level scope rules of ADR-096's coverage classification.

Each predicate reads only facts the difference's own record carries, so an
unknown fact is never taken as the negative that would exclude it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from abicheck.compare.surface_delta import SurfaceDifference
from abicheck.compare.surface_names import name_key, strip_return_type
from abicheck.demangle import demangle


def _fact_value(record: Mapping[str, Any], name: str) -> Any:
    fact = record.get(name)
    if not isinstance(fact, Mapping) or fact.get("status") != "present":
        return None
    return fact.get("value")


_DEPRECATION_FIELDS = frozenset({"deprecated", "deprecated_fact.value"})


def is_deprecation_message_change(diff: SurfaceDifference) -> bool:
    """Both sides deprecated, only the message text differs."""
    return (
        diff.field_path in _DEPRECATION_FIELDS
        and isinstance(diff.old, str)
        and isinstance(diff.new, str)
        and bool(diff.old.strip())
        and bool(diff.new.strip())
    )


def is_hidden_unexported_declaration(diff: SurfaceDifference) -> bool:
    """A whole function or variable record on one side only that the header
    backend resolved to ``hidden``, that the binary does not export, and
    that no public-contract evidence places in the surface.

    All three facts are required and read from the record itself: an
    unknown export or contract fact is never taken as a negative."""
    if diff.field_path or diff.entity[:2] not in (
        ("declarations", "functions"),
        ("declarations", "variables"),
    ):
        return False
    if (diff.old is None) == (diff.new is None):
        return False
    record = diff.new if diff.old is None else diff.old
    if not isinstance(record, Mapping) or record.get("visibility") != "hidden":
        return False
    if _fact_value(record, "binary_exported_fact") is not False:
        return False
    return _fact_value(record, "in_public_contract_fact") is not True


def is_unemitted_inline_instantiation(diff: SurfaceDifference) -> bool:
    """A whole inline, unexported function record of a template instance
    (a function template's, or a member of a class template
    specialization's) on one side only.

    An inline template instance is emitted by every consumer that uses it:
    its object code leaving or joining this library changes no consumer,
    and the template itself is still compared as a declaration."""
    if diff.field_path or diff.entity[:2] != ("declarations", "functions"):
        return False
    if (diff.old is None) == (diff.new is None) or len(diff.entity) < 3:
        return False
    record = diff.new if diff.old is None else diff.old
    if not isinstance(record, Mapping):
        return False
    if _fact_value(record, "is_inline_fact") is not True:
        return False
    if _fact_value(record, "binary_exported_fact") is not False:
        return False
    label = diff.entity[2]
    text = demangle(label) if label.startswith("_Z") else None
    if not text or text == label:
        return False
    return any("<" in part for part in name_key(strip_return_type(text)))


__all__ = [
    "is_deprecation_message_change",
    "is_hidden_unexported_declaration",
    "is_unemitted_inline_instantiation",
]
