# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""What a finding means and what to do about it (ADR-099).

The one place that turns a ``Change`` into the three things every report format
says about it:

* the **consequence** (:func:`consequence_for`): the kind's impact text, unless
  this run's evidence graded the finding below the kind's default. Impact texts
  describe the default case ("already-built consumers fail to load"), so such a
  finding states the reason for its grade instead of a failure that was ruled out;
* the **consumer's step** (:func:`consumer_action_for`);
* the **maintainer's remedy** (:func:`maintainer_action_for`).

A verdict changed by the user's policy is not a fact about the library. It
changes the step a report asks for only where the finding was accepted as
compatible, and never changes the consequence.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from ..model.change_catalog.assembled import REGISTRY
from ..model.change_catalog.guidance import GUIDANCE, ConsumerAction
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.evidence_status import EvidenceStatus
from .classification import impact_caveat_for, impact_for
from .severity import IssueCategory

__all__ = [
    "CONSUMER_STEPS",
    "REASON_TEXT",
    "VERDICT_RANK",
    "consequence_for",
    "consumer_action_for",
    "evidence_downgrade",
    "maintainer_action_for",
    "step_text",
]

#: Severity order of the technical verdicts.
VERDICT_RANK: Mapping[Verdict, int] = MappingProxyType(
    {
        Verdict.NO_CHANGE: 0,
        Verdict.COMPATIBLE: 0,
        Verdict.COMPATIBLE_WITH_RISK: 1,
        Verdict.API_BREAK: 2,
        Verdict.BREAKING: 3,
    }
)

#: The consumer's step as a sentence, for the formats people read.
CONSUMER_STEPS: Mapping[ConsumerAction, str] = MappingProxyType(
    {
        ConsumerAction.REBUILD: "Consumers must rebuild against the new version.",
        ConsumerAction.RECOMPILE: "Consumers must recompile to pick up the change.",
        ConsumerAction.CHANGE_SOURCE: (
            "Consumers that use it must change their source; rebuilding alone "
            "is not enough."
        ),
        ConsumerAction.CHECK_DEPLOYMENT: "Consumers should check their target systems.",
        ConsumerAction.CHECK_USAGE: "Consumers should check how they use it.",
        ConsumerAction.REVIEW: "",
        ConsumerAction.NONE: "",
    }
)

#: Prose for the ``modulation_reason`` values that are codes, not sentences.
REASON_TEXT: Mapping[str, str] = MappingProxyType(
    {
        "declaration_never_exported": (
            "neither version of the library exports it, so no built consumer links to it"
        ),
        "consumer-internal-use": (
            "the other library uses the type only inside its own code"
        ),
        "opaque-definition-published": (
            "no consumer of the old library could see or depend on the layout"
        ),
        "no-enum-in-compared-surface": "the compared public headers declare no enum",
        "opaque-by-construction": (
            "consumers only hold a pointer to the type and never see its layout"
        ),
        "pimpl-impl-hidden": (
            "only the hidden implementation type changed; consumers never see its layout"
        ),
    }
)

#: Consequence and remedy for a downgrade that has a more exact story than its
#: reason alone, by ``modulation_rule``.
_RULE_CONSEQUENCE: Mapping[str, str] = MappingProxyType(
    {
        "func_removed.export_kept": (
            "The declaration is gone from the public headers, but the library "
            "still exports the symbol. Built consumers keep working; source that "
            "uses it no longer compiles."
        ),
        "signature.old_version_kept": (
            "The new signature is a new default symbol version, and the old "
            "version is still defined. Built consumers keep working; source "
            "that uses the function meets the new signature when it is compiled "
            "again."
        ),
        "opaque-definition-published": (
            "Built consumers and existing source keep working: they never saw the "
            "layout. New consumers can now embed the type or read its fields, so "
            "every later change of its size or fields is a break."
        ),
        "retype.qualifier-behind-pointer": (
            "Built consumers keep working, because the pointer and every call are "
            "the same. Source that stores a differently qualified pointer or "
            "registers a callback of the old type may no longer compile."
        ),
        "retype.void-pointer": (
            "Built consumers keep working, because every object pointer is passed "
            "the same way. Direct calls compile; a stored pointer to the function "
            "has another type."
        ),
        "retype.array-bound": (
            "Built consumers keep working, because the exported array is the same "
            "object. Source can take its size only while the bound is declared."
        ),
        "var_removed.export_kept": (
            "The declaration is gone from the public headers, but the library "
            "still exports an object of the same kind and size. Built consumers "
            "keep working; source that names the variable no longer compiles."
        ),
    }
)
_RULE_REMEDY: Mapping[str, str] = MappingProxyType(
    {
        "func_removed.export_kept": (
            "Put the declaration back in the public header, marked deprecated, "
            "until the next major version."
        ),
        "signature.old_version_kept": (
            "Keep the old version defined for as long as built consumers use it, "
            "and mention the new signature in the release notes."
        ),
        "var_removed.export_kept": (
            "Put the declaration back in the public header, marked deprecated, "
            "until the next major version."
        ),
    }
)

_NOTHING_TO_FIX = "Nothing has to be fixed; mention the change in the release notes."


def _kind_of(change: object) -> ChangeKind | None:
    kind = getattr(change, "kind", None)
    return kind if isinstance(kind, ChangeKind) else None


def evidence_downgrade(change: object) -> Verdict | None:
    """The verdict this run's evidence lowered *change* to, or ``None``.

    An evidence rule records why (``modulation_rule``/``modulation_reason``). A
    grade without a reason comes from the user's own evidence policy ceiling, and
    ``--policy``/``reclassify:`` never set the field, so neither shows here.
    """
    kind = _kind_of(change)
    graded = getattr(change, "effective_verdict", None)
    meta = REGISTRY.get(kind.value) if kind is not None else None
    if meta is None or not isinstance(graded, Verdict):
        return None
    if not (
        getattr(change, "modulation_rule", None)
        or getattr(change, "modulation_reason", None)
    ):
        return None
    return graded if VERDICT_RANK[graded] < VERDICT_RANK[meta.default_verdict] else None


def _reason(change: object) -> str:
    raw = str(getattr(change, "modulation_reason", None) or "").strip().rstrip(".")
    if raw in REASON_TEXT:
        return REASON_TEXT[raw]
    if len(raw.split()) < 2:  # empty, or a one-word reason code
        return (
            "the evidence in this run does not support the usual grading of this change"
        )
    return raw


def consequence_for(
    change: object, evidence_status: EvidenceStatus | None = None
) -> str:
    """What *change* means for consumers, or ``""`` for a value with no kind."""
    kind = _kind_of(change)
    if kind is None:
        return ""
    graded = evidence_downgrade(change)
    if graded is None:
        return impact_for(kind, evidence_status)
    exact = _RULE_CONSEQUENCE.get(str(getattr(change, "modulation_rule", None) or ""))
    if exact:
        return exact
    reason = _reason(change)
    if graded is Verdict.API_BREAK:
        return (
            f"Built consumers are not affected: {reason}. "
            "Source that uses the old form may no longer compile."
        )
    if graded is Verdict.COMPATIBLE_WITH_RISK:
        text = (
            f"Not confirmed as a break: {reason}. If it does apply: {impact_for(kind)}"
        )
        caveat = impact_caveat_for(evidence_status)
        return f"{text} {caveat}" if caveat else text
    return f"No effect on consumers is expected: {reason}."


def consumer_action_for(
    kind: ChangeKind, verdict: Verdict, category: IssueCategory
) -> ConsumerAction:
    """The step a consumer has to take for a *kind* finding graded *verdict*.

    ``COMPATIBLE`` never asks for work. Above that the kind decides, because
    "is a rebuild enough?" depends on what changed, not on how severe it is; the
    grade only rules out a step that does not fit it.
    """
    if VERDICT_RANK[verdict] == 0:
        # An informational outcome (ADR-078) records that nothing changed.
        done = category in (IssueCategory.ADDITION, IssueCategory.INFORMATIONAL)
        return ConsumerAction.NONE if done else ConsumerAction.REVIEW
    entry = GUIDANCE.get(kind.value)
    step = entry.consumer if entry is not None else ConsumerAction.CHECK_USAGE
    checks = (ConsumerAction.CHECK_DEPLOYMENT, ConsumerAction.CHECK_USAGE)
    if step in (ConsumerAction.REVIEW, ConsumerAction.NONE):
        # Compatible by default and raised by policy: the facts still ask for
        # no change, only for a look at how the entity is used.
        return ConsumerAction.CHECK_USAGE
    if verdict is Verdict.COMPATIBLE_WITH_RISK and step not in checks:
        return ConsumerAction.CHECK_USAGE
    if verdict is Verdict.API_BREAK and step is ConsumerAction.REBUILD:
        # Built consumers keep working, so what breaks is the source.
        return ConsumerAction.CHANGE_SOURCE
    return step


def maintainer_action_for(change: object) -> str:
    """The remedy for whoever maintains the library, or ``""`` with no kind."""
    kind = _kind_of(change)
    entry = GUIDANCE.get(kind.value) if kind is not None else None
    if entry is None:
        return ""
    if evidence_downgrade(change) is Verdict.COMPATIBLE:
        return _NOTHING_TO_FIX
    rule = str(getattr(change, "modulation_rule", None) or "")
    return _RULE_REMEDY.get(rule, entry.maintainer)


def step_text(change: object, action: ConsumerAction) -> str:
    """Maintainer remedy, then the consumer's step, as one passage."""
    return " ".join(
        part for part in (maintainer_action_for(change), CONSUMER_STEPS[action]) if part
    )
