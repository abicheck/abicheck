"""The abicheck side of the knowledge-pack export (ADR-098).

abiforge reaches abicheck only through ``checkers/``; the exporter in
``run/knowledge_export.py`` gets the pack's schema version, digest and
validation from here.
"""

from __future__ import annotations

from typing import Any

from abicheck.model.knowledge.rules import (
    SCHEMA_VERSION,
    KnowledgePackError,
    parse_pack,
    rules_digest,
)
from abicheck.model.knowledge.validation import validate_pack

__all__ = ["SCHEMA_VERSION", "pack_problems", "rules_digest"]


def pack_problems(pack: dict[str, Any]) -> list[str]:
    """Every structural or catalog problem in *pack*; empty means it is valid."""
    try:
        return validate_pack(parse_pack(pack))
    except KnowledgePackError as exc:
        return [str(exc)]
