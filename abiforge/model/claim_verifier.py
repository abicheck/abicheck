# SPDX-License-Identifier: Apache-2.0
"""Decide reported claims from measured facts, without the detector.

The verifier takes evidence for two sides and the claims of one report. It
answers each claim and lists every measured change that no claim covers. It
runs no compiler, reads no file and imports no checker. A positive answer
needs a fact on each side the rule mentions, or a closed inventory for the
side on which something is absent.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import replace

from abiforge.model.claim_rules import (
    CLAIM_RULES,
    OBLIGATIONS,
    ClaimRule,
    call_preserved,
    return_preserved,
)
from abiforge.model.claims import (
    Check,
    Claim,
    Evidence,
    Key,
    Omission,
    Profile,
    Side,
    Status,
    Value,
    Verification,
)

ASSUMPTIONS = (
    "headers_match_binaries",
    "names_identify_entities",
    "same_target_abi",
    "trusted_measuring_tools",
)


_DISPUTED = "sources disagree on this fact"
#: A kind without a rule whose subject still is ``Enum::member``.
_LAST_MEMBER = frozenset({"enum_last_member_value_changed"})
#: The fact that shows a source read the entity, even one without members.
_WITNESS = {
    "field.offset": "record.size",
    "field.type": "record.size",
    "field.size": "record.size",
    "base.offset": "record.size",
    "enum.value": "enum.size",
}


class _Facts:
    """One side: every source merged, disagreements kept apart."""

    def __init__(self, side: Side, evidence: Iterable[Evidence]) -> None:
        self.values: dict[Key, Value] = {}
        self.sources: dict[Key, list[str]] = defaultdict(list)
        self.conflicts: set[Key] = set()
        self.closed: set[str] = set()
        self.profiles: set[Profile] = set()
        self.slots: dict[tuple[str, str], set[str]] = defaultdict(set)
        self.entities: dict[str, set[str]] = defaultdict(set)
        #: (entity, aspect) whose members one source listed in full.
        self.listed: set[tuple[str, str]] = set()
        names: set[str] = set()
        for item in evidence:
            if item.side != side:
                continue
            if item.source in names:
                raise ValueError(f"{side}: source given twice: {item.source}")
            names.add(item.source)
            self.profiles.add(item.profile)
            self.closed |= item.closed
            for key, value in item.facts.items():
                if self.values.setdefault(key, value) != value:
                    self.conflicts.add(key)
                self.sources[key].append(item.source)
                self.slots[key.entity, key.aspect].add(key.slot)
                self.entities[key.aspect].add(key.entity)
                self.listed |= {
                    (key.entity, aspect)
                    for aspect in item.closed
                    if key.aspect in (aspect, _WITNESS.get(aspect))
                }

    def absent(self, key: Key) -> bool:
        """Known to be missing, as opposed to not looked for."""
        if key in self.values:
            return False
        if f"*{key.aspect}" in self.closed:
            return True
        # A member list is closed per record, by a source that has the record.
        return (key.entity, key.aspect) in self.listed


def _resolve(name: str, aspect: str, *sides: _Facts) -> tuple[str | None, str]:
    """Match a reported name to measured entities without guessing.

    The full name wins. A bare leaf resolves only when exactly one measured
    entity ends in it, so a homonym yields ``ambiguous``, never a pick.
    """
    known = set().union(*(s.entities.get(aspect, set()) for s in sides))
    if name in known:
        return name, ""
    tail = [k for k in known if k.endswith("::" + name)]
    if len(tail) == 1:
        return tail[0], ""
    return None, "ambiguous entity" if tail else "entity not measured"


def _split(claim: Claim, rule: ClaimRule) -> tuple[str, str]:
    if not rule.member:
        return claim.entity, claim.slot
    owner, sep, leaf = claim.entity.rpartition("::")
    if claim.slot:
        # ``Rec::d`` with slot ``d`` repeats the member in the subject.
        return (
            (owner, claim.slot)
            if sep and leaf == claim.slot
            else (
                claim.entity,
                claim.slot,
            )
        )
    return owner, leaf


def _nameless(vtable: Value) -> bool:
    """Overloads and pure slots print alike, so equal lists may hide a swap."""
    return isinstance(vtable, tuple) and (
        len(set(vtable)) < len(vtable) or "__cxa_pure_virtual" in vtable
    )


class _Verifier:
    def __init__(self, evidence: Iterable[Evidence], assumptions: tuple[str, ...]):
        items = tuple(evidence)
        self.old = _Facts("old", items)
        self.new = _Facts("new", items)
        self.assumptions = assumptions
        self.conflicts = self.old.conflicts | self.new.conflicts
        # Agreement within a side is a conflict question. Agreement between
        # sides decides whether they may be compared at all.
        self.split_profile = any(len(s.profiles) > 1 for s in (self.old, self.new))
        self.profile = (
            next(iter(self.old.profiles))
            if self.old.profiles == self.new.profiles and len(self.old.profiles) == 1
            else None
        )

    def check(self, claim: Claim) -> Check:
        rule = CLAIM_RULES.get(claim.kind)
        if rule is None:
            return Check(claim, "unsupported", "no independent rule for this kind")

        def answer(
            status: Status, reason: str, key: Key | None = None, used: ClaimRule = rule
        ) -> Check:
            sources: set[str] = set()
            after = key
            if key is not None:
                after = self._new_side(key)[0]
                sources = {
                    *self.old.sources.get(key, ()),
                    *self.new.sources.get(after, ()),
                }
            return Check(
                claim,
                status,
                reason,
                entity=key.entity if key else "",
                rule=f"{used.aspect}/{used.relation}",
                old=self.old.values.get(key) if key else None,
                new=self.new.values.get(after) if after else None,
                evidence=tuple(sorted(sources)),
                assumptions=self.assumptions,
                unverified=rule.unverified,
            )

        if self.split_profile:
            return answer("conflicting_evidence", "sources disagree on the target")
        if self.profile is None:
            return answer(
                "insufficient_evidence", "sides measured on different targets"
            )
        name, slot = _split(claim, rule)
        entity, problem = _resolve(name, rule.aspect, self.old, self.new)
        if entity is None and claim.kind == "type_vtable_changed":
            return self._method_position(claim, answer)
        if entity is None:
            # An absent entity can refute a claim only over a closed artifact.
            closed = f"*{rule.aspect}"
            if (
                problem == "entity not measured"
                and closed in self.old.closed
                and closed in self.new.closed
            ):
                return answer("contradicted", "no such entity on either side")
            return answer("insufficient_evidence", problem)
        keys = [Key(entity, rule.aspect, slot)]
        if rule.any_slot and not slot:
            slots = (
                self.old.slots[entity, rule.aspect]
                | self.new.slots[entity, rule.aspect]
            )
            keys = [Key(entity, rule.aspect, s) for s in sorted(slots)]
        used = rule
        results = [self._decide(claim, rule, key) for key in keys]
        if (
            rule.also
            and all(status == "contradicted" for status, _ in results)
            and (
                rule.also_when is None
                or all(
                    side.values.get(key) == rule.also_when
                    for side in (self.old, self.new)
                    for key in keys
                )
            )
        ):
            used = replace(rule, aspect=rule.also, also="")
            keys = [Key(key.entity, rule.also, key.slot) for key in keys]
            results = [self._decide(claim, used, key) for key in keys]
        # Without a named slot the claim is about some slot. The best supported
        # one answers, so a slot that refutes it cannot mask one that does not.
        rank = ("independently_checked", "insufficient_evidence")
        best = min(
            range(len(keys)),
            key=lambda i: rank.index(results[i][0]) if results[i][0] in rank else 2,
        )
        status, reason = results[best]
        return answer(status, reason, keys[best], used)

    def _decide(self, claim: Claim, rule: ClaimRule, key: Key) -> tuple[Status, str]:
        if key in self.conflicts:
            return "conflicting_evidence", _DISPUTED
        old, new = self.old.values.get(key), self.new.values.get(key)
        if rule.relation == "changed":
            after, problem = self._new_side(key)
            if after in self.conflicts or problem == _DISPUTED:
                return "conflicting_evidence", _DISPUTED
            if problem:
                return "insufficient_evidence", problem
            new = self.new.values.get(after)
            if old is None or new is None:
                gone = self.old.absent(key) or self.new.absent(key)
                if gone:
                    return "contradicted", "present on one side only, not changed"
                return "insufficient_evidence", "fact missing on a side"
            if old == new and rule.aspect == "record.vtable" and _nameless(old):
                return "insufficient_evidence", "slots share a name"
            if old == new:
                return "contradicted", "measured equal on both sides"
            if rule.direction is not None and not rule.direction(old, new):
                return "contradicted", "the change goes the other way"
        else:
            there, away, value = (
                (self.old, self.new, old)
                if rule.relation == "removed"
                else (self.new, self.old, new)
            )
            if key not in there.values:
                if there.absent(key):
                    return "contradicted", f"never present, so not {rule.relation}"
                return "insufficient_evidence", "fact missing on a side"
            if key in away.values:
                return "contradicted", "present on both sides"
            if not away.absent(key):
                return "insufficient_evidence", "inventory not closed"
            assert value is not None
        if rule.render is not None:
            for said, value in ((claim.old, old), (claim.new, new)):
                if value is not None and said != rule.render(value):
                    return "contradicted", "reported value differs from measurement"
                if value is None and said is not None:
                    return "contradicted", "reported a value for an absent side"
        if undecided := self._decision(claim, rule):
            return undecided
        if (
            claim.kind == "func_params_changed"
            and claim.decision == "API_BREAK"
            and old is not None
            and new is not None
            and not call_preserved(old, new)
        ):
            return "contradicted", "old call sites do not keep their slots"
        if claim.kind == "func_return_changed" and claim.decision == "API_BREAK":
            assert old is not None and new is not None
            way = Key(key.entity, "function.return_abi")
            ways = (way, self._new_side(way)[0])
            if any(k in self.conflicts for k in ways):
                return "conflicting_evidence", _DISPUTED
            kept = return_preserved(
                old, new, self.old.values.get(ways[0]), self.new.values.get(ways[1])
            )
            if kept is None:
                return "insufficient_evidence", "return convention not established"
            if not kept:
                return "contradicted", "old call sites lose their result"
        return "independently_checked", "measured on both sides"

    @staticmethod
    def _decision(claim: Claim, rule: ClaimRule) -> tuple[Status, str] | None:
        if claim.decision is None:
            return "insufficient_evidence", "report states no decision"
        if claim.decision not in rule.decisions:
            return "contradicted", f"decision {claim.decision} not implied by the fact"
        return None

    def _new_side(self, key: Key) -> tuple[Key, str]:
        """Where the new side states *key*, or why that is not known.

        A parameter edit renames a C++ export. The qualified source name links
        the two when exactly one new overload was not there before.
        """
        named = "function.name"
        name = self.old.values.get(Key(key.entity, named))
        if (
            not key.aspect.startswith("function.")
            or key in self.new.values
            or name is None
            or not self.new.absent(Key(key.entity, named))
        ):
            return key, ""
        # A source that reads another name may add or remove a candidate.
        if any(
            k in self.conflicts and (k.entity == key.entity or k not in self.old.values)
            for k in (Key(key.entity, named), *self.new.conflicts)
            if k.aspect == named
        ):
            return key, _DISPUTED
        fresh = [
            k.entity
            for k, v in self.new.values.items()
            if k.aspect == named and v == name and k not in self.old.values
        ]
        if len(fresh) > 1:
            return key, "ambiguous replacement overload"
        return Key(fresh[0], key.aspect, key.slot) if fresh else key, ""

    def _method_position(self, claim: Claim, answer) -> Check:  # type: ignore[no-untyped-def]
        """A vtable finding whose subject is one method: its slot moved somewhere."""
        named = Key(claim.entity, "function.name")
        old, new = self.old.values.get(named), self.new.values.get(named)
        if old is None or new is None:
            return answer("insufficient_evidence", "entity not measured")
        at = Key(claim.entity, "method.slot")
        if {named, at} & self.conflicts:
            return answer("conflicting_evidence", _DISPUTED)
        slots = self.old.values.get(at), self.new.values.get(at)
        # Overloads share their name, so a table entry may be another method's.
        shared = any(
            k.aspect == "function.name" and k.entity != claim.entity and v == name
            for side, name in ((self.old, old), (self.new, new))
            for k, v in side.values.items()
        )
        seen = unsure = False
        tables = self.old.entities["record.vtable"] | self.new.entities["record.vtable"]
        for entity in sorted(tables):
            key = Key(entity, "record.vtable")
            if key in self.conflicts:
                unsure = True
                continue
            before, after = self.old.values.get(key), self.new.values.get(key)
            if not (isinstance(before, tuple) and isinstance(after, tuple)):
                continue
            if old not in before or new not in after:
                continue
            seen = True
            if shared or before.count(old) > 1 or after.count(new) > 1:
                if None in slots:
                    unsure = True
                    continue
                moved = slots[0] != slots[1]
            else:
                moved = before.index(old) != after.index(new)
            if moved:
                undecided = self._decision(claim, CLAIM_RULES[claim.kind])
                return answer(
                    *(undecided or ("independently_checked", "slot moved in a vtable")),
                    key,
                )
        if unsure:
            return answer("insufficient_evidence", "the method's slot is not certain")
        if not seen:
            return answer(
                "insufficient_evidence", "no vtable with this method on both sides"
            )
        return answer("contradicted", "slot unchanged in every measured vtable")

    def omissions(
        self, claims: tuple[Claim, ...], public: frozenset[str] | None
    ) -> tuple[Omission, ...]:
        reported: dict[tuple[str, str], set[str]] = defaultdict(set)
        for claim in claims:
            rule = CLAIM_RULES.get(claim.kind)
            name, slot = _split(claim, rule) if rule else (claim.entity, claim.slot)
            if claim.kind in _LAST_MEMBER and not slot:
                name, _, slot = name.rpartition("::")
            aspects = {o.aspect for o in OBLIGATIONS if claim.kind in o.kinds}
            for aspect in aspects:
                entity, _ = _resolve(name, aspect, self.old, self.new)
                for target in {name, entity} - {None}:
                    assert target is not None
                    reported[target, slot].add(claim.kind)
        out = []
        for key in sorted(self.old.values.keys() | self.new.values.keys()):
            if key in self.conflicts or (
                public is not None
                and key.entity not in public
                # The size of an object matters to a user who can name it.
                and (
                    key.aspect == "symbol.size"
                    or not key.aspect.startswith(("symbol.", "version."))
                )
            ):
                continue
            if self.consumer_owned(key):
                continue
            for rule in OBLIGATIONS:
                if rule.aspect == key.aspect and self.happened(rule.relation, key):
                    seen = reported[key.entity, key.slot] | (
                        reported[key.entity, ""]
                        if key.aspect == "base.offset"
                        else set()
                    )
                    if not seen & rule.kinds:
                        out.append(
                            Omission(
                                f"{rule.aspect}/{rule.relation}",
                                key,
                                self.old.values.get(key),
                                self.new.values.get(key),
                                tuple(sorted(rule.kinds)),
                            )
                        )
        return tuple(out)

    def consumer_owned(self, key: Key) -> bool:
        """A lost export that every consumer defines for itself.

        An inline function of a class that is no template instantiation has a
        copy in each user. Its export may go without breaking one, so the
        report need not call it a removal. The result lists it as a gap.
        """
        name = self.old.values.get(Key(key.entity, "function.name"))
        return (
            key.aspect == "symbol.binding"
            and self.happened("removed", key)
            and self.old.values.get(key) == "weak"
            and self.old.values.get(Key(key.entity, "function.inline")) is True
            and Key(key.entity, "function.inline") not in self.conflicts
            and isinstance(name, str)
            and "<" not in name
        )

    def happened(self, relation: str, key: Key) -> bool:
        old, new = self.old.values.get(key), self.new.values.get(key)
        if relation == "changed":
            return old is not None and new is not None and old != new
        if relation == "removed":
            return old is not None and self.new.absent(key)
        return new is not None and self.old.absent(key)


def verify(
    evidence: Iterable[Evidence],
    claims: Iterable[Claim],
    *,
    public: frozenset[str] | None = None,
    assumptions: tuple[str, ...] = ASSUMPTIONS,
    gaps: Iterable[str] = (),
) -> Verification:
    """Answer *claims* against *evidence*.

    *public* names the entities whose changes the report must mention, from a
    header-derived source. ``None`` holds the report to every measured entity.
    *gaps* are what the observers could not place, carried into the result.
    """
    reported = tuple(claims)
    judge = _Verifier(evidence, assumptions)
    checks = [judge.check(claim) for claim in reported]
    # Equal claims are one statement made twice. The first copy stands.
    copies = Counter(
        (c.kind, c.entity, c.slot, c.old, c.new, c.decision) for c in reported
    )
    seen: set[tuple[object, ...]] = set()
    for i, claim in enumerate(reported):
        row = (
            claim.kind,
            claim.entity,
            claim.slot,
            claim.old,
            claim.new,
            claim.decision,
        )
        if copies[row] > 1 and row in seen:
            checks[i] = Check(claim, "contradicted", "duplicate claim")
        seen.add(row)
    comparable = judge.profile is not None and not judge.split_profile
    preserved = (
        tuple(
            key
            for key in sorted(judge.old.values.keys() & judge.new.values.keys())
            if key not in judge.conflicts
            and judge.old.values[key] == judge.new.values[key]
        )
        if comparable
        else ()
    )
    differences = (
        tuple(
            key
            for key in sorted(judge.old.values.keys() | judge.new.values.keys())
            if key not in judge.conflicts
            and any(
                judge.happened(relation, key)
                for relation in ("changed", "removed", "added")
            )
        )
        if comparable
        else ()
    )
    missing = list(gaps) + [
        f"{side.lower()}: no evidence"
        for side, facts in (("old", judge.old), ("new", judge.new))
        if not facts.values
    ]
    if comparable:
        missing += [
            f"inline export gone, each consumer has its own copy: {key.entity}"
            for key in differences
            if judge.consumer_owned(key)
        ]
    if judge.split_profile or (
        judge.profile is None and judge.old.values and judge.new.values
    ):
        missing.append("targets differ")
    return Verification(
        tuple(checks),
        judge.omissions(reported, public) if comparable else (),
        preserved,
        tuple(sorted(judge.conflicts)),
        differences,
        tuple(missing),
        judge.profile if comparable else None,
    )
