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
CLANG_EXPLICIT = "clang:explicit "
CLANG_EXPLICIT_ONLY = "clang:conditional-explicit-only"
PATTERN_INVENTORY = "castxml:class-template-definitions"

REPLAY = "replay-v1 "
FUNCTION_OVERLOADS = "castxml:function-template-overloads "
CTOR_ACCESS = "template constructor access "
IMMEDIATE = "immediate "
AGGREGATE = "aggregate "
STORAGE = "storage "
WEAK = "weak binding "
LINK_NAME = "link name "

_FAMILIES = (
    REPLAY,
    CTOR_ACCESS,
    IMMEDIATE,
    AGGREGATE,
    STORAGE,
    WEAK,
    LINK_NAME,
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
    # A multi-TU merge can contain both kinds of rows. Once even one TU
    # lacks a native inventory, compare only the condition observations.
    fallback = CLANG_EXPLICIT_ONLY in table
    for key, value in table.items():
        if fallback:
            if key.startswith(CLANG_EXPLICIT):
                families[EXPLICIT][key[len(CLANG_EXPLICIT) :]] = value
            continue
        for prefix in _FAMILIES:
            if key.startswith(prefix):
                families[prefix][key[len(prefix) :]] = value
                break
    return families


def is_conditional_explicit(value: str) -> bool:
    """Recognize the conditional form of the stored explicit specifier."""
    return value.startswith("explicit(")
