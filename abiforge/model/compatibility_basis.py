# SPDX-License-Identifier: Apache-2.0
"""Consumer obligations, independent of how the checker names findings.

The enclosing campaign supplies the profile, concrete inputs and raw evidence.
Keep experimental observations separate from proofs about the model.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from abiforge.model.exact import Outcome


@dataclass(frozen=True, slots=True)
class Obligation:
    contract: str
    operation: str
    subject: str
    oracle: str

    def assess(self, *, oracle_matches: bool | None, checker: Outcome) -> Assessment:
        """None means the consumer observation could not be obtained."""
        return Assessment(self, oracle_matches, checker)


@dataclass(frozen=True, slots=True)
class Assessment:
    obligation: Obligation
    oracle_matches: bool | None
    checker: Outcome

    @property
    def status(self) -> str:
        if self.oracle_matches is False:
            return "oracle-conflict"
        if self.oracle_matches is None or self.checker.status == "inconclusive":
            return "unknown"
        return self.checker.status

    def receipt(self) -> dict[str, object]:
        return {**asdict(self), "status": self.status}
