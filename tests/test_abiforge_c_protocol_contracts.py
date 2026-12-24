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
from abiforge.run.c_hidden_contracts import _SCOPE
from abiforge.run.c_protocol_clients import (
    EXPECTED,
    LAYOUTS,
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
    wrong_detections,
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
    scope = _SCOPE["variadic" if protocol.variadic else "payload"]
    note = f"{scope} for 1 shared export(s) ('{protocol.symbol}'). Text."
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
                "scope": [] if name == "visible" else [note],
                "expected": [verdict, code, sorted(map(list, changes))],
                "error": "",
                "native_break": native,
            }
            row["classification"] = classify(row, native, name in public)
            rows.append(row)
    return {
        "rows": rows,
        "reduced_run": VERIFY.REDUCED_RUN,
        "reduced_rows": [
            copy.deepcopy(r) for r in rows if r["variant"] in ("control", *public)
        ],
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
    variants = ["old", *dict.fromkeys(r["variant"] for r in checker["rows"])]
    replayed = ["old", "control", *(f"atom-{i}" for i in range(len(protocol.atoms)))]
    masks = [0, 0, *(1 << i for i in range(len(protocol.atoms))), len(rows) - 1]
    replayed.append("all-atoms")
    providers = {name: hashlib.sha256(name.encode()).hexdigest() for name in variants}
    providers["api_break"] = providers["old"]
    return {
        "selectors": selectors,
        "atoms": list(protocol.atoms),
        "unknown": [
            {"name": u.name, "reason": u.reason, "claim": "outside every claim"}
            for u in protocol.unknown
        ],
        "contract": {
            "passing": protocol.passing,
            "admissible": protocol.admissible,
            "observable": protocol.observable,
        },
        "header_facts": {
            **{s.key[-1]: s.number for s in protocol.selectors},
            **{f"sizeof({kind})": size for kind, (size, _) in LAYOUTS.items()},
            **{
                f"offsetof({kind}, {field})": offset
                for kind, (_, fields) in LAYOUTS.items()
                for field, offset in fields.items()
            },
        },
        "client_sha256": _digest([1]),
        "provider_sha256": providers,
        "seconds": {"full_matrix": 1.0},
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
        "matrix": {
            "rows": rows,
            "sha256": _digest(rows),
            "lines_sha256": _digest([2]),
            "projections": 1,
        },
        "lone_handlers": [1 << i for i in range(len(selectors))],
        "reduced_observations": {s: sorted(needed[s]) for s in chosen},
        "reduced_detection": {
            name: [s for s in detection if rows[mask] >> selectors.index(s) & 1]
            for name, mask in zip(replayed, masks, strict=True)
        },
        "mismatches": {name: [] for name in VERIFY.MISMATCHES},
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
                "observation_builds": 1 + len(protocol.atoms),
                "observation_calls": (1 + len(protocol.atoms)) * len(chosen),
                "detection_builds": 3 + len(protocol.atoms),
                "detection_calls": (3 + len(protocol.atoms)) * len(detection),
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


def _shrink(data: dict[str, Any]) -> None:
    """Drop the unscheduled selectors everywhere, digest and counts included."""
    old = data["selectors"]
    keep = {ROGUES["prctl"], *WRONG_MERGES["prctl"]}
    for objective in ("observations", "detection"):
        keep |= set(data["schedules"]["shared"][objective]["schedule"])
    kept = [i for i, name in enumerate(old) if name in keep]
    names = [old[i] for i in kept]
    rows = [
        sum((row >> i & 1) << j for j, i in enumerate(kept))
        for row in data["matrix"]["rows"]
    ]
    data["matrix"].update(rows=rows, sha256=_digest(rows))
    data["selectors"] = names
    data["lone_handlers"] = [1 << i for i in range(len(names))]
    classes = [
        {**c, "members": [m for m in c["members"] if m in keep]}
        for c in data["classes"]
    ]
    data["classes"] = [
        {**c, "id": i, "representative": c["members"][0]}
        for i, c in enumerate(c for c in classes if c["members"])
    ]
    for claim in data["schedules"]["per_selector"].values():
        claim.update(schedule=names, minimum=len(names), certificate=names)
    data["counts"]["full"]["client_calls"] = len(rows) * len(names)
    data["counts"]["per_release_calls"]["full"] = len(names)


def _findings(field: str) -> Callable[[dict[str, Any]], None]:
    """Replace one recorded finding of every visible edit."""

    def edit(data: dict[str, Any]) -> None:
        for row in data["checker"][field]:
            if row["changes"]:
                row["changes"] = [["bogus_kind", "wrong_symbol"]]

    return edit


def _notes(text: str) -> Callable[[dict[str, Any]], None]:
    def edit(data: dict[str, Any]) -> None:
        for row in (*data["checker"]["rows"], *data["checker"]["reduced_rows"]):
            row["scope"] = [text] * len(row["scope"])

    return edit


def _certificates(data: dict[str, Any], model: str, objective: str) -> None:
    data["schedules"][model][objective]["certificate"] = []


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
        "unknown selectors",
    ),
    "unknown-empty": (lambda d: d["unknown"].clear(), "unknown selectors"),
    "selectors-dropped": (_shrink, "header facts|Lean export"),
    "selectors-and-facts-dropped": (
        lambda d: (
            _shrink(d),
            VERIFY.check_inventory("prctl", d),
        ),
        "Lean export",
    ),
    "atom-renamed": (
        lambda d: (
            d["atoms"].__setitem__(0, "other"),
            VERIFY.check_inventory("prctl", d),
        ),
        "atoms differ",
    ),
    "field-missing": (lambda d: d.pop("contract"), "summary fields"),
    "contract-empty": (lambda d: d["contract"].update(passing=" "), "contract"),
    "header-facts": (lambda d: d["header_facts"].clear(), "header facts"),
    "macro-number": (
        lambda d: d["header_facts"].update(PR_SET_NAME=16),
        "header facts",
    ),
    "client-hash": (lambda d: d.update(client_sha256=""), "client: not a SHA"),
    "lines-hash": (
        lambda d: d["matrix"].update(lines_sha256="0" * 63),
        "lines: not a SHA",
    ),
    "provider-hash": (
        lambda d: d["provider_sha256"].update(rogue="x"),
        "rogue: not a SHA",
    ),
    "same-provider": (
        lambda d: d["provider_sha256"].update(control=d["provider_sha256"]["old"]),
        "same binary",
    ),
    "mismatch-keys": (lambda d: d["mismatches"].clear(), "mismatches"),
    **{
        f"certificate-{model}-{objective}": (
            lambda d, m=model, o=objective: _certificates(d, m, o),
            "certificate",
        )
        for model in ("shared", "per_selector")
        for objective in ("observations", "detection", "builds")
    },
    "false-certificate": (
        lambda d: d["schedules"]["shared"]["detection"]["certificate"].__setitem__(
            0, "fetch"
        ),
        "covers two",
    ),
    "detection-silent": (
        lambda d: d["reduced_detection"].update({"atom-1": []}),
        "detection run differs for atom-1",
    ),
    "detection-noisy": (
        lambda d: d["reduced_detection"].update(control=["PR_SET_NAME"]),
        "detection run differs for control",
    ),
    "detection-missing": (
        lambda d: d["reduced_detection"].pop("all-atoms"),
        "incomplete detection",
    ),
    "detection-count": (
        lambda d: d["counts"]["reduced"].update(detection_calls=1),
        "counts",
    ),
    "count": (lambda d: d["counts"]["reduced"].update(observation_calls=1), "counts"),
    "findings": (_findings("rows"), "findings"),
    "reduced-findings": (_findings("reduced_rows"), "findings"),
    "scope-text": (_notes("x"), "scope note"),
    "scope-family": (
        _notes("C void pointer payloads unverified for 1 shared export(s) "),
        "scope note",
    ),
    "exit-code": (_checker_row(exit_code=4), "checker run"),
    "reduced-not-run": (
        lambda d: d["checker"].update(reduced_run="computed"),
        "reduced run",
    ),
    "reduced-row-missing": (
        lambda d: d["checker"]["reduced_rows"].pop(),
        "missing or repeated",
    ),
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
    with pytest.raises(ValueError, match=message):
        edit(data)
        VERIFY.check_protocol("prctl", data)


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


def test_the_native_detection_run_is_compared_with_the_full_matrix(
    summary: dict[str, Any],
) -> None:
    protocol = PROTOCOLS["fcntl"]
    rows = _rows(protocol)
    flagged = summary["protocols"]["fcntl"]["reduced_detection"]
    assert wrong_detections(protocol, rows, flagged) == []
    silent = {**flagged, "atom-0": []}
    assert wrong_detections(protocol, rows, silent) == ["atom-0"]
    noisy = {**flagged, "control": ["F_GETLK"]}
    assert wrong_detections(protocol, rows, noisy) == ["control"]
    with pytest.raises(ValueError, match="incomplete detection"):
        wrong_detections(protocol, rows, {"old": []})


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
