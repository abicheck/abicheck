# SPDX-License-Identifier: Apache-2.0
"""Written static assertion predicates in Clang header ASTs."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ....model.concept_constraint import ASSERTION_DEPENDENT_REFS
from .ast_inner import ast_inner
from .constraints import FunctionConstraintIndex
from .dependent_references import dependent_references, written_expression


def assertion_predicate(
    node: dict[str, Any],
    names: tuple[str, ...],
    header: str,
    index: FunctionConstraintIndex,
    span: Callable[[str, int, int], str | None],
) -> tuple[str, str] | None:
    """Read the condition only. A changed diagnostic message is not a predicate."""
    children = ast_inner(node)
    if not children or not isinstance(condition := children[0], dict):
        return None
    fingerprint = index.serialize(condition, names)
    written = written_expression(condition, header, span)
    spelling = written.strip() if written else fingerprint
    refs = dependent_references(condition, names, header, span)
    if any(ref is not None for ref in refs):
        fingerprint = ASSERTION_DEPENDENT_REFS + json.dumps((fingerprint, refs))
    return fingerprint, spelling
