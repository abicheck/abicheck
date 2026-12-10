"""The judgement abiforge asks of a checker: the narrow seam every adapter implements.

A checker under test answers one question for an old/new pair of snapshots:
:class:`Judgement`, which carries the verdict, the finding kinds, the kinds
whose downgrade it disclosed and each finding attributed to its entity. The
harness and the run modules depend on this protocol, never on a checker's
own types. ``checkers/abicheck.py`` implements it for abicheck.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, TypedDict, TypeVar, runtime_checkable

from abiforge.model.finding import Finding

S = TypeVar("S", contravariant=True)
SurfaceDiagnostic = Literal["edit", "no-op"]


class SurfaceResidual(TypedDict, total=False):
    """Diagnostic receipt. A failed measurement carries an error instead of counts."""

    differences: int
    explained: int
    out_of_scope: int
    unexplained: int
    out_of_scope_by_reason: dict[str, int]
    details: list[dict[str, object]]
    error: str


@dataclass(frozen=True)
class Judgement:
    """One checker's answer for an old/new pair.

    ``verdict`` is the checker's verdict name (``REFUSED`` when it refuses to
    compare, with the refusal's error type in ``kinds``); ``kinds`` are the
    finding kinds it reports; ``disclosed`` the kinds it reported with a
    disclosed downgrade; ``findings`` each reported change with its entity
    (and, judged under a contract, its contract relevance).
    """

    verdict: str
    kinds: frozenset[str]
    disclosed: frozenset[str]
    findings: tuple[Finding, ...]
    #: The exports the checker could not place in either side's public
    #: contract (the larger side's count); None when it states no such count.
    unresolved_exports: int | None = None
    surface_residual: SurfaceResidual | None = None


@runtime_checkable
class Checker(Protocol[S]):
    """A checker under test: judges an old/new pair of its own snapshots."""

    def judge(self, old: S, new: S, *, contract: str | None = None) -> Judgement:
        """*contract* names the public contract to judge under (``public``);
        None judges as the checker does by default."""
        ...
