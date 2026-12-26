# SPDX-License-Identifier: Apache-2.0
"""Compile partial-specialization clients and compare their paired headers."""

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model.friend_template_grants import friend_template_grant_edit
from abiforge.model.partial_specializations import (
    PATTERNS,
    anonymous_union_split_edit,
    dependent_layout_growth_edit,
    enable_if_binding_edits,
    nested_anonymous_aggregate_edit,
    void_t_comparison_edit,
    void_t_predicate_edit,
)
from abiforge.run.single_factors import header_campaign


def replay(out: Path, cc: str) -> list[dict[str, Any]]:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows = header_campaign(
        out, cc, "c++20", "clang", edits=tuple(pattern.edit() for pattern in PATTERNS)
    )
    for row in rows:
        checker = row["checker"]
        row["matches"] = (
            not row["old_client_compiles"]
            and checker["verdict"] == "BREAKING"
            and [kind for kind, _ in checker["findings"]] == ["TYPE_FIELD_REMOVED"]
        )
    rows.append(replay_dependent_layout_growth(out, cc))
    rows.append(replay_anonymous_union_split(out, cc))
    rows.append(replay_nested_anonymous_aggregate(out, cc))
    rows.append(replay_void_t_predicate(out, cc))
    rows.extend(replay_enable_if_bindings(out, cc))
    rows.append(replay_void_t_comparison(out, cc))
    rows.append(replay_friend_template_grant(out, cc))
    return rows


def replay_friend_template_grant(out: Path, cc: str) -> dict[str, Any]:
    (row,) = header_campaign(
        out, cc, "c++20", "clang", edits=(friend_template_grant_edit(),)
    )
    checker = row["checker"]
    row["matches"] = (
        not row["old_client_compiles"]
        and row["preserving_client_compiles"]
        and checker["verdict"] == "API_BREAK"
        and [kind for kind, _ in checker["findings"]]
        == ["CLASS_TEMPLATE_FRIEND_REMOVED"]
    )
    return row


def replay_dependent_layout_growth(out: Path, cc: str) -> dict[str, Any]:
    (row,) = header_campaign(
        out, cc, "c++17", "clang", edits=(dependent_layout_growth_edit(),)
    )
    row["matches"] = (
        not row["old_client_compiles"]
        and row["preserving_client_compiles"]
        and row["checker"]
        == {
            "verdict": "BREAKING",
            "findings": [
                (
                    "CLASS_TEMPLATE_SPECIALIZATION_CHANGED",
                    "Sequence<0, type-param-0...>",
                )
            ],
        }
    )
    return row


def replay_anonymous_union_split(out: Path, cc: str) -> dict[str, Any]:
    (row,) = header_campaign(
        out, cc, "c++17", "clang", edits=(anonymous_union_split_edit(),)
    )
    row["matches"] = (
        not row["old_client_compiles"]
        and row["preserving_client_compiles"]
        and row["checker"]
        == {
            "verdict": "BREAKING",
            "findings": [("ANON_FIELD_CHANGED", "Storage<type-parameter-0-0, 0>")],
        }
    )
    return row


def replay_nested_anonymous_aggregate(out: Path, cc: str) -> dict[str, Any]:
    (row,) = header_campaign(
        out, cc, "c++17", "clang", edits=(nested_anonymous_aggregate_edit(),)
    )
    row["matches"] = (
        not row["old_client_compiles"]
        and row["preserving_client_compiles"]
        and row["checker"]["verdict"] in {"API_BREAK", "BREAKING"}
        and row["checker"]["findings"] == [("ANON_FIELD_CHANGED", "Storage")]
    )
    return row


def replay_void_t_predicate(out: Path, cc: str) -> dict[str, Any]:
    """Compare a failed frozen client and a preserved sibling with the checker."""
    (predicate,) = header_campaign(
        out, cc, "c++20", "clang", edits=(void_t_predicate_edit(),)
    )
    checker = predicate["checker"]
    owner = "Category<type-parameter-0-0, std::void_t<typename type-parameter-0-0"
    predicate["matches"] = (
        not predicate["old_client_compiles"]
        and predicate["preserving_client_compiles"]
        and checker["verdict"] == "API_BREAK"
        and {(kind, name) for kind, name in checker["findings"]}
        == {
            ("TYPE_REMOVED", owner + "::category>>"),
            ("TYPE_ADDED", owner + "::concept_tag>>"),
        }
    )
    return predicate


def replay_enable_if_bindings(out: Path, cc: str) -> list[dict[str, Any]]:
    """Confirm binder renames preserve identity and a field loss still gates."""
    variable, member = header_campaign(
        out, cc, "c++20", "clang", edits=enable_if_binding_edits()
    )
    variable["matches"] = variable["old_client_compiles"] and variable["checker"] == {
        "verdict": "NO_CHANGE",
        "findings": [],
    }
    member["matches"] = not member["old_client_compiles"] and member["checker"] == {
        "verdict": "BREAKING",
        "findings": [
            (
                "CLASS_TEMPLATE_SPECIALIZATION_CHANGED",
                "Node<type-param-0, typename enable_if<type-param-0::flag, void>::type>",
            )
        ],
    }
    return [variable, member]


def replay_void_t_comparison(out: Path, cc: str) -> dict[str, Any]:
    """Verify that a new operator requirement changes the selected pattern."""
    (row,) = header_campaign(
        out, cc, "c++17", "clang", edits=(void_t_comparison_edit(),)
    )
    checker = row["checker"]
    expression = (
        "std::declval<type-parameter-0-0>() {} std::declval<type-parameter-0-1>()"
    )
    owner = "Probe<type-parameter-0-0, type-parameter-0-1, std::void_t<decltype({})>>"
    row["matches"] = (
        not row["old_client_compiles"]
        and row["preserving_client_compiles"]
        and checker["verdict"] == "API_BREAK"
        and set(checker["findings"])
        == {
            ("TYPE_REMOVED", owner.format(expression.format("=="))),
            ("TYPE_ADDED", owner.format(expression.format("!="))),
        }
    )
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory for generated releases")
    parser.add_argument("--cc", default="c++")
    args = parser.parse_args()
    rows = replay(args.out, args.cc)
    (args.out / "receipt.json").write_text(json.dumps(rows, indent=2) + "\n")
    return int(not all(row["matches"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
