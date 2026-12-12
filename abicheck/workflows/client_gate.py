# SPDX-License-Identifier: Apache-2.0
"""Decide a client matrix's gate from every client's structured report.

The process exit code alone cannot tell an approved ABI/API break from a
coverage failure in the same run: an incomplete scope contributes ``1``
while a break contributes ``4``, so ``max`` hides it. This reads each
client's ``exit`` contributions, run outcome and library list, and the
expected clients and libraries come from the matrix, not from whatever
reports happen to exist.

Approval (``allow_breaking``) only changes the gate status. Verdicts,
findings and reasons in each report stay exactly as written.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

#: Exit contributions an approved break may carry. Anything else non-zero
#: (coverage, operational error, not comparable, incomplete scope, ...)
#: fails the gate in both modes.
_BREAK_CONTRIBUTIONS = frozenset({"compatibility_contribution"})
_COMPARED = frozenset(
    {
        "NO_CHANGE",
        "COMPATIBLE",
        "COMPATIBLE_WITH_RISK",
        "API_BREAK",
        "BREAKING",
        # Blocking only through ``unconfirmed_contribution`` (assurance
        # ``fail``); under ``warn`` it is a completed, non-blocking result.
        "UNCONFIRMED",
    }
)
_BREAK_VERDICTS = frozenset({"API_BREAK", "BREAKING"})
_BREAK_CODES = frozenset({2, 4})

PASS = "pass"
APPROVED_BREAK = "pass_with_approved_break"
BLOCKED_BREAK = "fail_break"
FAILED = "fail"


@dataclass(frozen=True)
class ClientGate:
    client: str
    code: int
    status: str
    verdict: str | None
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class MatrixGate:
    status: str
    code: int
    allow_breaking: bool
    clients: tuple[ClientGate, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": "abicheck.client-matrix-gate/v1",
            "status": self.status,
            "code": self.code,
            "allow_breaking": self.allow_breaking,
            "clients": [
                {
                    "client": c.client,
                    "code": c.code,
                    "status": c.status,
                    "verdict": c.verdict,
                    "problems": list(c.problems),
                }
                for c in self.clients
            ],
        }


def evaluate_client(
    name: str, code: int, report: Path, expected_libraries: frozenset[str]
) -> ClientGate:
    """Classify one client: clean pass, break-only, or failure."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ClientGate(name, code, FAILED, None, ("report missing or unreadable",))
    if not isinstance(data, dict):
        return ClientGate(name, code, FAILED, None, ("report is not a JSON object",))
    problems: list[str] = []
    decision = data.get("exit") or data.get("exit_decision") or {}
    if not isinstance(decision, dict) or decision.get("code") != code:
        problems.append(f"report exit code does not match process exit {code}")
        decision = decision if isinstance(decision, dict) else {}
    for key, value in decision.items():
        if (
            key.endswith("_contribution")
            and key not in _BREAK_CONTRIBUTIONS
            and isinstance(value, int)
            and value
        ):
            problems.append(f"{key.removesuffix('_contribution')}={value}")
    outcome = data.get("run_outcome") or {}
    if outcome.get("scope", "complete") != "complete":
        problems.append(f"scope {outcome.get('scope')}")
    if outcome.get("operational", "none") not in ("none", None):
        problems.append(f"operational {outcome.get('operational')}")
    for key in ("analysis_errors", "extraction_failures", "not_comparable_members"):
        if data.get(key):
            problems.append(key.replace("_", " "))
    # Match by canonical release identity: a config key ``libfoo.so`` and a
    # report entry for the stored member ``libfoo.so.1`` are one library.
    from .extraction import _canonical_library_key

    def _identity(name: str) -> str:
        return _canonical_library_key(Path(name))

    expected = {_identity(library): library for library in expected_libraries}
    seen: dict[str, str] = {}
    for entry in data.get("libraries") or ():
        if isinstance(entry, dict):
            seen[str(entry.get("library"))] = str(entry.get("verdict"))
    seen_identities = {_identity(library) for library in seen}
    for identity, library in sorted(expected.items()):
        if identity not in seen_identities:
            problems.append(f"library {library} not compared")
    for library, library_verdict in sorted(seen.items()):
        if _identity(library) in expected and library_verdict not in _COMPARED:
            problems.append(f"library {library} {library_verdict}")
    verdict = data.get("verdict")
    if problems:
        return ClientGate(name, code, FAILED, verdict, tuple(problems))
    if code == 0:
        return ClientGate(name, code, PASS, verdict)
    breaking = code in _BREAK_CODES and (
        verdict in _BREAK_VERDICTS or any(v in _BREAK_VERDICTS for v in seen.values())
    )
    if breaking:
        return ClientGate(name, code, BLOCKED_BREAK, verdict)
    return ClientGate(name, code, FAILED, verdict, (f"exit {code}",))


def evaluate_matrix(
    clients: Sequence[str],
    codes: Sequence[int],
    reports: Path,
    expected_libraries: Mapping[str, frozenset[str]],
    *,
    allow_breaking: bool,
) -> MatrixGate:
    """Gate the whole declared matrix (strict, or with approved breaks)."""
    results = []
    for name, code in zip(clients, codes, strict=True):
        gate = evaluate_client(
            name,
            code,
            reports / f"{name}.json",
            expected_libraries.get(name, frozenset()),
        )
        if allow_breaking and gate.status == BLOCKED_BREAK:
            gate = ClientGate(gate.client, gate.code, APPROVED_BREAK, gate.verdict)
        results.append(gate)
    statuses = {gate.status for gate in results}
    if FAILED in statuses:
        failing = [g.code for g in results if g.status == FAILED]
        code = max(max(failing), 1)
        status = FAILED
    elif BLOCKED_BREAK in statuses:
        code = max(codes)
        status = BLOCKED_BREAK
    elif APPROVED_BREAK in statuses:
        code, status = 0, APPROVED_BREAK
    else:
        code, status = 0, PASS
    return MatrixGate(status, code, allow_breaking, tuple(results))
