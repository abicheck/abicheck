"""Cause: removed exports that no public header declares (ADR-098 D5).

Found on oneDAL 2025.0 -> 2026.1: about 82 thousand removed exports, all
undeclared by the shipped headers (``*::internal::`` namespaces, CPU-dispatch
kernels, vtables of internal classes, a statically linked MKL's C symbols).
The rule's witness is a consumer probe: a consumer built from the header keeps
loading after the undeclared export is hidden.
"""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.checker_policy import ChangeKind
from abicheck.cli import main
from abicheck.compare.knowledge_causes import (
    MIN_UNEXPORTED,
    match_undeclared_exports_removed,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.observability import EvidenceSource as E
from abicheck.model.knowledge import load_pack
from abicheck.policy.knowledge_blind_spots import blind_spots
from abicheck.policy.knowledge_causes import probable_causes
from abiforge.run import knowledge_export

_RULE = "symbols.undeclared-exports.removed"
_UNDECLARED = (ChangeKind.FUNC_REMOVED_ELF_ONLY, ChangeKind.VAR_REMOVED_ELF_ONLY)
#: Kinds the shape must ignore: declared removals, additions, a hidden
#: declared function (the visibility shape's), an undeclared addition.
_OTHER = (
    ChangeKind.FUNC_REMOVED,
    ChangeKind.VAR_REMOVED,
    ChangeKind.FUNC_VISIBILITY_CHANGED,
    ChangeKind.FUNC_ADDED_ELF_ONLY,
)


#: A public class's typeinfo object: no header spells it, but ``typeid`` on
#: the declared class binds it.
_ARTIFACT = "_ZTI3Foo"


def _c(kind: ChangeKind, symbol: str) -> Change:
    return Change(kind=kind, symbol=symbol, description="d")


@pytest.mark.parametrize(
    "kinds", list(itertools.product((None, *_UNDECLARED, *_OTHER), repeat=3))
)
def test_shape_groups_exactly_the_undeclared_removals(kinds):
    """Exhaustive over three symbols, each absent or recorded with one of six
    kinds; the third symbol is a public class's typeinfo object. Oracle, from
    the kinds and the hand-listed artifact: the group is the undeclared
    removals other than the class artifact, in symbol order, present iff at
    least two distinct symbols have one."""
    names = ("s0", "s1", _ARTIFACT)
    recorded = [_c(k, names[i]) for i, k in enumerate(kinds) if k is not None]
    expected = [c for c in recorded if c.kind in _UNDECLARED and c.symbol != _ARTIFACT]
    groups = match_undeclared_exports_removed(recorded)
    if len(expected) >= MIN_UNEXPORTED:
        assert groups == [sorted(expected, key=lambda c: c.symbol)]
        assert _ARTIFACT not in {c.symbol for c in groups[0]}
    else:
        assert groups == []


_TWO = [
    _c(ChangeKind.FUNC_REMOVED_ELF_ONLY, "a"),
    _c(ChangeKind.VAR_REMOVED_ELF_ONLY, "b"),
]


@pytest.mark.parametrize(
    ("evidence", "named"),
    [
        (frozenset({E.B}), False),
        (frozenset({E.B, E.D}), False),
        (frozenset({E.B, E.D, E.BD}), False),
        (frozenset({E.B, E.H}), True),
        (frozenset({E.B, E.H, E.D}), True),
    ],
)
def test_the_cause_needs_the_public_headers(evidence, named):
    """Without headers every removal is ``*_ELF_ONLY``, so "undeclared" would
    be unfounded: the cause is withheld. The removals themselves stay
    findings, so it is no blind spot either way."""
    pack = load_pack()
    causes = probable_causes(pack, _TWO, frozenset({"elf"}), evidence)
    spots = blind_spots(pack, evidence, frozenset({"elf"}))
    assert (_RULE in {c["rule"] for c in causes}) is named
    assert _RULE not in {s["rule"] for s in spots}


def test_the_cause_says_header_consumers_keep_loading():
    (cause,) = [
        c
        for c in probable_causes(
            load_pack(), _TWO, frozenset({"elf"}), frozenset({E.B, E.H})
        )
        if c["rule"] == _RULE
    ]
    assert cause["consumer_outcome"] == "none"
    assert cause["findings"] == [
        {"kind": "FUNC_REMOVED_ELF_ONLY", "symbol": "a"},
        {"kind": "VAR_REMOVED_ELF_ONLY", "symbol": "b"},
    ]


@pytest.mark.parametrize(
    ("runs", "outcome", "accepted"),
    [
        (True, "none", True),
        (True, "load_failure", False),
        (False, "load_failure", True),
        (False, "none", False),
    ],
)
def test_a_consumer_witness_must_agree_with_the_rule_outcome(
    tmp_path, runs, outcome, accepted
):
    """The exporter refuses a rule whose consumer probe ran the other way."""
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "receipt.json").write_text(
        json.dumps(
            {
                "observations": [
                    {
                        "toolchain": "gcc13",
                        "probe": "p",
                        "changed": True,
                        "with_flags": {"exports_marker": False, "consumer_runs": runs},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    if accepted:
        knowledge_export.check_observation(tmp_path, "r", "gcc13", "p", outcome)
    else:
        with pytest.raises(LookupError, match="consumer"):
            knowledge_export.check_observation(tmp_path, "r", "gcc13", "p", outcome)


_HEADER = '#define API __attribute__((visibility("default")))\nAPI int api(void);\n'
_SOURCE = (
    '#include "api.h"\n'
    "int detail_one(void) { return 1; }\n"
    "int detail_two(void) { return 2; }\n"
    "int api(void) { return detail_one() + detail_two(); }\n"
)


def _exports(lib: Path) -> set[str]:
    out = subprocess.run(
        ["nm", "-D", "--defined-only", str(lib)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {line.split()[-1] for line in out.splitlines()}


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc")
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF only")
@pytest.mark.parametrize("with_headers", [True, False])
def test_compare_names_the_undeclared_export_cleanup(tmp_path, with_headers):
    """Real gcc pair: the new library is built ``-fvisibility=hidden``, so the
    two undeclared helpers leave the export table and the declared ``api``
    stays. Oracle: the ``nm -D`` difference of the two libraries."""
    (tmp_path / "api.h").write_text(_HEADER, encoding="utf-8")
    (tmp_path / "api.c").write_text(_SOURCE, encoding="utf-8")
    libs = {}
    for name, flags in (("old", []), ("new", ["-fvisibility=hidden"])):
        libs[name] = tmp_path / f"lib{name}.so"
        subprocess.run(
            [
                "gcc",
                "-shared",
                "-fPIC",
                *flags,
                "-I",
                str(tmp_path),
                "-o",
                str(libs[name]),
                str(tmp_path / "api.c"),
            ],
            check=True,
        )
    gone = _exports(libs["old"]) - _exports(libs["new"])
    assert gone == {"detail_one", "detail_two"}

    out = tmp_path / "r.json"
    args = ["compare", str(libs["old"]), str(libs["new"]), "-o", f"json={out}"]
    if with_headers:
        args += ["-H", str(tmp_path / "api.h")]
    CliRunner().invoke(main, args, catch_exceptions=False)
    knowledge = json.loads(out.read_text(encoding="utf-8")).get("knowledge") or {}
    causes = [c for c in knowledge.get("probable_causes", []) if c["rule"] == _RULE]
    if with_headers:
        (cause,) = causes
        assert {f["symbol"] for f in cause["findings"]} == gone
    else:
        assert causes == []
        assert _RULE not in {s["rule"] for s in knowledge.get("blind_spots", [])}


@pytest.mark.parametrize(
    "artifact",
    [
        "_ZTV3Foo",
        "_ZTI3Foo",
        "_ZTS3Foo",
        "_ZTT3Foo",
        "_ZThn8_N3Foo1fEv",
        "_ZN3FooC1Ev",
        "_ZN3FooD2Ev",
    ],
)
def test_class_artifacts_of_a_declared_class_are_no_cleanup(artifact):
    """Every compiler-emitted class artifact family stays out of the group,
    so a lost typeinfo or vtable is never called harmless for header
    consumers (a ``typeid`` consumer of a declared class binds ``_ZTI``)."""
    recorded = [
        _c(ChangeKind.VAR_REMOVED_ELF_ONLY, artifact),
        _c(ChangeKind.FUNC_REMOVED_ELF_ONLY, "detail_a"),
        _c(ChangeKind.FUNC_REMOVED_ELF_ONLY, "detail_b"),
    ]
    (group,) = match_undeclared_exports_removed(recorded)
    assert [c.symbol for c in group] == ["detail_a", "detail_b"]


class TestUndeclaredRemovalGroupingContract:
    """The grouping primitive's contract, stated as invariants over every
    permutation of a small multiset with duplicate symbols. Oracle: count
    distinct non-artifact undeclared symbols by hand; the group is every such
    change, ordered by symbol."""

    _POOL = (
        ("a", ChangeKind.FUNC_REMOVED_ELF_ONLY),
        ("a", ChangeKind.VAR_REMOVED_ELF_ONLY),
        ("b", ChangeKind.FUNC_REMOVED_ELF_ONLY),
        (_ARTIFACT, ChangeKind.VAR_REMOVED_ELF_ONLY),
        ("c", ChangeKind.FUNC_REMOVED),
    )

    @pytest.mark.parametrize("size", [1, 2, 3, 4, 5])
    def test_order_independent_and_counts_distinct_symbols(self, size):
        for subset in itertools.combinations(self._POOL, size):
            distinct = {s for s, k in subset if k in _UNDECLARED and s != _ARTIFACT}
            members = sorted(
                (s, k.value) for s, k in subset if k in _UNDECLARED and s != _ARTIFACT
            )
            for perm in itertools.permutations(subset):
                groups = match_undeclared_exports_removed([_c(k, s) for s, k in perm])
                if len(distinct) < MIN_UNEXPORTED:
                    assert groups == [], perm
                    continue
                assert len(groups) == 1
                got = [c.symbol for c in groups[0]]
                assert got == sorted(got)
                assert sorted((c.symbol, c.kind.value) for c in groups[0]) == members

    def test_one_symbol_removed_twice_is_not_a_cleanup(self):
        dup = [
            _c(ChangeKind.FUNC_REMOVED_ELF_ONLY, "a"),
            _c(ChangeKind.VAR_REMOVED_ELF_ONLY, "a"),
        ]
        assert match_undeclared_exports_removed(dup) == []
