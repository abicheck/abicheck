# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Witnessed compatibility knowledge pack (ADR-098).

abiforge generates ``pack.json`` from its receipts; abicheck reads it here.
This package owns the pack's shape, its loader and its catalog validation.
Nothing in it creates, removes or reclassifies an observed change (ADR-098 D4).
"""

from __future__ import annotations

from abicheck.model.knowledge.rules import (
    KnowledgePack,
    KnowledgePackError,
    Rule,
    Witness,
    flag_spellings,
    load_pack,
    parse_pack,
)
from abicheck.model.knowledge.toolchain_scope import ToolchainScope, toolchain_scope
from abicheck.model.knowledge.validation import validate_pack

__all__ = [
    "KnowledgePack",
    "KnowledgePackError",
    "Rule",
    "ToolchainScope",
    "Witness",
    "flag_spellings",
    "load_pack",
    "parse_pack",
    "toolchain_scope",
    "validate_pack",
]
