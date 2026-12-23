# SPDX-License-Identifier: Apache-2.0
"""Reduced protocol schedules, their independent verifier, and one native run."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import platform
import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from abiforge.model.c_protocol_classes import (
    dependencies,
    partition,
    predicted,
    schedule,
)
from abiforge.model.c_protocols import PROTOCOLS, Protocol
from abiforge.run.c_protocol_clients import (
    EXPECTED,
    Client,
    atoms,
    baseline,
    broken,
    build,
    provider,
    verify_headers,
)
from abiforge.run.c_protocol_contracts import (
    ROGUES,
    WRONG_MERGES,
    _public_truth,
    _schedules,
    classify,
    differences,
    failures,
    full_matrix,
    missed_changes,
    reconstruct,
)

_VERIFIER = (
    Path(__file__).resolve().parents[1]
    / "research/standard-space/protocol-classes/verify.py"
)


def _load_verifier() -> ModuleType:
    spec = importlib.util.spec_from_file_location("protocol_classes_verify", _VERIFIER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VERIFY = _load_verifier()


def _rows(protocol: Protocol) -> list[int]:
    """The matrix written out from the definition of a break."""
    needed = list(dependencies(protocol).values())
    return [
        sum(
            1 << s
            for s, wanted in enumerate(needed)
            if any(
                change >> i & 1 and a in wanted for i, a in enumerate(protocol.atoms)
            )
        )
        for change in range(1 << len(protocol.atoms))
    ]


def _digest(rows: list[int]) -> str:
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def _checker(protocol: Protocol) -> dict[str, Any]:
    hidden = [
        "control",
        *(f"atom-{i}" for i in range(len(protocol.atoms))),
        "all-atoms",
        "rogue",
    ]
    public = ["visible", "api_break", "addition"]
    rows = []
    for name in hidden + public:
        verdict, code, changes = _public_truth(protocol.symbol, name)
        native = name not in ("control", "api_break", "addition")
        for route in ("stored", "live"):
            row = {
                "variant": name,
                "route": route,
                "verdict": verdict,
                "exit_code": code,
                "changes": sorted(map(list, changes)),
                "scope": [] if name == "visible" else ["note"],
                "error": "",
                "native_break": native,
            }
            row["classification"] = classify(row, native, name in public)
            rows.append(row)
    return {
        "rows": rows,
        "projections": [hidden, *([name] for name in public)],
        "projection_disagreements": [],
        "false_positives": [],
        "false_negatives": [],
        "errors": [],
    }


def _protocol_summary(protocol: Protocol) -> dict[str, Any]:
    needed = dependencies(protocol)
    selectors = list(needed)
    rows = _rows(protocol)
    chosen = schedule(protocol, "observations").selectors
    detection = schedule(protocol, "detection").selectors
    pair = WRONG_MERGES[protocol.name]
    checker = _checker(protocol)
    return {
        "selectors": selectors,
        "atoms": list(protocol.atoms),
        "unknown": [
            {"name": u.name, "claim": "outside every claim"} for u in protocol.unknown
        ],
        "classes": [
            {
                "id": c.id,
                "members": list(c.members),
                "atoms": [a for a in protocol.atoms if a in c.atoms],
                "representative": c.representative,
            }
            for c in partition(protocol).classes
        ],
        "schedules": _schedules(protocol),
        "matrix": {"rows": rows, "sha256": _digest(rows), "projections": 1},
        "lone_handlers": [1 << i for i in range(len(selectors))],
        "reduced_observations": {s: sorted(needed[s]) for s in chosen},
        "mismatches": {"predicted": [], "reconstructed": []},
        "controls": {
            "compatible": {"variant": "control", "broken": [], "binary_differs": True},
            "rogue": {
                "selector": ROGUES[protocol.name],
                "broken_in_full_run": [ROGUES[protocol.name]],
                "broken_in_schedules": {"observations": [], "detection": []},
                "outcome": "model_boundary_violation",
            },
            "wrong_merge": {
                "pair": list(pair),
                "separating_atoms": [
                    a
                    for a in protocol.atoms
                    if (a in needed[pair[0]]) != (a in needed[pair[1]])
                ],
            },
            "source_break": {"old": True, "api_break": False},
        },
        "checker": checker,
        "counts": {
            "full": {
                "library_builds": len(rows),
                "client_calls": len(rows) * len(selectors),
                "checker_runs": len(checker["rows"]),
            },
            "reduced": {
                "library_builds": 1 + len(protocol.atoms),
                "client_calls": (1 + len(protocol.atoms)) * len(chosen),
                "checker_runs": 8,
            },
            "per_release_calls": {
                "full": len(selectors),
                "observations": len(chosen),
                "detection": len(detection),
            },
        },
    }


@pytest.fixture(scope="module")
def summary() -> dict[str, Any]:
    return {
        "backend": "clang",
        "protocols": {name: _protocol_summary(p) for name, p in PROTOCOLS.items()},
    }


def test_verifier_recomputes_every_minimum(summary: dict[str, Any]) -> None:
    result = VERIFY.verify(summary, "clang")
    assert {
        name: (r["selectors"], r["classes"], *r["minima"].values())
        for name, r in result.items()
    } == {
        "fcntl": (27, 7, 6, 4, 10),
        "setsockopt": (33, 6, 6, 6, 8),
        "prctl": (15, 6, 5, 4, 5),
    }
    with pytest.raises(ValueError, match="wrong backend"):
        VERIFY.verify(summary, "castxml")


def _flip(data: dict[str, Any], change: int, selector: int, digest: bool) -> None:
    data["matrix"]["rows"][change] ^= 1 << selector
    if digest:
        data["matrix"]["sha256"] = _digest(data["matrix"]["rows"])


def _drop(data: dict[str, Any], objective: str) -> None:
    """Remove one scheduled selector and claim the smaller number."""
    claim = data["schedules"]["shared"][objective]
    claim["schedule"].pop()
    claim["minimum"] -= 1


def _pad(data: dict[str, Any], objective: str) -> None:
    """A sufficient schedule with one selector too many."""
    claim = data["schedules"]["shared"][objective]
    claim["schedule"].append("PR_GET_DUMPABLE")
    claim["minimum"] += 1


def _claim(data: dict[str, Any], model: str, objective: str) -> None:
    data["schedules"][model][objective]["minimum"] -= 1


def _merge(data: dict[str, Any]) -> None:
    moved = data["classes"].pop()
    data["classes"][-1]["members"] += moved["members"]


def _checker_row(**values: Any) -> Callable[[dict[str, Any]], None]:
    def edit(data: dict[str, Any]) -> None:
        row = next(r for r in data["checker"]["rows"] if r["variant"] == "atom-0")
        row.update(values)

    return edit


TAMPERED: dict[str, tuple[Callable[[dict[str, Any]], Any], str]] = {
    "cell": (lambda d: _flip(d, 5, 3, False), "digest"),
    "cell-and-digest": (lambda d: _flip(d, 5, 3, True), "union"),
    "missing-row": (lambda d: d["matrix"]["rows"].pop(), "not complete"),
    "boolean-row": (lambda d: d["matrix"]["rows"].__setitem__(0, False), "matrix"),
    "short-observations": (lambda d: _drop(d, "observations"), "insufficient"),
    "short-detection": (lambda d: _drop(d, "detection"), "insufficient"),
    "short-builds": (lambda d: _drop(d, "builds"), "single atoms"),
    "long-observations": (lambda d: _pad(d, "observations"), "smaller schedule"),
    "long-detection": (lambda d: _pad(d, "detection"), "smaller schedule"),
    "minimum-only": (lambda d: _claim(d, "shared", "observations"), "claimed"),
    "lone-minimum": (lambda d: _claim(d, "per_selector", "detection"), "claimed"),
    "lone-handler": (lambda d: d["lone_handlers"].__setitem__(2, 6), "lone handler"),
    "merged-classes": (_merge, "classes differ"),
    "reduced-run": (
        lambda d: d["reduced_observations"]["PR_SET_NAME"].pop(),
        "reduced run differs",
    ),
    "unknown-claimed": (
        lambda d: d["unknown"][0].update(claim="covered"),
        "unknown selector",
    ),
    "count": (lambda d: d["counts"]["reduced"].update(client_calls=1), "counts"),
    "rogue-covered": (
        lambda d: d["controls"]["rogue"].update(outcome="covered"),
        "boundary",
    ),
    "false-compatible": (_checker_row(classification="compatible"), "checker run"),
    "native-label": (_checker_row(native_break=False), "checker run"),
    "scope-lost": (_checker_row(scope=[]), "scope note"),
    "missing-run": (lambda d: d["checker"]["rows"].pop(), "missing or repeated"),
    "recorded-mismatch": (
        lambda d: d["mismatches"].update(predicted=[1]),
        "mismatches",
    ),
}


@pytest.mark.parametrize("name", TAMPERED)
def test_verifier_rejects_changed_evidence(summary: dict[str, Any], name: str) -> None:
    edit, message = TAMPERED[name]
    data = copy.deepcopy(summary["protocols"]["prctl"])
    edit(data)
    with pytest.raises(ValueError, match=message):
        VERIFY.check_protocol(data)


@pytest.mark.parametrize("protocol", PROTOCOLS.values(), ids=PROTOCOLS)
def test_single_atom_observations_rebuild_the_whole_matrix(protocol: Protocol) -> None:
    needed = dependencies(protocol)
    rows = _rows(protocol)
    chosen = schedule(protocol, "observations").selectors
    hits = {name: set(needed[name]) for name in chosen}
    assert differences(protocol, rows, reconstruct(protocol, chosen, hits)) == []
    # Losing any one observed break must be visible in some cell.
    for name in chosen:
        for atom in needed[name]:
            lost = {**hits, name: hits[name] - {atom}}
            found = rows != reconstruct(protocol, chosen, lost)
            alone = [a for a in chosen if needed[a] <= needed[name] and atom in hits[a]]
            assert found == (alone == [name])
    with pytest.raises(ValueError, match="not the schedule"):
        reconstruct(protocol, chosen, {n: hits[n] for n in chosen[1:]})


@pytest.mark.parametrize("protocol", PROTOCOLS.values(), ids=PROTOCOLS)
def test_detection_needs_every_scheduled_selector(protocol: Protocol) -> None:
    order = list(dependencies(protocol))
    rows = _rows(protocol)
    chosen = schedule(protocol, "detection").selectors
    probes = sum(1 << order.index(name) for name in chosen)
    assert missed_changes(protocol, rows, probes) == []
    for name in chosen:
        assert missed_changes(protocol, rows, probes & ~(1 << order.index(name)))


@pytest.mark.parametrize("protocol", PROTOCOLS.values(), ids=PROTOCOLS)
def test_hidden_edits_keep_the_header_and_change_the_provider(
    protocol: Protocol,
) -> None:
    assert atoms(protocol.name) == set(protocol.atoms)
    assert list(EXPECTED[protocol.name]) == [s.name for s in protocol.selectors]
    old = provider(protocol.name)
    assert f"{protocol.prototype};\n" in old.header
    hidden = [provider(protocol.name, [atom]) for atom in protocol.atoms]
    hidden += [provider(protocol.name, solo=s) for s in EXPECTED[protocol.name]]
    hidden.append(provider(protocol.name, edit="control"))
    assert {p.header for p in hidden} == {old.header}
    assert len({p.implementation for p in (old, *hidden)}) == 1 + len(hidden)
    for edit in ("visible", "api_break", "addition"):
        assert provider(protocol.name, edit=edit).header != old.header
    with pytest.raises(ValueError, match="no provider edit"):
        provider(protocol.name, ["no.such_atom"])
    with pytest.raises(ValueError, match="unknown edit"):
        provider(protocol.name, edit="other")


@pytest.mark.parametrize(
    ("verdict", "scope", "native", "visible", "expected"),
    [
        ("NO_CHANGE", ["note"], True, False, "insufficient_observation"),
        # A quiet report is not compatibility evidence for a working client.
        ("NO_CHANGE", ["note"], False, False, "insufficient_observation"),
        ("NO_CHANGE", [], True, False, "unscoped_silence"),
        ("BREAKING", ["note"], False, False, "false_positive"),
        ("NO_CHANGE", [], True, True, "false_negative"),
        ("BREAKING", [], True, True, "true_positive"),
        ("BREAKING", [], False, True, "false_positive"),
        ("API_BREAK", ["note"], False, True, "source_break"),
        ("COMPATIBLE", ["note"], False, True, "compatible"),
    ],
)
def test_checker_answers_are_related_to_the_native_effect(
    verdict: str, scope: list[str], native: bool, visible: bool, expected: str
) -> None:
    assert classify({"verdict": verdict, "scope": scope}, native, visible) == expected


def test_every_contradiction_is_a_failure(summary: dict[str, Any]) -> None:
    data = copy.deepcopy(summary["protocols"]["prctl"])
    assert failures(data) == []
    data["mismatches"]["predicted"] = [{}]
    data["checker"]["false_negatives"] = ["atom-0"]
    data["matrix"]["projections"] = 2
    assert len(failures(data)) == 3


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "x86_64"
    or platform.libc_ver()[0] != "glibc",
    reason="requires Linux x86-64 glibc",
)
@pytest.mark.skipif(
    not all(shutil.which(t) for t in ("gcc", "nm", "readelf")),
    reason="requires GCC and GNU binutils",
)
def test_one_frozen_prctl_client_measures_the_predicted_matrix(tmp_path: Path) -> None:
    protocol = PROTOCOLS["prctl"]
    names = tuple(s.name for s in protocol.selectors)
    numbers = {s.key[-1]: s.number for s in protocol.selectors}
    verify_headers(tmp_path / "facts", numbers)
    with pytest.raises(ValueError, match="header facts differ"):
        verify_headers(tmp_path / "wrong", {**numbers, "PR_SET_NAME": 1})

    old = build(tmp_path / "old", provider("prctl"))
    client = Client("prctl", tmp_path / "old", tmp_path / "client")
    baseline("prctl", client.observe(tmp_path / "old", names))
    matrix = full_matrix(protocol, client, tmp_path)
    assert matrix["rows"] == _rows(protocol)
    assert matrix["projections"] == 1

    for name, options, expected in (
        ("control", {"edit": "control"}, set()),
        ("rogue", {"solo": ROGUES["prctl"]}, {ROGUES["prctl"]}),
        (
            "tsc",
            {"change": ["pointee@PR_GET_TSC"]},
            {n for n, b in _predicted(protocol, "pointee@PR_GET_TSC").items() if b},
        ),
    ):
        made = build(tmp_path / name, provider("prctl", **options))
        assert made["public"] == old["public"]
        assert made["elf_sha256"] != old["elf_sha256"]
        assert broken("prctl", client.observe(tmp_path / name, names)) == expected

    build(tmp_path / "visible", provider("prctl", edit="visible"))
    assert client.cannot_load(tmp_path / "visible")
    with pytest.raises(ValueError, match="undefined symbol"):
        client.observe(tmp_path / "visible", names)
    client.path.write_bytes(client.path.read_bytes() + b"\0")
    with pytest.raises(ValueError, match="client changed"):
        client.observe(tmp_path / "old", names)


def _predicted(protocol: Protocol, atom: str) -> dict[str, bool]:
    return predicted(protocol, frozenset({atom}))
