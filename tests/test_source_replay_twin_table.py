# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Every source-replay kind is classified: a twin, a distinct facet, or replay-only.

The replay kinds are read from the source with an AST scan of the emitter
modules, not from a hand-kept list, so a new ``ChangeKind.X`` in the replay
fails here until it is placed in ``abicheck.compare.source_replay_twins``.
The behavioural cases pin what the table does to a real pair of findings.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from abicheck.compare.source_replay_twins import (
    DISTINCT_FACETS,
    REPLAY_EMITTER_MODULES,
    REPLAY_ONLY,
    REPLAY_TWINS,
    SOURCE_REPLAY_EVIDENCE,
    drop_replay_twins,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind

pytestmark = pytest.mark.repo_scan

_REPO = Path(__file__).resolve().parents[1]


def _scanned_replay_kinds() -> set[ChangeKind]:
    """Every ``ChangeKind.X`` attribute reference in the replay emitter modules."""
    found: set[ChangeKind] = set()
    for rel in REPLAY_EMITTER_MODULES:
        tree = ast.parse((_REPO / rel).read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "ChangeKind"
            ):
                found.add(ChangeKind[node.attr])
    return found


def test_scan_reaches_the_known_replay_emitters() -> None:
    # The scan must see the emitters the table is about; an empty or truncated
    # scan would make the coverage check below vacuous.
    scanned = _scanned_replay_kinds()
    for kind in (
        ChangeKind.DEFAULT_ARGUMENT_CHANGED,
        ChangeKind.CONCEPT_TIGHTENED,
        ChangeKind.UNINSTANTIATED_TEMPLATE_REMOVED,
        ChangeKind.SOURCE_DECL_BINARY_SYMBOL_MISMATCH,
        ChangeKind.SOURCE_TO_BINARY_MAPPING_CHANGED,
    ):
        assert kind in scanned
    assert len(scanned) >= 20


def test_every_replay_kind_is_classified_and_no_stale_entry_remains() -> None:
    scanned = _scanned_replay_kinds()
    covered = frozenset(
        {t.replay for t in REPLAY_TWINS}
        | {f.replay for f in DISTINCT_FACETS}
        | set(REPLAY_ONLY)
    )
    unclassified = sorted(k.name for k in scanned - covered)
    stale = sorted(k.name for k in covered - scanned)
    assert unclassified == [], (
        f"replay kinds with no twin/facet/replay-only entry: {unclassified}"
    )
    assert stale == [], f"table entries for kinds the replay no longer emits: {stale}"


def test_each_kind_has_exactly_one_role() -> None:
    """A kind may duplicate one header kind and be another facet of a second:
    a body fingerprint has a header copy and also moves with a default. No pair
    of kinds is both, no kind has two twin rows, and replay-only excludes both.
    """
    twins = [t.replay for t in REPLAY_TWINS]
    facets = [f.replay for f in DISTINCT_FACETS]
    for roles in (twins, facets):
        assert sorted(k.name for k in roles if roles.count(k) > 1) == []
    assert not REPLAY_ONLY.keys() & {*twins, *facets}
    paired = {(t.replay, header) for t in REPLAY_TWINS for header in t.header}
    distinct = {(f.replay, header) for f in DISTINCT_FACETS for header in f.header}
    assert not paired & distinct


@pytest.mark.parametrize("twin", REPLAY_TWINS, ids=lambda t: t.replay.name)
def test_twin_pairs_a_replay_kind_with_real_header_kinds(twin) -> None:
    assert twin.header, "a twin needs at least one header-tier kind"
    assert all(isinstance(k, ChangeKind) for k in twin.header)


@pytest.mark.parametrize("facet", DISTINCT_FACETS, ids=lambda f: f.replay.name)
def test_distinct_facet_says_why_it_is_not_a_duplicate(facet) -> None:
    assert facet.header
    assert len(facet.reason) > 40


@pytest.mark.parametrize(
    ("kind", "reason"), sorted(REPLAY_ONLY.items(), key=lambda kv: kv[0].name)
)
def test_replay_only_reason_is_one_line(kind: ChangeKind, reason: str) -> None:
    assert "\n" not in reason
    assert len(reason) > 15, f"{kind.name} needs a real reason"


# -- behaviour of the table on real pairs ---------------------------------------


def _header(kind: ChangeKind, symbol: str, **kw) -> Change:
    return Change(kind=kind, symbol=symbol, description=f"header {symbol}", **kw)


def _replay(kind: ChangeKind, symbol: str, **kw) -> Change:
    return Change(
        kind=kind,
        symbol=symbol,
        description=f"replay {symbol}",
        evidence_category=SOURCE_REPLAY_EVIDENCE,
        **kw,
    )


@pytest.mark.parametrize(
    ("header", "replay", "survivor"),
    [
        pytest.param(
            _header(
                ChangeKind.CONSTANT_CHANGED,
                "demo::kLimit",
                old_value="1",
                new_value="2",
            ),
            _replay(
                ChangeKind.CONSTEXPR_VALUE_CHANGED,
                "demo::kLimit",
                old_value="1",
                new_value="2",
            ),
            ChangeKind.CONSTANT_CHANGED,
            id="constexpr-value-header-owns",
        ),
        pytest.param(
            _header(ChangeKind.TYPEDEF_REMOVED, "old_t"),
            _replay(ChangeKind.PUBLIC_TYPEDEF_REMOVED, "old_t"),
            ChangeKind.TYPEDEF_REMOVED,
            id="typedef-removed-header-owns",
        ),
        pytest.param(
            _header(
                ChangeKind.PARAM_DEFAULT_VALUE_CHANGED,
                "_Z5da_fni",
                old_value="1",
                new_value="2",
            ),
            _replay(
                ChangeKind.DEFAULT_ARGUMENT_CHANGED,
                "da_fn",
                old_value="p0=1",
                new_value="p0=2",
                demangled_symbol="da_fn(int)",
            ),
            ChangeKind.PARAM_DEFAULT_VALUE_CHANGED,
            id="default-argument-header-owns-equal-severity",
        ),
        pytest.param(
            _header(ChangeKind.INLINE_FUNCTION_REMOVED, "UT_tpl"),
            _replay(ChangeKind.UNINSTANTIATED_TEMPLATE_REMOVED, "UT_tpl"),
            ChangeKind.UNINSTANTIATED_TEMPLATE_REMOVED,
            id="uninstantiated-template-replay-owns",
        ),
        pytest.param(
            _header(ChangeKind.FUNC_DELETED, "_Z5df_fnv"),
            _replay(ChangeKind.SOURCE_DECL_BINARY_SYMBOL_MISMATCH, "_Z5df_fnv"),
            ChangeKind.FUNC_DELETED,
            id="binary-loss-restatement-header-owns",
        ),
    ],
)
def test_matched_pair_keeps_one_survivor(
    header: Change, replay: Change, survivor: ChangeKind
) -> None:
    kept = drop_replay_twins([header, replay])
    assert [c.kind for c in kept] == [survivor]


def test_unmatched_names_never_pair() -> None:
    kept = drop_replay_twins(
        [
            _header(ChangeKind.CONSTANT_CHANGED, "demo::kLimit"),
            _replay(ChangeKind.CONSTEXPR_VALUE_CHANGED, "demo::kMax"),
        ]
    )
    assert sorted(c.symbol for c in kept) == ["demo::kLimit", "demo::kMax"]


def test_replay_copy_without_source_tag_is_not_a_replay_finding() -> None:
    untagged = Change(
        kind=ChangeKind.CONSTEXPR_VALUE_CHANGED, symbol="demo::kLimit", description="x"
    )
    kept = drop_replay_twins(
        [_header(ChangeKind.CONSTANT_CHANGED, "demo::kLimit"), untagged]
    )
    assert [c.kind for c in kept] == [
        ChangeKind.CONSTANT_CHANGED,
        ChangeKind.CONSTEXPR_VALUE_CHANGED,
    ]


def test_extra_replay_copy_stays_visible() -> None:
    kept = drop_replay_twins(
        [
            _header(ChangeKind.CONSTANT_CHANGED, "demo::kLimit"),
            _replay(ChangeKind.CONSTEXPR_VALUE_CHANGED, "demo::kLimit"),
            _replay(ChangeKind.CONSTEXPR_VALUE_CHANGED, "demo::kLimit"),
        ]
    )
    assert [c.kind for c in kept] == [
        ChangeKind.CONSTANT_CHANGED,
        ChangeKind.CONSTEXPR_VALUE_CHANGED,
    ]


def test_distinct_facet_keeps_both_findings() -> None:
    body = _replay(ChangeKind.TEMPLATE_BODY_CHANGED, "TP_def")
    default = _header(ChangeKind.TEMPLATE_PARAM_DEFAULT_CHANGED, "TP_def")
    kept = drop_replay_twins([default, body])
    assert sorted(c.kind.name for c in kept) == [
        "TEMPLATE_BODY_CHANGED",
        "TEMPLATE_PARAM_DEFAULT_CHANGED",
    ]


@pytest.mark.parametrize(
    ("header", "replay"),
    [
        (
            ChangeKind.PARAM_DEFAULT_VALUE_REMOVED,
            ChangeKind.PARAM_DEFAULT_VALUE_REMOVED,
        ),
        (ChangeKind.PARAM_DEFAULT_VALUE_CHANGED, ChangeKind.DEFAULT_ARGUMENT_CHANGED),
    ],
)
def test_default_argument_twins_pair_by_overload(header, replay) -> None:
    """Overloads share a bare name: each replay copy pairs with its own
    overload's header copy, and an overload the header tier did not report
    stays visible (review, 2026-12-05)."""
    h_double = _header(header, "_Z1fd")  # f(double)
    r_int = _replay(replay, "f", demangled_symbol="f(int)")
    r_double = _replay(replay, "f", demangled_symbol="f(double)")
    kept = drop_replay_twins([h_double, r_int, r_double])
    assert r_int in kept and h_double in kept
    assert r_double not in kept


_DEFAULT_TWINS = [
    (ChangeKind.PARAM_DEFAULT_VALUE_REMOVED, ChangeKind.PARAM_DEFAULT_VALUE_REMOVED),
    (ChangeKind.PARAM_DEFAULT_VALUE_CHANGED, ChangeKind.DEFAULT_ARGUMENT_CHANGED),
]


@pytest.mark.parametrize(("header", "replay"), _DEFAULT_TWINS)
@pytest.mark.parametrize(
    ("header_symbols", "replay_symbol", "paired"),
    [
        # The replay declaration's mangling is not demangled (an MSVC name on
        # a MinGW binary): it has only its qualified name to key on.
        (["_Z5da_fni"], "da_fn", True),
        (["_ZN2ns1gEv"], "ns::g", True),
        (["_ZNK1S1hEi"], "S::h", True),
        (["_ZN1SclEi"], "S::operator()", True),
        # Two header overloads of the name: no unambiguous partner.
        (["_Z1fi", "_Z1fd"], "f", False),
        # A different function never pairs.
        (["_Z5da_fni"], "other", False),
    ],
)
def test_default_argument_twins_fall_back_to_an_unambiguous_name(
    header, replay, header_symbols: list[str], replay_symbol: str, paired: bool
) -> None:
    """A replay copy with no overload of its own pairs on its qualified name,
    but only with the one header overload under that name (Windows CI,
    2026-12-05: MinGW-built Itanium binary, MSVC-mode source replay)."""
    headers = [_header(header, s) for s in header_symbols]
    r = _replay(replay, replay_symbol)
    kept = drop_replay_twins([*headers, r])
    assert all(h in kept for h in headers)
    assert (r not in kept) == paired


@pytest.mark.parametrize(("header", "replay"), _DEFAULT_TWINS)
def test_a_replay_copy_naming_its_overload_never_falls_back(header, replay) -> None:
    """``f(double)`` reported by the replay must not pair with the header's
    lone ``f(int)`` through the name fallback."""
    h_int = _header(header, "_Z1fi")
    r_double = _replay(replay, "f", demangled_symbol="f(double)")
    kept = drop_replay_twins([h_int, r_double])
    assert h_int in kept and r_double in kept


def test_replay_rows_pair_one_for_one_each_on_its_own() -> None:
    """Runtime side of the model's per-row guard: copies from two REPLAY_TWINS
    rows both fold into one header finding, two copies of one row do not
    (review, 2026-12-06)."""
    header = _header(ChangeKind.FUNC_REMOVED, "_Z1fv")
    decl = _replay(ChangeKind.SOURCE_DECL_BINARY_SYMBOL_MISMATCH, "_Z1fv")
    mapping = _replay(
        ChangeKind.SOURCE_TO_BINARY_MAPPING_CHANGED, "f", old_value="_Z1fv"
    )
    assert [c.kind for c in drop_replay_twins([header, decl, mapping])] == [
        ChangeKind.FUNC_REMOVED
    ]
    again = _replay(ChangeKind.SOURCE_DECL_BINARY_SYMBOL_MISMATCH, "_Z1fv")
    assert [c.kind for c in drop_replay_twins([header, decl, again])] == [
        ChangeKind.FUNC_REMOVED,
        ChangeKind.SOURCE_DECL_BINARY_SYMBOL_MISMATCH,
    ]


def test_a_same_kind_replay_pair_folds_one_copy() -> None:
    """PARAM_DEFAULT_VALUE_REMOVED is its own replay twin: one header copy
    absorbs one replay copy, and a second replay copy stays visible."""
    kind = ChangeKind.PARAM_DEFAULT_VALUE_REMOVED
    kept = drop_replay_twins(
        [
            _header(kind, "_Z1fi"),
            _replay(kind, "f", demangled_symbol="f(int)"),
            _replay(kind, "f", demangled_symbol="f(int)"),
        ]
    )
    assert [c.kind for c in kept] == [kind, kind]
    assert sum(c.evidence_category == SOURCE_REPLAY_EVIDENCE for c in kept) == 1


@pytest.mark.parametrize(
    "header_kind",
    [
        ChangeKind.INLINE_BODY_CHANGED,
        ChangeKind.PUBLIC_CONSUMER_COMPILED_DEPENDENCY_CHANGED,
    ],
)
def test_a_finding_from_the_header_graph_is_the_header_copy(header_kind) -> None:
    """The graph of the headers is tagged with the replay's evidence bucket."""

    def finding(kind: ChangeKind, name: str, location: str) -> Change:
        return Change(
            kind=kind,
            symbol=name,
            description="",
            evidence_category=SOURCE_REPLAY_EVIDENCE,
            source_location=location,
        )

    header = finding(header_kind, "_ZN1n1fEi", "[L2_HEADER_GRAPH]")
    replay, other = (
        finding(ChangeKind.INLINE_BODY_CHANGED, name, "api.h:4 [L4_SOURCE_ABI]")
        for name in ("n::f", "n::g")
    )
    for order in ([header, replay, other], [other, replay, header]):
        assert drop_replay_twins(order) == [c for c in order if c is not replay]
