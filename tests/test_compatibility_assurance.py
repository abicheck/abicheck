# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import platform
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.policy.assurance_scope import Obligation, conclude
from abiforge.checkers.record_assurance import recheck
from abiforge.model.config import Toolchain, default_config
from abiforge.model.edit_contract import check_edit, compose_edits
from abiforge.model.opkit import EditOp
from abiforge.operators import OPERATORS, SEEDS
from formal.experiments import assurance, certificates, layout_fragment, native_evidence
from tests._linux_host import linux_host as linux_host

CFG = default_config("c", Toolchain("gcc", 14, "gcc", "g++"))


def test_single_case_cannot_ignore_raw_collection(monkeypatch, capsys):
    import sys

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "assurance",
            "bundle",
            "--case",
            "E13/0/both",
            "--index",
            "index.json",
            "--collection",
            "missing",
        ],
    )
    with pytest.raises(SystemExit) as error:
        assurance.main()
    assert error.value.code == 2
    assert "--collection requires --replay" in capsys.readouterr().err


def test_closed_scope():
    required = frozenset(("a", "b"))
    a = Obligation("a", "verified", True)
    b = Obligation("b", "proved", True)
    assert conclude(required, (a, b)) == "preserved"
    for weak in ("unknown", "observed", "assumed"):
        assert conclude(required, (a, replace(b, status=weak))) == "unknown"
    assert conclude(required, (a,)) == "unknown"
    assert conclude(frozenset(), ()) == "unknown"
    assert conclude(required, (a, a)) == "conflict"
    assert conclude(required, (a, replace(b, status="conflict"))) == "conflict"
    assert (
        conclude(required, (replace(a, status="observed", preserved=False),))
        == "broken"
    )


@pytest.mark.usefixtures("linux_host")
def test_registry_contracts():
    checked = 0
    for seed in SEEDS:
        cfg = default_config(seed.lang, CFG.producer)
        for op in OPERATORS:
            if op.applies_to(seed) and not op.requires(cfg):
                contract = check_edit(op, seed, cfg)
                assert not contract.violations, contract
                assert set(contract.changed).isdisjoint(contract.preserved)
                assert set(contract.changed) | set(contract.preserved) == set(
                    seed.roles
                )
                checked += 1
    assert checked >= 440


@pytest.mark.parametrize("extra", ["build_data", "sources"])
def test_evidence_edit_drops_header_dependent_inputs(extra):
    seed = next(s for s in SEEDS if s.name == "cxx_more")
    op = next(o for o in OPERATORS if o.name == "new_side_dumped_without_headers")
    config = default_config(seed.lang, CFG.producer).with_(**{extra: True})
    result = compose_edits(seed, config, op)
    assert result.steps[0].evidence_changed
    assert result.config.evidence == "dwarf"
    assert not result.config.build_data and not result.config.sources
    assert getattr(config, extra)


def test_compose_checks_intermediate_preconditions():
    seed = next(s for s in SEEDS if s.name == "c_core")
    x, y = list(seed.roles)[:2]

    def toggle(k):
        return EditOp(
            k,
            (k,),
            lambda roles: {
                k: ("other", "") if roles[k] == seed.roles[k] else seed.roles[k]
            },
            "toggle",
            touches=(k,),
        )

    for a in (x, y):
        for b in (x, y):
            pair = compose_edits(seed, CFG, toggle(a), toggle(b))
            assert pair.seed == compose_edits(seed, CFG, toggle(b), toggle(a)).seed
            assert pair.overwritten == pair.cancelled == ((a,) if a == b else ())
    with pytest.raises(ValueError, match="undeclared"):
        compose_edits(seed, CFG, replace(toggle(x), roles=(y,)))
    with pytest.raises(ValueError, match="no effective"):
        compose_edits(
            seed, CFG, toggle(x), replace(toggle(x), edit=lambda _: {x: ("other", "")})
        )
    with pytest.raises(ValueError, match="missing roles"):
        compose_edits(seed, CFG, toggle(x), toggle("missing"))


def test_typed_added_identity():
    change = dict(
        kind="type_field_added",
        field_name="f2",
        description="added f1",
        severity="compatible",
    )
    assert layout_fragment.observed([change]) == (["type_field_added:f2"], "compatible")
    del change["field_name"]
    assert layout_fragment.observed([change])[0] != ["type_field_added:f2"]


def test_random_access_and_semantic_recheck(tmp_path):
    profile = dict(
        compiler="gcc",
        target="x86_64-linux-gnu",
        version="14",
        artifacts_sha256="a" * 64,
    )
    item = assurance.issue("E14b", 0, "both", profile, [True, ["0"]], "broken")
    out = tmp_path / "bundle"
    certificates.store(out, [item])
    index = out / "index.json"
    assert list(certificates.replay(out, index)) == [item]
    assert (
        assurance.recheck(certificates.fetch(out, item["id"], index)) == item["result"]
    )
    item["result"]["call_intact"] = True
    another = tmp_path / "another"
    certificates.store(another, [item])
    with pytest.raises(ValueError, match="invalid certificate"):
        assurance.recheck(
            certificates.fetch(another, item["id"], another / "index.json")
        )
    with pytest.raises(ValueError, match="digest"):
        certificates.fetch(another, item["id"], index)
    item["evidence"]["probe"] = [True, None]
    with pytest.raises(ValueError, match="missing return"):
        assurance.recheck(item)
    with pytest.raises(ValueError, match="duplicate"):
        certificates.store(tmp_path / "copy", [item, item])
    with (out / "cases.jsonl").open("ab") as stream:
        stream.write(b"x")
    with pytest.raises(ValueError, match="unindexed"):
        list(certificates.replay(out, index))


@pytest.mark.parametrize("fragment", assurance.SIZES)
def test_export_size(fragment):
    rows, digest = assurance.model(fragment)
    assert len(rows) == assurance.SIZES[fragment] and len(digest) == 64


native = pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "x86_64"
    or not all(shutil.which(c) for c in ("gcc", "g++", "castxml", "abicheck")),
    reason="native Linux toolchain",
)


@native
@pytest.mark.integration
@pytest.mark.parametrize("fragment", native_evidence.FRAGMENTS)
def test_native_certificates(tmp_path, fragment):
    out = tmp_path / fragment
    native_evidence.collect(out, fragment, "gcc", 8)
    records = list(assurance.native_cases(out))
    bundle = tmp_path / "indexed"
    certificates.store(bundle, records)
    assert (
        assurance.replay_campaign(
            bundle, bundle / "index.json", fragment, "gcc", 8, out
        )
        == 8
    )
    # A faulty issuer can create a consistent new index over wrong data.
    # Compiler metadata must agree even if every record tells the same story.
    changed = [
        {**item, "profile": {**item["profile"], "version": "other"}} for item in records
    ]
    if fragment == "E13":
        changed = records.copy()
        fields = records[0]["evidence"]["probe"].split()
        fields[1] = str(int(fields[1]) + 1)
        changed[0] = {
            **records[0],
            "evidence": {**records[0]["evidence"], "probe": " ".join(fields)},
        }
    other = tmp_path / "other"
    certificates.store(other, changed)
    assert (
        assurance.replay_campaign(other, other / "index.json", fragment, "gcc", 8) == 8
    )
    with pytest.raises(ValueError, match="differs from collection"):
        assurance.replay_campaign(other, other / "index.json", fragment, "gcc", 8, out)
    (out / "evidence.json").write_text("{}")
    with pytest.raises(ValueError, match="collection files changed"):
        assurance.replay_campaign(
            bundle, bundle / "index.json", fragment, "gcc", 8, out
        )
    assert len(records) == 8
    for item in records:
        assert assurance.recheck(item) == item["result"]


@native
@pytest.mark.integration
def test_record_workflow(tmp_path: Path):
    def build(name, fields, *, function="get", debug="-g"):
        header = tmp_path / f"{name}.h"
        lib = tmp_path / f"{name}.so"
        header.write_text(
            f"struct rec {{ {fields} }}; int {function}(struct rec *r);\n"
        )
        subprocess.run(
            [
                "gcc",
                debug,
                "-shared",
                "-fPIC",
                "-include",
                str(header),
                "-o",
                str(lib),
                "-xc",
                "-",
            ],
            input=f"int {function}(struct rec *r) {{return r->b;}}",
            text=True,
            check=True,
        )
        return lib, header

    old = build("before", "int a,b;")
    moved = build("after", "int a,x,b;")
    same = build("append", "int a,b,x;")
    result = recheck(*old, *moved, "rec")
    assert result["assurance"] == "broken", result
    assert result["claims"][0]["field"] == "b"
    assert result["trust"]["target"] == result["old"]["target"]
    assert {"field": "b", "status": "verified", "preserved": False} in result["trust"][
        "fields"
    ]
    assert recheck(*old, *same, "rec")["assurance"] == "preserved"
    assert recheck(*old, moved[0], same[1], "rec")["assurance"] == "conflict"
    assert recheck(*old, *same, "absent")["assurance"] == "unknown"

    # Same symbol with a mismatched header must not establish preservation.
    mismatch = recheck(*old, moved[0], old[1], "rec")
    assert (mismatch["assurance"], mismatch["reason"]) == (
        "conflict",
        "record size mismatch",
    )

    renamed = build("renamed", "int a,b;", function="read_rec")
    stripped = build("no_debug", "int a,b;", debug="-g0")
    bits = build("bits", "unsigned a:3; int b;")
    wrapper = tmp_path / "wrapper.h"
    wrapper.write_text('#include "before.h"\n')
    for candidate, reason in (
        (renamed, "different profiles or no shared export"),
        ((renamed[0], old[1]), "no exported pointer API for this record"),
        (stripped, "missing or ambiguous DWARF definition"),
        (bits, "bitfields are outside the plain-record model"),
        ((old[0], wrapper), "definition outside the selected public header"),
    ):
        uncertain = recheck(*old, *candidate, "rec")
        assert (uncertain["assurance"], uncertain["reason"]) == ("unknown", reason)


@native
@pytest.mark.integration
def test_cell_assurance(tmp_path: Path):
    from abiforge.run.cells import CellContext, run_cell

    seed = next(s for s in SEEDS if s.name == "c_core")
    op = next(o for o in OPERATORS if o.name == "struct_append_field")
    ctx = CellContext.at(tmp_path, execute=False, assurance_record="rec")
    edits = 0

    def edit_once(roles):
        nonlocal edits
        edits += 1
        return op.edit(roles)

    cell = run_cell(replace(op, edit=edit_once), seed, CFG, ctx)
    assert edits == 1
    assert cell.status == "ran", cell.reason
    assert cell.edit_contract.changed == ("struct.rec",)
    assert cell.record_assurance["assurance"] == "preserved", cell.record_assurance
    assert cell.verdict == "BREAKING"

    remove = next(o for o in OPERATORS if o.name == "struct_remove_trailing_field")
    collision = replace(remove, name=op.name)
    other = CellContext.at(tmp_path, execute=False, assurance_record="rec")
    assert other.root != ctx.root
    assert run_cell(collision, seed, CFG, other).status == "ran"
    for _ in range(2):
        rejected = run_cell(collision, seed, CFG, ctx)
        assert rejected.status == "invalid"
        assert rejected.record_assurance is None
        assert rejected.edit_contract is None
    changed_seed = replace(seed, roles={**seed.roles, **remove.edit(seed.roles)})
    assert run_cell(op, changed_seed, CFG, ctx).status == "invalid"
    assert run_cell(op, seed, CFG, ctx).record_assurance == cell.record_assurance


def test_registry_order_and_invalid_composition():
    seed = next(s for s in SEEDS if s.name == "c_core")
    ops = {o.name: o for o in OPERATORS}
    append = ops["struct_append_field"]
    remove = ops["struct_remove_trailing_field"]
    forward = compose_edits(seed, CFG, append, remove)
    backward = compose_edits(seed, CFG, remove, append)
    assert forward.overwritten == backward.overwritten == ("struct.rec",)
    assert forward.seed.roles != backward.seed.roles
    assert not forward.cancelled
    with pytest.raises(ValueError, match="no effective"):
        compose_edits(seed, CFG, append, append)


def test_corrupted_identity_and_lane():
    profile = dict(
        compiler="g++",
        target="x86_64-linux-gnu",
        version="14",
        artifacts_sha256="f" * 64,
    )
    with pytest.raises(ValueError, match="return identity"):
        assurance.issue("E15", 0, "execution", profile, [None, "A 0 0"], None)
    with pytest.raises(ValueError, match="argument identity"):
        assurance.issue("E15", 0, "execution", profile, ["R 0 0", "A 1 0"], None)
    with pytest.raises(ValueError, match="invalid lane"):
        assurance.issue("E15", 0, "headers", profile, [], None)


@pytest.mark.parametrize("kind", ["param_renamed", "param_pointer_level_changed"])
def test_parameter_position_is_structured(kind):
    from formal.experiments.func_fragment import observed_report

    finding = {
        "kind": kind,
        "description": "param 8: misleading",
        "severity": "breaking",
    }
    for bad in (None, -1, False, "1"):
        with pytest.raises(ValueError, match="parameter_index"):
            observed_report([{**finding, "parameter_index": bad}])
    for i in range(4):
        assert observed_report([{**finding, "parameter_index": i}]) == (
            [f"{kind}:{i}"],
            "breaking",
        )


def test_member_report_is_bound_to_slot_and_axis():
    profile = dict(
        compiler="g++",
        target="x86_64-linux-gnu",
        version="14",
        artifacts_sha256="f" * 64,
    )
    probe = ["R 0 0 -7", "A 0 0 -5 0 0 9 0 0 0 1"]
    good = {"symbol": "mf0", "status": "broken"}
    assert (
        assurance.issue("E15", 0, "both", profile, probe, good)["result"]["detector"]
        == "broken"
    )
    for bad in [
        None,
        {**good, "symbol": "mf1"},
        {**good, "status": "preserved"},
        {**good, "status": "unknown"},
    ]:
        with pytest.raises(ValueError, match="detector disagreement"):
            assurance.issue("E15", 0, "both", profile, probe, bad)


def test_campaign_releases_only_its_own_builds(tmp_path: Path, monkeypatch):
    from abiforge.run import fragment_campaign
    from abiforge.run.cells import CellContext

    live = CellContext.at(tmp_path)
    marker = live.root / "keep"
    marker.write_text("live")
    for _ in range(2):
        fragment_campaign.run(tmp_path, [], [], [], [])
        assert set(tmp_path.iterdir()) == {
            live.root,
            tmp_path / "receipt.json",
            tmp_path / "cells.csv",
        }

    def interrupt(out, ctx, *axes):
        assert ctx.root.is_dir()
        (ctx.root / "artifact").write_text("partial")
        raise KeyboardInterrupt

    monkeypatch.setattr(fragment_campaign, "_run", interrupt)
    with pytest.raises(KeyboardInterrupt):
        fragment_campaign.run(tmp_path, [], [], [], [])
    assert marker.read_text() == "live"
    assert not list(tmp_path.glob("fragment-*"))
