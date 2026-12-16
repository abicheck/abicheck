# SPDX-License-Identifier: Apache-2.0
"""Compare template contracts and compile frozen clients against both headers."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from .header_coverage import Profile
from .pypi_wheel_coverage import Member, _header_comparison


@dataclass(frozen=True)
class AcceptanceCase:
    old: str
    new: str
    client: str
    before: tuple[bool, bool, bool]
    after: tuple[bool, bool, bool]
    finding: str | None


_LIMIT = """template<unsigned N, class T> struct Registers;
template<unsigned N> struct Registers<N, int> {
  static_assert(CONDITION, "Unsupported maximum registers");
  static constexpr unsigned value = N;
};
"""
_MEMBER = """template<unsigned N> struct Registers {
  static int read() requires (CONDITION);
};
"""
_PARTIAL = """template<unsigned N, class T> struct Registers;
template<unsigned N> requires (CONDITION) struct Registers<N, int> {
  static constexpr unsigned value = N;
};
"""
_OVERLOAD = """template<unsigned N> requires (CONDITION) int read();
template<unsigned N> requires (N == 193) int read();
"""
_REQ_EXPR = """template<class T> concept Accepted =
  requires(T x) { x.value; ADDITION };
template<unsigned N> struct Registers { int value; };
template<> struct Registers<128> { using tag = void; int value; };
template<> struct Registers<193> {};
template<Accepted T> int read(T);
"""
_CONSTRAINT = "N == 128 || N == 192"
_TIGHTENED = f"({_CONSTRAINT}) && (N != 192)"
_ACCEPT_OLD = (True, True, False)
_ACCEPT_TIGHTENED = (True, False, False)
_RECORD_CLIENT = "static_assert(Registers<INPUT, int>::value == INPUT);"
_TRAITS = """template<unsigned N> struct Limit {
  static constexpr bool accepted = N == 128;
};
template<unsigned N> struct ExtendedLimit {
  static constexpr bool accepted = N == 128 || N == 192;
};
"""
_TRAIT_OLD = "Limit<N>::accepted"
_TRAIT_NEW = "ExtendedLimit<N>::accepted"
_TRAIT_MACRO = "REGISTER_LIMIT<N>::accepted"
_TRAIT_ALIAS_OLD = _TRAITS + "#define REGISTER_LIMIT Limit\n"
_TRAIT_ALIAS_NEW = _TRAITS + "#define REGISTER_LIMIT ExtendedLimit\n"
_CASES = {
    "assertion_widens": AcceptanceCase(
        _LIMIT.replace("CONDITION", "N == 128"),
        _LIMIT.replace("CONDITION", _CONSTRAINT),
        _RECORD_CLIENT,
        _ACCEPT_TIGHTENED,
        _ACCEPT_OLD,
        "static_assert_changed",
    ),
    "assertion_tightens": AcceptanceCase(
        _LIMIT.replace("CONDITION", _CONSTRAINT),
        _LIMIT.replace("CONDITION", "N == 128"),
        _RECORD_CLIENT,
        _ACCEPT_OLD,
        _ACCEPT_TIGHTENED,
        "static_assert_changed",
    ),
    "assertion_changes_message_only": AcceptanceCase(
        _LIMIT.replace("CONDITION", _CONSTRAINT),
        _LIMIT.replace("CONDITION", _CONSTRAINT).replace(
            "Unsupported maximum registers", "Unsupported register count"
        ),
        _RECORD_CLIENT,
        _ACCEPT_OLD,
        _ACCEPT_OLD,
        None,
    ),
    "assertion_changes_dependent_trait": AcceptanceCase(
        _TRAITS + _LIMIT.replace("CONDITION", _TRAIT_OLD),
        _TRAITS + _LIMIT.replace("CONDITION", _TRAIT_NEW),
        _RECORD_CLIENT,
        _ACCEPT_TIGHTENED,
        _ACCEPT_OLD,
        "static_assert_changed",
    ),
    "requires_changes_dependent_trait": AcceptanceCase(
        _TRAITS + _MEMBER.replace("CONDITION", _TRAIT_OLD),
        _TRAITS + _MEMBER.replace("CONDITION", _TRAIT_NEW),
        "using Result = decltype(Registers<INPUT>::read());",
        _ACCEPT_TIGHTENED,
        _ACCEPT_OLD,
        "concept_constraint_changed",
    ),
    "assertion_changes_macro_trait": AcceptanceCase(
        _TRAIT_ALIAS_OLD + _LIMIT.replace("CONDITION", _TRAIT_MACRO),
        _TRAIT_ALIAS_NEW + _LIMIT.replace("CONDITION", _TRAIT_MACRO),
        _RECORD_CLIENT,
        _ACCEPT_TIGHTENED,
        _ACCEPT_OLD,
        "static_assert_changed",
    ),
    "requires_changes_macro_trait": AcceptanceCase(
        _TRAIT_ALIAS_OLD + _MEMBER.replace("CONDITION", _TRAIT_MACRO),
        _TRAIT_ALIAS_NEW + _MEMBER.replace("CONDITION", _TRAIT_MACRO),
        "using Result = decltype(Registers<INPUT>::read());",
        _ACCEPT_TIGHTENED,
        _ACCEPT_OLD,
        "concept_constraint_changed",
    ),
    "member_requires_tightens": AcceptanceCase(
        _MEMBER.replace("CONDITION", _CONSTRAINT),
        _MEMBER.replace("CONDITION", _TIGHTENED),
        "using Result = decltype(Registers<INPUT>::read());",
        _ACCEPT_OLD,
        _ACCEPT_TIGHTENED,
        "concept_tightened",
    ),
    "partial_requires_tightens": AcceptanceCase(
        _PARTIAL.replace("CONDITION", _CONSTRAINT),
        _PARTIAL.replace("CONDITION", _TIGHTENED),
        _RECORD_CLIENT,
        _ACCEPT_OLD,
        _ACCEPT_TIGHTENED,
        "concept_tightened",
    ),
    "overload_requires_changes": AcceptanceCase(
        _OVERLOAD.replace("CONDITION", _CONSTRAINT),
        _OVERLOAD.replace("CONDITION", _TIGHTENED),
        "using Result = decltype(read<INPUT>());",
        (True, True, True),
        (True, False, True),
        "concept_constraint_changed",
    ),
    "requires_expression_tightens": AcceptanceCase(
        _REQ_EXPR.replace("ADDITION", ""),
        _REQ_EXPR.replace("ADDITION", "typename T::tag;"),
        "using Result = decltype(read(Registers<INPUT>{}));",
        _ACCEPT_OLD,
        _ACCEPT_TIGHTENED,
        "concept_tightened",
    ),
}
_KINDS = frozenset(
    {"static_assert_changed", "concept_tightened", "concept_constraint_changed"}
)
_ENTRY = "include/api.hpp"


def run_case(case: AcceptanceCase, profile: Profile, out: Path) -> dict[str, object]:
    """Record independent compiler acceptance alongside the checker findings."""
    report = out / "compare.json"
    report.unlink(missing_ok=True)
    roots = out / "old", out / "new"
    members = []
    for root, header in zip(roots, (case.old, case.new), strict=True):
        content = header.encode()
        path = root / _ENTRY
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        members.append(
            {
                _ENTRY: Member(
                    _ENTRY,
                    "header_tree",
                    len(content),
                    hashlib.sha256(content).hexdigest(),
                )
            }
        )
    consumers = []
    for value in (128, 192, 193):
        path = out / f"consumer-{value}.cpp"
        path.write_text(case.client.replace("INPUT", str(value)), encoding="utf-8")
        consumers.append(path)
    receipt = _header_comparison(
        roots,
        (members[0], members[1]),
        _ENTRY,
        profile,
        ([], []),
        consumers,
        "c++",
        "c++20",
        out,
        60,
    )
    actual = []
    if report.is_file():
        document = json.loads(report.read_text(encoding="utf-8"))
        actual = [
            change["kind"] for change in document["changes"] if change["kind"] in _KINDS
        ]
    expected = [] if case.finding is None else [case.finding]
    acceptance = {
        str(path): {"old": 0 if before else 1, "new": 0 if after else 1}
        for path, before, after in zip(consumers, case.before, case.after, strict=True)
    }
    observed = {
        path: {side: run["exit"] for side, run in results.items()}
        for path, results in receipt.get("consumers", {}).items()
    }
    return {
        **receipt,
        "expected_findings": expected,
        "actual_findings": actual,
        "expected_consumer_exits": acceptance,
        "actual_consumer_exits": observed,
        "matches": receipt["status"] == "reported"
        and actual == expected
        and observed == acceptance,
    }


def _write_receipt(path: Path, result: object) -> None:
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--clang", default="clang++")
    parser.add_argument("--dpcpp")
    parser.add_argument(
        "--case",
        action="append",
        choices=_CASES,
        help="Run only the selected case (repeatable)",
    )
    opts = parser.parse_args()
    out = opts.out.resolve()
    profiles = {"cpu": Profile(opts.clang)}
    if opts.dpcpp:
        profiles.update(
            {phase: Profile(opts.dpcpp, phase) for phase in ("host", "device")}
        )
    selected = tuple(dict.fromkeys(opts.case or _CASES))
    cases = {}
    for phase, profile in profiles.items():
        cases[phase] = {}
        for name in selected:
            case_dir = out / phase / name
            checkpoint = case_dir / "receipt.json"
            checkpoint.unlink(missing_ok=True)
            result = run_case(_CASES[name], profile, case_dir)
            _write_receipt(checkpoint, result)
            cases[phase][name] = result
    _write_receipt(out / "receipt.json", cases)
    return int(
        not all(row["matches"] for phase in cases.values() for row in phase.values())
    )


if __name__ == "__main__":
    raise SystemExit(main())
