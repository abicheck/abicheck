# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The knowledge-pack rule shape and its strict loader (ADR-098 D1, D3, D8).

The loader checks structure only: field names, types, closed vocabularies.
Whether a rule agrees with the ChangeKind catalog is :mod:`.validation`'s job.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from typing import Any, Final

from abicheck.model.change_catalog.observability import (
    EvidenceConfig,
    EvidenceSource,
)
from abicheck.model.execution_cache import memoized

SCHEMA_VERSION: Final = 1

#: Exactly one of these keys forms a rule's trigger (ADR-098 D3).
TRIGGER_FORMS: Final = frozenset(
    {"flag_delta", "toolchain_delta", "finding_signature", "surface"}
)
#: The only single-operand form; it may feed the hazard lint alone.
SINGLE_OPERAND_FORMS: Final = frozenset({"surface"})
CONSUMER_OUTCOMES: Final = frozenset(
    {"none", "link_failure", "load_failure", "runtime_divergence"}
)
CONDITION_KEYS: Final = frozenset(
    {"compiler", "platform", "arch", "language", "surface_has"}
)
RULE_KEYS: Final = frozenset(
    {"id", "trigger", "conditions", "predicts", "observable_at", "oracle", "remedy"}
)


_WITNESS_KEYS: Final = frozenset({"receipt", "family", "version", "probe"})


def _check_flag_delta(body: Mapping[str, Any], where: str) -> None:
    """A flag_delta names its option and, optionally, every spelling of it.

    ``build_options`` are the keys under which build data records the option
    (``struct_packing`` for ``-fpack-struct``); a recorded change to one of
    them is what triggers the rule's prediction.
    """
    flag = body.get("flag")
    if not isinstance(flag, str) or not flag.startswith("-"):
        raise KnowledgePackError(f"{where}: flag_delta needs a flag starting with '-'")
    spellings = body.get("spellings", [flag])
    if (
        not isinstance(spellings, list)
        or not all(isinstance(s, str) and s.startswith("-") for s in spellings)
        or flag not in spellings
    ):
        raise KnowledgePackError(
            f"{where}: flag_delta spellings must be options and include the flag"
        )
    options = body.get("build_options", [])
    if not isinstance(options, list) or not all(
        isinstance(o, str) and o for o in options
    ):
        raise KnowledgePackError(
            f"{where}: flag_delta build_options must be non-empty option keys"
        )


class KnowledgePackError(ValueError):
    """The pack or one of its rules is malformed."""


@dataclass(frozen=True, slots=True)
class CompilerRange:
    """A compiler family and the version range a rule is declared for.

    ``None`` bounds are open. The declared range may be wider than what the
    witnesses cover; the gap is reported as extrapolation (D8), never as
    witnessed.
    """

    family: str
    min_version: tuple[int, ...] | None = None
    max_version: tuple[int, ...] | None = None


@dataclass(frozen=True, slots=True)
class Witness:
    """One abiforge observation backing a rule (D2): receipt id + toolchain."""

    receipt: str
    family: str
    version: tuple[int, ...]
    probe: str = ""


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    trigger_form: str
    trigger: Mapping[str, Any]
    compilers: tuple[CompilerRange, ...]
    conditions: Mapping[str, tuple[str, ...]]
    predicts: tuple[str, ...]
    observable_at: tuple[EvidenceConfig, ...]
    consumer_outcome: str
    witnesses: tuple[Witness, ...]
    remedy: str = ""


@dataclass(frozen=True, slots=True)
class KnowledgePack:
    schema_version: int
    pack_digest: str
    rules: tuple[Rule, ...]

    def by_id(self, rule_id: str) -> Rule:
        for rule in self.rules:
            if rule.id == rule_id:
                return rule
        raise KeyError(rule_id)


@memoized
def parse_version(text: str) -> tuple[int, ...]:
    """Dotted numeric version. Callers pass a ``str`` (the memo needs a hashable key)."""
    if not isinstance(text, str):
        raise KnowledgePackError(f"version must be a string: {text!r}")
    parts = text.strip().split(".")
    if not text.strip() or not all(p.isdigit() for p in parts):
        raise KnowledgePackError(f"not a dotted numeric version: {text!r}")
    return tuple(int(p) for p in parts)


@memoized
def parse_config(text: str) -> EvidenceConfig:
    """``"{B,H}"`` -> frozenset of atoms; level aliases such as ``L3`` are refused."""
    body = text.strip()
    if not (body.startswith("{") and body.endswith("}")):
        raise KnowledgePackError(f"evidence configuration must be '{{...}}': {text!r}")
    atoms = [a.strip() for a in body[1:-1].split(",") if a.strip()]
    if not atoms:
        raise KnowledgePackError(f"empty evidence configuration: {text!r}")
    try:
        return frozenset(EvidenceSource(a) for a in atoms)
    except ValueError:
        raise KnowledgePackError(
            f"{text!r}: use evidence atoms {sorted(s.value for s in EvidenceSource)}, "
            "not level aliases"
        ) from None


def rules_digest(rules: Sequence[Mapping[str, Any]]) -> str:
    """Content digest of the rule list; the committed pack must carry it."""
    canonical = json.dumps(list(rules), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def _str_tuple(value: Any, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise KnowledgePackError(f"{where}: expected a list of strings")
    return tuple(value)


def _reversed(lo: tuple[int, ...], hi: tuple[int, ...]) -> bool:
    """True when no version satisfies both bounds.

    Each bound is compared at its own precision (see ``toolchain_scope``), so
    ``min 12.3, max 12`` is a non-empty range; compare at the shared precision.
    """
    n = min(len(lo), len(hi))
    return lo[:n] > hi[:n]


def _compilers(value: Any, where: str) -> tuple[CompilerRange, ...]:
    if not isinstance(value, list):
        raise KnowledgePackError(f"{where}: expected a list")
    out = []
    for item in value:
        if not isinstance(item, dict) or set(item) - {"family", "min", "max"}:
            raise KnowledgePackError(f"{where}: entries take family/min/max")
        family = item.get("family")
        if not isinstance(family, str) or not family:
            raise KnowledgePackError(f"{where}: family is required")
        for bound in ("min", "max"):
            if bound in item and not isinstance(item[bound], str):
                raise KnowledgePackError(f"{where}: {bound} must be a version string")
        lo = parse_version(item["min"]) if "min" in item else None
        hi = parse_version(item["max"]) if "max" in item else None
        if lo is not None and hi is not None and _reversed(lo, hi):
            raise KnowledgePackError(f"{where}: min above max for {family}")
        out.append(CompilerRange(family, lo, hi))
    return tuple(out)


def _witnesses(value: Any, where: str) -> tuple[Witness, ...]:
    if not isinstance(value, list):
        raise KnowledgePackError(f"{where}: expected a list")
    out = []
    for item in value:
        keys = set(item) if isinstance(item, dict) else set()
        if not {"receipt", "family", "version"} <= keys <= _WITNESS_KEYS:
            raise KnowledgePackError(
                f"{where}: entries take receipt/family/version[/probe]"
            )
        for key in ("receipt", "family", "version"):
            if not isinstance(item[key], str) or not item[key]:
                raise KnowledgePackError(
                    f"{where}: witness {key} must be a non-empty string"
                )
        probe = item.get("probe", "")
        if not isinstance(probe, str):
            raise KnowledgePackError(f"{where}: witness probe must be a string")
        out.append(
            Witness(
                item["receipt"], item["family"], parse_version(item["version"]), probe
            )
        )
    return tuple(out)


def parse_rule(raw: Any) -> Rule:
    if not isinstance(raw, dict):
        raise KnowledgePackError("a rule must be an object")
    rid = raw.get("id")
    if not isinstance(rid, str) or not rid:
        raise KnowledgePackError("a rule needs a non-empty id")
    where = f"rule {rid}"
    if unknown := set(raw) - RULE_KEYS:
        raise KnowledgePackError(f"{where}: unknown keys {sorted(unknown)}")
    trigger = raw.get("trigger")
    if (
        not isinstance(trigger, dict)
        or len(trigger) != 1
        or not set(trigger) <= TRIGGER_FORMS
    ):
        raise KnowledgePackError(
            f"{where}: trigger takes exactly one of {sorted(TRIGGER_FORMS)}"
        )
    ((form, body),) = trigger.items()
    if not isinstance(body, dict):
        raise KnowledgePackError(f"{where}: trigger body must be an object")
    if form == "flag_delta":
        _check_flag_delta(body, where)
    conditions = raw.get("conditions", {})
    if not isinstance(conditions, dict) or set(conditions) - CONDITION_KEYS:
        raise KnowledgePackError(f"{where}: conditions take {sorted(CONDITION_KEYS)}")
    compilers = _compilers(
        conditions.get("compiler", []), f"{where}.conditions.compiler"
    )
    plain = {
        k: _str_tuple(v, f"{where}.conditions.{k}")
        for k, v in conditions.items()
        if k != "compiler"
    }
    if form in SINGLE_OPERAND_FORMS and not plain.get("surface_has"):
        raise KnowledgePackError(
            f"{where}: a surface trigger needs conditions.surface_has"
        )
    oracle = raw.get("oracle")
    if not isinstance(oracle, dict) or set(oracle) != {"consumer_outcome", "witnesses"}:
        raise KnowledgePackError(
            f"{where}: oracle takes consumer_outcome and witnesses"
        )
    outcome = oracle["consumer_outcome"]
    if not isinstance(outcome, str) or outcome not in CONSUMER_OUTCOMES:
        raise KnowledgePackError(
            f"{where}: consumer_outcome must be one of {sorted(CONSUMER_OUTCOMES)}"
        )
    witnesses = _witnesses(oracle["witnesses"], f"{where}.oracle.witnesses")
    if not witnesses:
        raise KnowledgePackError(f"{where}: no rule ships without a witness")
    predicts = _str_tuple(raw.get("predicts"), f"{where}.predicts")
    configs = tuple(
        parse_config(c)
        for c in _str_tuple(raw.get("observable_at", []), f"{where}.observable_at")
    )
    if predicts and not configs:
        raise KnowledgePackError(
            f"{where}: a rule that predicts kinds needs observable_at"
        )
    remedy = raw.get("remedy", "")
    if not isinstance(remedy, str):
        raise KnowledgePackError(f"{where}: remedy must be a string")
    return Rule(
        rid, form, body, compilers, plain, predicts, configs, outcome, witnesses, remedy
    )


def flag_spellings(pack: KnowledgePack, predicting: frozenset[str]) -> frozenset[str]:
    """Every spelling of a flag_delta option whose rule predicts a kind in *predicting*.

    ``predicting`` holds ``ChangeKind`` names. A rule that predicts nothing
    (a witnessed non-effect) contributes no spelling.
    """
    out: set[str] = set()
    for rule in pack.rules:
        if rule.trigger_form == "flag_delta" and predicting & set(rule.predicts):
            out.update(rule.trigger.get("spellings", [rule.trigger["flag"]]))
    return frozenset(out)


def parse_pack(raw: Any) -> KnowledgePack:
    if not isinstance(raw, dict) or set(raw) != {
        "schema_version",
        "pack_digest",
        "rules",
    }:
        raise KnowledgePackError("pack takes schema_version, pack_digest and rules")
    if raw["schema_version"] != SCHEMA_VERSION:
        raise KnowledgePackError(
            f"unsupported pack schema_version {raw['schema_version']!r}"
        )
    if not isinstance(raw["rules"], list):
        raise KnowledgePackError("rules must be a list")
    if raw["pack_digest"] != rules_digest(raw["rules"]):
        raise KnowledgePackError(
            "pack_digest does not match the rules; regenerate the pack"
        )
    rules = tuple(parse_rule(r) for r in raw["rules"])
    ids = [r.id for r in rules]
    if len(ids) != len(set(ids)):
        raise KnowledgePackError("duplicate rule ids")
    return KnowledgePack(SCHEMA_VERSION, raw["pack_digest"], rules)


@memoized
def load_pack() -> KnowledgePack:
    """Load the committed pack shipped inside the package (read once per process)."""
    text = (
        resources.files(__package__).joinpath("pack.json").read_text(encoding="utf-8")
    )
    return parse_pack(json.loads(text))
