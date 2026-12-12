# SPDX-License-Identifier: Apache-2.0
"""Stable namespaces in the optional CastXML source-contract snapshot fact."""

from __future__ import annotations

from collections.abc import Mapping

CONSTRAINT = "constraint "
EXPLICIT = "explicit "
RECEIVER = "receiver "
SPECIALIZATION = "specialization "
SPECIALIZATION_PATTERN = "selected pattern "
INSTANTIATION = "instantiation "
MODULE_MEMBER = "module member "
PRIMARY_TEMPLATE = "primary template "
PATTERN_INVENTORY = "castxml:class-template-definitions"

_FAMILIES = (
    CONSTRAINT,
    EXPLICIT,
    RECEIVER,
    SPECIALIZATION,
    SPECIALIZATION_PATTERN,
    INSTANTIATION,
    MODULE_MEMBER,
    PRIMARY_TEMPLATE,
)


def group_rows(table: Mapping[str, str]) -> dict[str, dict[str, str]]:
    """Decode known namespaces, leaving keys from future producers unread."""
    families: dict[str, dict[str, str]] = {prefix: {} for prefix in _FAMILIES}
    for key, value in table.items():
        for prefix in _FAMILIES:
            if key.startswith(prefix):
                families[prefix][key[len(prefix) :]] = value
                break
    return families


def is_conditional_explicit(value: str) -> bool:
    """Recognize the conditional form of the stored explicit specifier."""
    return value.startswith("explicit(")
