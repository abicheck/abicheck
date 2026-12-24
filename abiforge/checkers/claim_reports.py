# SPDX-License-Identifier: Apache-2.0
"""Read abicheck findings as :class:`abiforge.model.claims.Claim`.

One reader per rendering, so the same finding can be compared across the raw
detector output, the classified result, JSON and SARIF.
"""

from __future__ import annotations

import contextlib
import io
import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.model.claims import Claim

if TYPE_CHECKING:
    from abicheck.checker_types import DiffResult
    from abicheck.model.change import Change


def compare_libraries(
    old: tuple[Path, Sequence[Path]],
    new: tuple[Path, Sequence[Path]],
) -> DiffResult:
    """One comparison of (library, headers) pairs through the public request API.

    The same route ``abicheck compare`` takes, so the claims judged here are
    the ones a user reads. ``checker.compare`` on two snapshots is not: it
    leaves out the public-surface resolution of the request workflow. The header
    language is left to abicheck, because the command line has no option for it.
    """
    from abicheck.service import CompareRequest, InputSpec, run_compare_request

    # The "no headers provided" notice is per operand. The report states the
    # same limitation, and a refusal still raises.
    with contextlib.redirect_stderr(io.StringIO()):
        return run_compare_request(
            CompareRequest(
                *(
                    InputSpec(path=library, headers=tuple(headers))
                    for library, headers in (old, new)
                ),
            )
        ).diff


def to_report(result: DiffResult) -> dict[str, Any]:
    from abicheck.report.diff_report import to_json

    report: dict[str, Any] = json.loads(to_json(result))
    return report


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _slot(field_name: object, index: object) -> str:
    if isinstance(field_name, str) and field_name:
        return field_name
    return str(index) if type(index) is int else ""


def from_changes(changes: Iterable[Change]) -> tuple[Claim, ...]:
    """Typed findings. Before classification they carry no decision."""
    return tuple(
        Claim(
            c.kind.value,
            c.symbol,
            _slot(c.field_name, c.parameter_index),
            _text(c.old_value),
            _text(c.new_value),
            c.compatibility_decision.value if c.compatibility_decision else None,
        )
        for c in changes
    )


def from_json(report: dict[str, Any]) -> tuple[Claim, ...]:
    return tuple(
        Claim(
            c["kind"],
            c["symbol"],
            _slot(c.get("field_name"), c.get("parameter_index")),
            _text(c.get("old_value")),
            _text(c.get("new_value")),
            c.get("compatibility_decision"),
            c.get("finding_id", ""),
            tuple(c.get("affected_symbols") or ()),
        )
        for c in report["changes"]
    )


def from_sarif(log: dict[str, Any]) -> tuple[Claim, ...]:
    """SARIF results. The format has no member or parameter position field.

    A result about the run itself, such as missing evidence, has a rule of its
    own and no symbol. A finding without one is malformed and raises.
    """
    from abicheck.model.change_catalog.kinds import ChangeKind

    kinds = {kind.value for kind in ChangeKind}
    claims = []
    for run in log["runs"]:
        for result in run["results"]:
            facts = result.get("properties", {})
            if "symbol" not in facts:
                if result["ruleId"] in kinds:
                    raise ValueError(f"SARIF finding without a symbol: {result}")
                continue
            claims.append(
                Claim(
                    result["ruleId"],
                    facts["symbol"],
                    _slot(facts.get("fieldName"), facts.get("parameterIndex")),
                    _text(facts.get("oldValue")),
                    _text(facts.get("newValue")),
                    facts.get("compatibilityDecision"),
                )
            )
    return tuple(claims)
