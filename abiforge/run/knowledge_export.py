"""Export the witnessed compatibility knowledge pack (ADR-098 D1, D2, D8).

Source rules live in ``abiforge/knowledge/rules.json``. Each witness there
names a receipt directory under ``abiforge/receipts/`` and a toolchain key of
that receipt's ``toolchains`` map, e.g. ``{"receipt": "fragments",
"toolchain": "gcc13"}``. The export resolves the key to a compiler family and
version from the receipt itself, so a rule's witnessed version span is read
from what actually ran, never typed by hand.

A witness may name a compiler ``family`` instead of a toolchain key, with a
``probe``: it then stands for every version of that family the receipt ran
(``knowledge_witness --matrix``), see :func:`expand_family`.

A witness may also name a ``probe``: the receipt must then hold an
observation of that probe on that toolchain with ``changed: true``
(``abiforge/run/knowledge_witness.py`` writes such receipts). A rule whose
witness does not resolve is dropped and reported; a rule with
``"status": "candidate"`` is never exported. The output is the committed
``abicheck/model/knowledge/pack.json``:

    python -m abiforge.run.knowledge_export            # rewrite the pack
    python -m abiforge.run.knowledge_export --check    # fail on drift
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck_knowledge import (
    SCHEMA_VERSION,
    pack_problems,
    rules_digest,
)

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "abiforge" / "knowledge" / "rules.json"
RECEIPTS = ROOT / "abiforge" / "receipts"
PACK = ROOT / "abicheck" / "model" / "knowledge" / "pack.json"

_VERSION = re.compile(r"(\d+(?:\.\d+)+)")
_FAMILY = re.compile(r"^([a-z]+)")


@dataclass
class ExportResult:
    pack: dict[str, Any]
    dropped: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)


def resolve_toolchain(receipts: Path, receipt: str, key: str) -> tuple[str, str]:
    """(family, version) of toolchain *key* as recorded in *receipt*."""
    path = receipts / receipt / "receipt.json"
    if not path.is_file():
        raise LookupError(f"receipt {receipt!r} not found")
    toolchains = json.loads(path.read_text(encoding="utf-8")).get("toolchains", {})
    if key not in toolchains:
        raise LookupError(f"receipt {receipt!r} has no toolchain {key!r}")
    family = _FAMILY.match(key)
    versions = _VERSION.findall(str(toolchains[key]))
    if family is None or not versions:
        raise LookupError(f"receipt {receipt!r} toolchain {key!r} has no version")
    # The key names the major version (``clang19``); a banner can carry other
    # dotted numbers, such as a distribution suffix (``1ubuntu1~24.04.2``).
    major = key[family.end() :]
    matching = [v for v in versions if v.split(".")[0] == major]
    return family.group(1), (matching or versions)[-1]


def check_observation(
    receipts: Path, receipt: str, toolchain: str, probe: str, outcome: str = ""
) -> None:
    """Refuse a witness unless *receipt* saw *probe* change something on *toolchain*.

    A consumer probe also ran a consumer: its result must agree with the
    rule's *outcome* (``none`` means the consumer still ran; anything else
    means it did not)."""
    data = json.loads((receipts / receipt / "receipt.json").read_text(encoding="utf-8"))
    for obs in data.get("observations", []):
        if obs.get("toolchain") == toolchain and obs.get("probe") == probe:
            ran = (obs.get("with_flags") or {}) if obs.get("changed") is True else {}
            if isinstance(ran, dict) and "consumer_runs" in ran:
                if ran["consumer_runs"] is not (outcome == "none"):
                    raise LookupError(
                        f"receipt {receipt!r}: on {toolchain!r} the {probe!r} consumer "
                        f"{'ran' if ran['consumer_runs'] else 'failed'}, "
                        f"not consumer_outcome {outcome!r}"
                    )
            if obs.get("changed") is True:
                return
            raise LookupError(
                f"receipt {receipt!r} saw no effect of {probe!r} on {toolchain!r}"
            )
    raise LookupError(
        f"receipt {receipt!r} has no {probe!r} observation for {toolchain!r}"
    )


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split("."))


def family_observations(
    receipts: Path, receipt: str, family: str, probe: str
) -> list[tuple[tuple[int, ...], str, bool]]:
    """``(version key, toolchain key, changed)`` for each *family* compiler
    that ran *probe* in *receipt* (``knowledge_witness --matrix``)."""
    data = json.loads((receipts / receipt / "receipt.json").read_text(encoding="utf-8"))
    seen: list[tuple[tuple[int, ...], str, bool]] = []
    for obs in data.get("observations", []):
        if obs.get("probe") != probe:
            continue
        key = str(obs.get("toolchain"))
        fam, version = resolve_toolchain(receipts, receipt, key)
        if fam == family:
            seen.append((_version_key(version), key, obs.get("changed") is True))
    if not any(ok for _, _, ok in seen):
        raise LookupError(f"receipt {receipt!r} saw no {family} effect of {probe!r}")
    return seen


def check_family_span(
    family: str,
    witnessed: list[tuple[int, ...]],
    observed: list[tuple[str, list[tuple[tuple[int, ...], str, bool]]]],
) -> None:
    """Refuse a rule whose witnessed *family* span holds a version where one
    of its probes changed nothing.

    *witnessed* is every version the exported rule claims for *family*, from
    every witness (any receipt, family or explicit toolchain): the pack
    claims the span they bound, so a negative observation anywhere inside it
    contradicts the rule (D8). A version outside it only bounds it.
    """
    lo, hi = min(witnessed), max(witnessed)
    refuted = sorted(
        f"{key} ({probe})"
        for probe, obs in observed
        for v, key, ok in obs
        if not ok and lo <= v <= hi
    )
    if refuted:
        raise LookupError(
            f"no effect on {', '.join(refuted)}, inside the rule's witnessed {family} span"
        )


def _export_rule(raw: dict[str, Any], receipts: Path) -> dict[str, Any]:
    rule = {k: v for k, v in raw.items() if k != "status"}
    oracle = dict(rule.get("oracle", {}))
    resolved = []
    observed: dict[str, list[tuple[str, list[tuple[tuple[int, ...], str, bool]]]]] = {}
    for w in oracle.get("witnesses", []):
        if "family" in w:
            obs = family_observations(receipts, w["receipt"], w["family"], w["probe"])
            observed.setdefault(w["family"], []).append((w["probe"], obs))
            keys = sorted((key for _, key, ok in obs if ok), key=str)
        else:
            keys = [w["toolchain"]]
        for key in keys:
            family, version = resolve_toolchain(receipts, w["receipt"], key)
            entry = {"receipt": w["receipt"], "family": family, "version": version}
            if "probe" in w:
                check_observation(
                    receipts,
                    w["receipt"],
                    key,
                    w["probe"],
                    oracle.get("consumer_outcome", ""),
                )
                entry["probe"] = w["probe"]
            resolved.append(entry)
    for family, probes in observed.items():
        claimed = [
            _version_key(w["version"]) for w in resolved if w["family"] == family
        ]
        check_family_span(family, claimed, probes)
    if not resolved:
        raise LookupError("no witnesses")
    oracle["witnesses"] = sorted(
        resolved,
        key=lambda w: (w["receipt"], w["family"], _version_key(w["version"])),
    )
    rule["oracle"] = oracle
    return rule


def export(source: list[dict[str, Any]], receipts: Path = RECEIPTS) -> ExportResult:
    rules: list[dict[str, Any]] = []
    result = ExportResult(pack={})
    for raw in source:
        rid = str(raw.get("id", "?"))
        if raw.get("status") == "candidate":
            result.candidates.append(rid)
            continue
        try:
            rules.append(_export_rule(raw, receipts))
        except (LookupError, KeyError, TypeError) as exc:
            result.dropped.append(f"{rid}: {exc}")
    rules.sort(key=lambda r: str(r.get("id")))
    result.pack = {
        "schema_version": SCHEMA_VERSION,
        "pack_digest": rules_digest(rules),
        "rules": rules,
    }
    return result


def render(pack: dict[str, Any]) -> str:
    return json.dumps(pack, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="fail if the committed pack is stale"
    )
    args = parser.parse_args(argv)
    result = export(json.loads(SOURCE.read_text(encoding="utf-8")))
    for line in result.dropped:
        print(f"dropped (witness does not resolve): {line}", file=sys.stderr)
    problems = pack_problems(result.pack)
    for line in problems:
        print(f"invalid: {line}", file=sys.stderr)
    if problems:
        return 1
    text = render(result.pack)
    if args.check:
        if PACK.read_text(encoding="utf-8") != text:
            print(
                f"{PACK.relative_to(ROOT)} is stale; run python -m abiforge.run.knowledge_export",
                file=sys.stderr,
            )
            return 1
        return 0
    PACK.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
