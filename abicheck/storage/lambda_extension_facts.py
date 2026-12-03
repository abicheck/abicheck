# SPDX-License-Identifier: Apache-2.0
"""Optional snapshot facts for direct lambda aliases."""

from __future__ import annotations

from typing import Any

from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["LAMBDA_CALL_KINDS", "LAMBDA_CALL_STATIC"]


def _bool_map(value: Any) -> dict[str, bool]:
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and type(v) is bool for k, v in value.items()
    ):
        raise TypeError("expected a string-to-boolean map")
    return dict(sorted(value.items()))


def _string_map(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise TypeError("expected a string-to-string map")
    return dict(sorted(value.items()))


LAMBDA_CALL_STATIC: ExtensionFact[dict[str, bool]] = ExtensionFact(
    name="abicheck.lambda_call_static",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="the staticness of lambda call operators was not observed",
    owner="ADR-062",
    encode=_bool_map,
    decode=_bool_map,
)

LAMBDA_CALL_KINDS: ExtensionFact[dict[str, str]] = ExtensionFact(
    name="abicheck.lambda_call_kinds",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="only legacy staticness may be available",
    owner="ADR-062",
    encode=_string_map,
    decode=_string_map,
)
