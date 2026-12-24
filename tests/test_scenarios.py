# Copyright 2026 Nikolay Petrov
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

"""End-to-end driver for the user-scenario catalog (tests/scenarios/*.yaml).

Each `automated` scenario is exercised here by invoking the abicheck CLI through
Click's CliRunner against JSON snapshots — proving abicheck works as a *scanner
tool* (exit codes, public-surface scoping, SARIF, gating, offline snapshots),
not only as an ABI/API-change detector. The catalog is also structurally
validated and kept in sync with the use-case registry.

The catalog is an *internal validation* asset (it drives these tests), split
into grouped YAML files under ``tests/scenarios/`` that are merged by globbing —
so it scales to many scenarios without one giant file. See
``tests/scenarios/README.md``.

Adding a missed usage scenario (e.g. issue #235) here makes it a permanent
end-to-end regression guard.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import _yaml_fast
import pytest
from _legacy_scope import no_scope_config_args
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.dwarf_advanced import AdvancedDwarfMetadata
from abicheck.model import (
    AbiSnapshot,
    EnumMember,
    EnumType,
    Function,
    Param,
    RecordType,
    TypeField,
    Variable,
    Visibility,
)
from abicheck.serialization import save_snapshot

_REPO = Path(__file__).parent.parent
_CATALOG_DIR = Path(__file__).parent / "scenarios"
_REGISTRY = _REPO / "docs" / "contribute" / "usecase-registry.yaml"
_ID_RE = re.compile(r"^SC-[A-Z0-9-]+$")


# ── catalog loading ──────────────────────────────────────────────────────────


def _scenarios() -> list[dict]:
    """Merge every grouped catalog file under tests/scenarios/*.yaml."""
    files = sorted(_CATALOG_DIR.glob("*.yaml"))
    assert files, "no scenario catalog files found under tests/scenarios/"
    items: list[dict] = []
    for fp in files:
        data = _yaml_fast.safe_load(fp.read_text(encoding="utf-8"))
        assert isinstance(data, dict) and "scenarios" in data, (
            f"{fp.name}: needs a top-level 'scenarios' list"
        )
        group = data["scenarios"]
        assert isinstance(group, list) and group, (
            f"{fp.name}: scenarios must be non-empty"
        )
        for sc in group:
            sc["_source"] = fp.name
            items.append(sc)
    return items


def _registry_ids() -> set[str]:
    data = _yaml_fast.safe_load(_REGISTRY.read_text(encoding="utf-8"))
    return {c["id"] for c in data["use_cases"]}


# ── snapshot fixtures (no castxml/gcc needed) ────────────────────────────────


def _fn(name: str, ret: str = "int", params: tuple[str, ...] = ()) -> Function:
    return Function(
        name=name,
        mangled=name,
        return_type=ret,
        params=[Param(name=f"a{i}", type=t) for i, t in enumerate(params)],
        visibility=Visibility.PUBLIC,
    )


def _vfn(mangled: str, vtable_index: int) -> Function:
    return Function(
        name=mangled,
        mangled=mangled,
        return_type="void",
        params=[],
        visibility=Visibility.PUBLIC,
        is_virtual=True,
        vtable_index=vtable_index,
    )


def _var(name: str, type: str = "int") -> Variable:
    return Variable(name=name, mangled=name, type=type, visibility=Visibility.PUBLIC)


def _rec(name: str, size: int = 64) -> RecordType:
    return RecordType(
        name=name,
        kind="struct",
        size_bits=size,
        fields=[TypeField(name="x", type="int")],
    )


def _lib(version: str, funcs: list[Function], **kw: object) -> AbiSnapshot:
    return AbiSnapshot(library="libfoo.so", version=version, functions=funcs, **kw)


def _save(snap: AbiSnapshot, path: Path) -> str:
    save_snapshot(snap, path)
    return str(path)


def _cli(*args: str):
    return CliRunner().invoke(main, list(args))


def _compare(tmp_path: Path, old: AbiSnapshot, new: AbiSnapshot, *args: str):
    o = _save(old, tmp_path / "old.json")
    n = _save(new, tmp_path / "new.json")
    return _cli("compare", o, n, *args)


# ── catalog structure & registry sync ────────────────────────────────────────


def test_catalog_parses_and_ids_unique() -> None:
    ids = [s["id"] for s in _scenarios()]
    assert len(ids) == len(set(ids)), "duplicate scenario ids"
    for sid in ids:
        assert _ID_RE.match(sid), f"id not in SC-… form: {sid}"


@pytest.mark.parametrize("sc", _scenarios(), ids=lambda s: s["id"])
def test_scenario_is_well_formed(sc: dict) -> None:
    for key in ("id", "title", "persona", "narrative", "flow", "validates"):
        assert sc.get(key), f"{sc['id']}: missing/empty {key!r}"
    assert isinstance(sc["flow"], list) and sc["flow"], (
        f"{sc['id']}: flow must be a list"
    )
    assert sc["validates"] in _registry_ids(), (
        f"{sc['id']}: validates={sc['validates']!r} is not a usecase-registry id"
    )


@pytest.mark.parametrize("sc", _scenarios(), ids=lambda s: s["id"])
def test_scenario_automation_is_consistent(sc: dict) -> None:
    if sc.get("automated"):
        assert "test" in sc, f"{sc['id']}: automated scenario needs a test"
        assert sc["test"] in globals(), (
            f"{sc['id']}: test {sc['test']!r} not found in this module"
        )
        assert sc.get("expected"), f"{sc['id']}: automated scenario needs expected"
    else:
        assert sc.get("status") == "planned", (
            f"{sc['id']}: non-automated scenarios must be status: planned"
        )
        plan = sc.get("plan", "")
        assert (plan and (_REPO / plan).exists()) or sc.get("note", "").strip(), (
            f"{sc['id']}: planned scenario needs an existing plan or a note"
        )


def test_every_scenario_test_maps_to_a_scenario() -> None:
    referenced = {s["test"] for s in _scenarios() if s.get("automated")}
    defined = {name for name in globals() if name.startswith("test_sc_")}
    orphans = defined - referenced
    assert not orphans, f"test_sc_* functions with no scenario entry: {orphans}"


# ── automated scenario flows (the end-to-end scanner validation) ─────────────


def test_sc_ci_gate_breaking(tmp_path: Path) -> None:
    res = _compare(tmp_path, _lib("1", [_fn("a"), _fn("b")]), _lib("2", [_fn("a")]))
    assert res.exit_code == 4
    assert "BREAKING" in res.output


def test_sc_ci_knowledge_blind_spots(tmp_path: Path) -> None:
    from abicheck.model.elf_facts import ElfMetadata

    out = tmp_path / "report.json"
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")], elf=ElfMetadata()),
        _lib("2", [_fn("a")], elf=ElfMetadata()),
        "-o",
        f"json={out}",
    )
    assert res.exit_code == 4
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["verdict"] == "BREAKING"
    spots = {s["rule"]: s for s in report["knowledge"]["blind_spots"]}
    assert report["knowledge"]["evidence"] == ["B"]
    assert spots["layout.fshort-enums.enum-width"]["missing"] == ["D"]


def test_sc_ci_gate_additive(tmp_path: Path) -> None:
    res = _compare(tmp_path, _lib("1", [_fn("a")]), _lib("2", [_fn("a"), _fn("c")]))
    assert res.exit_code == 0
    assert "COMPATIBLE" in res.output


def test_sc_exit_contract(tmp_path: Path) -> None:
    # NO_CHANGE -> 0
    same = [_fn("a")]
    assert (
        _compare(tmp_path, _lib("1", list(same)), _lib("2", list(same))).exit_code == 0
    )
    # Enum member renamed, same value. With no header the source-level claim is
    # demoted to COMPATIBLE_WITH_RISK (ADR-084), so this exits 0 here.
    # API_BREAK -> 2 needs header evidence; see test_contract_api.
    e1 = EnumType(
        name="Mode",
        members=[EnumMember("A", 0), EnumMember("B", 1)],
        underlying_type="int",
    )
    e2 = EnumType(
        name="Mode",
        members=[EnumMember("A", 0), EnumMember("RENAMED", 1)],
        underlying_type="int",
    )
    # Mode isn't referenced by any public function here, so opt out of the
    # default public-header scoping (ADR-024 Phase 5) to exercise the contract.
    api = _compare(
        tmp_path,
        _lib("1", [_fn("use")], enums=[e1]),
        _lib("2", [_fn("use")], enums=[e2]),
        *no_scope_config_args(tmp_path),
    )
    assert api.exit_code == 0
    # BREAKING -> 4 (removed symbol)
    assert (
        _compare(
            tmp_path, _lib("1", [_fn("a"), _fn("b")]), _lib("2", [_fn("a")])
        ).exit_code
        == 4
    )


def test_sc_public_surface_scope(tmp_path: Path) -> None:
    # Public API: api_call(Config*) -> Result*. InternalCache is reachable from
    # nothing public — a change to it is a *private* break.
    pub = [_fn("api_call", ret="Result *", params=("Config *",))]
    old = _lib(
        "1",
        list(pub),
        types=[_rec("Result"), _rec("Config"), _rec("InternalCache", 64)],
    )
    new = _lib(
        "2",
        list(pub),
        types=[_rec("Result"), _rec("Config"), _rec("InternalCache", 128)],
    )

    # Without scoping the private break is a compliance error (issue #235).
    # Scoping is on by default since ADR-024 Phase 5, so opt out explicitly here
    # (scope.public: false -- the retired --no-scope-public-headers' spelling).
    assert _compare(tmp_path, old, new, *no_scope_config_args(tmp_path)).exit_code == 4
    # With public-header scoping it must NOT raise compliance errors: the only
    # change was to a private type, so the verdict is NO_CHANGE (exit 0). Assert
    # the verdict cell, not the word "BREAKING" (which also appears in the
    # severity legend).
    scoped = _compare(tmp_path, old, new)
    assert scoped.exit_code == 0
    # The default human output is the bounded terminal projection, whose
    # verdict line names the compatibility result directly. Asserted on that
    # line rather than on a backticked cell: the backticks were a Markdown-
    # specific way to avoid matching the severity legend, and the terminal
    # projection has no legend to collide with.
    assert "Compatibility: NO_CHANGE" in scoped.output
    # The private change is recorded as filtered, not dropped.
    # Plan slice 7o: the filtered ledger needs no token -- the scoped run
    # above already discloses it.
    assert "InternalCache" in scoped.output


def test_sc_public_surface_scope_fallback(tmp_path: Path) -> None:
    # The "don't overclaim" half of issue #235. With no Visibility.PUBLIC
    # symbols the public surface is unresolvable, so public-header scoping must
    # fall back to the full export table rather than silently report a clean
    # public surface: the private break is KEPT, the JSON records the fallback
    # as manual-review-required, and a warning is emitted to stderr.
    old = _lib("1", [], types=[_rec("InternalCache", 64)])
    new = _lib("2", [], types=[_rec("InternalCache", 128)])
    res = _compare(tmp_path, old, new, "-o", "json=-")
    assert res.exit_code == 4  # fallback kept the break → still gated
    doc = json.loads(res.stdout)
    assert doc["scope"]["resolved"] is False
    assert doc["scope"]["fell_back"] is True
    assert doc["scope"]["manual_review_required"] is True
    # The private change is kept (fallback), never silently dropped.
    blob = json.dumps(doc["changes"])
    assert "InternalCache" in blob
    # Human-facing warning on stderr (machine contract is the scope block above).
    assert "could not resolve the public surface" in res.stderr


def test_sc_scan_sarif(tmp_path: Path) -> None:
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "-o",
        "sarif=-",
    )
    assert res.exit_code == 4
    doc = json.loads(res.stdout)
    assert doc.get("version") == "2.1.0"
    assert doc.get("runs"), "SARIF must contain runs"
    driver = doc["runs"][0]["tool"]["driver"]
    assert driver["informationUri"] == "https://github.com/abicheck/abicheck"


def test_sc_release_recommendation(tmp_path: Path) -> None:
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "-o",
        "json=-",
    )
    assert res.exit_code == 4
    doc = json.loads(res.stdout)
    # No platform/elf metadata on either side → no binary evidence → state
    # "unavailable" and version_bump null (schema 2.20); see
    # test_sc_linux_elf_baseline below for the binary-evidence-present case.
    assert doc["release_recommendation"]["version_bump"] is None
    assert doc["release_recommendation"]["state"] == "unavailable"


def test_sc_accept_known_break(tmp_path: Path) -> None:
    sup = tmp_path / "suppressions.yaml"
    sup.write_text(
        "version: 1\n"
        "suppressions:\n"
        '  - symbol: "deprecated_fn"\n'
        '    change_kind: "func_removed"\n'
        '    reason: "Removed deprecated entry point in the v2 API cleanup"\n',
        encoding="utf-8",
    )
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("deprecated_fn")]),
        _lib("2", [_fn("a")]),
        "--suppress",
        str(sup),
    )
    assert res.exit_code == 0


def test_sc_accept_known_break_via_acknowledgments(tmp_path: Path) -> None:
    """A reviewed acknowledgment record accepts one known break. With
    `acknowledgments.breaks: accept` the run passes; the record names the change
    kind, so only that removal is accepted."""
    acks = tmp_path / "acks.yml"
    acks.write_text(
        "version: 1\nacknowledgments:\n"
        "  - symbol: deprecated_fn\n"
        "    change_kind: func_removed\n"
        "    reason: Removed in the v2 API cleanup\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "breaks.abicheck.yml"
    cfg.write_text("acknowledgments:\n  breaks: accept\n", encoding="utf-8")
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("deprecated_fn")]),
        _lib("2", [_fn("a")]),
        "--config",
        str(cfg),
        "--acknowledgments",
        str(acks),
    )
    assert res.exit_code == 0, res.output


def test_sc_offline_snapshot(tmp_path: Path) -> None:
    # Snapshots are the portable interchange format: compare two stored JSON
    # snapshots offline, no binaries or castxml required.
    #
    # This body used to be byte-identical to `test_sc_ci_gate_breaking`'s,
    # which asserts the same verdict from the same inputs -- `_compare` always
    # routes through saved JSON, so the "offline" part was inherent to the
    # helper and this scenario asserted nothing its sibling did not. It is
    # kept rather than folded away because the catalog<->test contract below
    # (`test_every_automated_scenario_has_a_test`) requires a test per
    # automated scenario id; what it now adds is the distinguishing property
    # itself, asserted rather than assumed.
    old_snap = _save(_lib("1", [_fn("a"), _fn("b")]), tmp_path / "old.json")
    new_snap = _save(_lib("2", [_fn("a")]), tmp_path / "new.json")

    # The operands really are portable stored snapshots: plain JSON on disk,
    # no binary alongside them.
    import json as _json

    for operand in (old_snap, new_snap):
        payload = _json.loads(Path(operand).read_text(encoding="utf-8"))
        assert isinstance(payload, dict) and payload
    assert not list(tmp_path.glob("*.so"))

    res = _cli("compare", old_snap, new_snap)
    assert res.exit_code == 4
    assert "BREAKING" in res.output


def test_sc_baseline_pin(tmp_path: Path) -> None:
    # No baseline registry (pre-1.0 CLI reset): a baseline is just an old
    # snapshot file, pinned by keeping it around and passed straight to
    # `compare`, which folds the always-on cross-source tier and the gating
    # comparison into one CI-facing command. (`scan v2 --against v1` was
    # this scenario's spelling before `scan` was deleted outright in
    # ADR-068 Phase 6 -- no alias, no deprecation window; `compare v1 v2`
    # is the direct replacement.)
    v1 = _save(_lib("1", [_fn("a"), _fn("b")]), tmp_path / "v1.json")
    v2 = _save(_lib("2", [_fn("a")]), tmp_path / "v2.json")
    res = _cli("compare", v1, v2, "-o", "json=-")
    assert res.exit_code == 4
    payload = json.loads(res.stdout)
    assert payload["verdict"] == "BREAKING"


def test_sc_ci_severity_gate(tmp_path: Path) -> None:
    old, new = _lib("1", [_fn("a"), _fn("b")]), _lib("2", [_fn("a")])
    # Default gate fails on the ABI break …
    assert _compare(tmp_path, old, new).exit_code == 4
    # … but downgrading abi_breaking to a warning passes (severity-aware
    # scheme). The per-category --severity-* flags duplicated the `severity:`
    # config block and were removed, so this is now what a CI owner actually
    # writes: the setting lives in .abicheck.yml, once, for every run.
    cfg = tmp_path / "warn.abicheck.yml"
    cfg.write_text("severity:\n  abi_breaking: warning\n", encoding="utf-8")
    assert _compare(tmp_path, old, new, "--config", str(cfg)).exit_code == 0


def test_sc_ci_strict_informational(tmp_path: Path) -> None:
    # ADR-078: `public_surface_grew` (an informational roll-up of the
    # additions) must not gate through `quality_issues` when the additions
    # themselves are configured `info`.
    old, new = _lib("1", [_fn("a")]), _lib("2", [_fn("a"), _fn("b")])
    cfg = tmp_path / "additions-info.abicheck.yml"
    cfg.write_text("severity:\n  addition: info\n", encoding="utf-8")
    res = _compare(
        tmp_path,
        old,
        new,
        "--severity-preset",
        "strict",
        "--config",
        str(cfg),
        "-o",
        "json=-",
    )
    assert res.exit_code == 0, res.output
    doc = json.loads(res.stdout)
    assert doc["summary"]["informational"] == 1
    assert doc["severity"]["blocking_categories"] == []
    assert {c["kind"] for c in doc["changes"]} >= {"func_added", "public_surface_grew"}


def test_sc_ci_severity_block_demotes_removal(tmp_path: Path) -> None:
    # exit-codes.md: `.abicheck.yml`'s `severity.abi_breaking` overrides the
    # verdict-based exit. A removed function is a BREAKING verdict (exit 4)
    # until the config accepts it as info (exit 0). ADR-088.
    old, new = _lib("1", [_fn("a"), _fn("b")]), _lib("2", [_fn("a")])
    legacy = _compare(tmp_path, old, new)
    assert legacy.exit_code == 4, legacy.output
    cfg = tmp_path / "abi-info.abicheck.yml"
    cfg.write_text("severity:\n  abi_breaking: info\n", encoding="utf-8")
    res = _compare(tmp_path, old, new, "--config", str(cfg))
    assert res.exit_code == 0, res.output


def test_sc_ci_oneline_format(tmp_path: Path) -> None:
    # CLI cleanup phase two, PR 1: --stat removed, --format oneline is its
    # sole surviving one-line-summary use (originally reached only via the
    # built-in `quick` --profile, removed outright by plan Phase 7e and
    # promoted to a first-class --format choice instead of losing the
    # capability).
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "-o",
        "oneline=-",
    )
    assert res.exit_code == 4
    # stdout, not the stderr-mixed `res.output`: this fixture gives no `-H`
    # headers, so no public-header surface resolves regardless of depth,
    # and that scope-fallback warning is by design routed to stderr so it
    # never corrupts this one-line stdout contract.
    assert "total" in res.stdout
    assert res.stdout.count("\n") <= 1  # one-line summary


def _strict_suppressions_config(tmp_path: Path) -> Path:
    """``suppression.strict: true`` -- what ``--strict-suppressions`` became.

    The flag was a hidden duplicate of this key and was removed; a waiver
    policy is a project-level setting anyway, so the config file is where a
    real run states it.
    """
    cfg = tmp_path / "strict.abicheck.yml"
    cfg.write_text("suppression:\n  strict: true\n", encoding="utf-8")
    return cfg


def test_sc_suppression_expiry(tmp_path: Path) -> None:
    expired = tmp_path / "expired.yaml"
    expired.write_text(
        "version: 1\n"
        "suppressions:\n"
        '  - symbol: "b"\n'
        '    change_kind: "func_removed"\n'
        '    reason: "stale waiver"\n'
        '    expires: "2000-01-01"\n',
        encoding="utf-8",
    )
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "--suppress",
        str(expired),
        "--config",
        str(_strict_suppressions_config(tmp_path)),
    )
    assert res.exit_code == 64  # the expired waiver file is refused


def test_sc_contract_domain_coverage(tmp_path: Path) -> None:
    old = _lib("1", [_fn("api_a"), _fn("api_b")], from_headers=True)
    new = _lib("2", [_fn("api_a")], from_headers=True)

    def _run(*extra: str) -> tuple[int, dict]:
        report = tmp_path / "report.json"
        result = _compare(tmp_path, old, new, "-o", f"json={report}", *extra)
        return result.exit_code, json.loads(report.read_text(encoding="utf-8"))

    exit_unstated, unstated = _run()
    exit_stated, stated = _run("--contract", "public")
    assert (exit_unstated, exit_stated) == (4, 4)
    assert unstated["contract_coverage_exit_contribution"] == 0
    assert stated["contract_coverage_exit_contribution"] == 1


def test_sc_policy_profile(tmp_path: Path) -> None:
    e1 = EnumType(
        name="Mode",
        members=[EnumMember("A", 0), EnumMember("B", 1)],
        underlying_type="int",
    )
    e2 = EnumType(
        name="Mode",
        members=[EnumMember("A", 0), EnumMember("RENAMED", 1)],
        underlying_type="int",
    )
    old = _lib("1", [_fn("use")], enums=[e1])
    new = _lib("2", [_fn("use")], enums=[e2])
    # Mode isn't referenced by a public function, so opt out of default
    # public-header scoping (ADR-024 Phase 5) to exercise the policy contrast.
    assert (
        _compare(tmp_path, old, new, *no_scope_config_args(tmp_path)).exit_code == 0
    )  # strict_abi: demoted without header evidence (ADR-084)
    assert (
        _compare(
            tmp_path,
            old,
            new,
            *no_scope_config_args(tmp_path),
            "--policy",
            "sdk_vendor",
        ).exit_code
        == 0
    )


def test_sc_probe_matrix_into_compare(tmp_path: Path) -> None:
    # G2: build-config findings (here a raised C++ standard floor) need a
    # multi-config probe matrix that plain compare does not have. Passing the
    # matrices folds those findings into the mainline gate: a comparison that is
    # NO_CHANGE on the binary surface becomes API_BREAK once the matrix raises
    # the floor 17 -> 20.
    from abicheck.model.probe_matrix import MatrixSnapshot, ProbeResult
    from abicheck.workflows.findings import write_matrix_snapshot

    same = [_fn("a")]
    o = _save(_lib("1", list(same)), tmp_path / "o.json")
    n = _save(_lib("2", list(same)), tmp_path / "n.json")
    # Baseline: identical surfaces → NO_CHANGE.
    assert _cli("compare", o, n).exit_code == 0

    def _matrix(version: str, std: int) -> MatrixSnapshot:
        return MatrixSnapshot(
            library="libfoo",
            version=version,
            spec_name="t",
            cxx_stds={"a": std},
            results=[
                ProbeResult(
                    configuration_id="a",
                    probe_id="p0",
                    snapshot=_lib(version, list(same)),
                )
            ],
        )

    om = str(tmp_path / "om.json")
    nm = str(tmp_path / "nm.json")
    write_matrix_snapshot(_matrix("1", 17), om)
    write_matrix_snapshot(_matrix("2", 20), nm)

    res = _cli(
        "compare",
        o,
        n,
        "-o",
        "json=-",
        "--build-info",
        "old=" + om,
        "--build-info",
        "new=" + nm,
    )
    assert res.exit_code == 2  # API_BREAK from the build-config finding
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "API_BREAK"
    assert any(c["kind"] == "cxx_standard_floor_raised" for c in doc["changes"])


def test_sc_review_digest(tmp_path: Path) -> None:
    # The review digest is the GitHub-facing presentation layer: verdict +
    # merge effect, a counts table, and the release recommendation.
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "-o",
        "review=-",
    )
    assert res.exit_code == 4
    out = res.output
    assert "ABI review" in out
    assert "`BREAKING`" in out
    assert "| Category | Count |" in out
    # The removed symbol is surfaced as a top impacted symbol.
    assert "func_removed" in out
    # Release/SONAME advice is withheld unless the project stated a
    # versioning policy (ADR-036's presentation amendment): `strict_abi` is
    # an enforcement setting, not a declaration that the project follows
    # SemVer, so recommending a bump from it alone is a claim the run has no
    # evidence for. Asserted in both directions so this stays a statement of
    # the contract rather than a dropped assertion.
    assert "Release recommendation:" not in out


def test_review_digest_recommends_a_release_when_versioning_is_stated(
    tmp_path: Path,
) -> None:
    """The other half of the rule above: a stated policy does get advice."""
    policy = tmp_path / "versioning-policy.yml"
    policy.write_text("versioning:\n  scheme: strict_semver\n", encoding="utf-8")
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "--policy",
        str(policy),
        "-o",
        "review=-",
    )
    assert res.exit_code == 4
    assert "Release recommendation:" in res.output


def test_sc_scan_junit(tmp_path: Path) -> None:
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "-o",
        "junit=-",
    )
    assert res.exit_code == 4
    assert "<testsuites" in res.output


def test_sc_scan_html(tmp_path: Path) -> None:
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "-o",
        "html=-",
    )
    assert res.exit_code == 4
    assert "<!DOCTYPE html>" in res.output


def test_sc_consume_json(tmp_path: Path) -> None:
    # The JSON report is the machine decision contract any non-trivial gate keys
    # off (exit 0 alone is lossy). It must be a stable, versioned document with a
    # top-level verdict and a per-finding changes list.
    res = _compare(
        tmp_path,
        _lib("1", [_fn("a"), _fn("b")]),
        _lib("2", [_fn("a")]),
        "-o",
        "json=-",
    )
    assert res.exit_code == 4
    doc = json.loads(res.stdout)
    assert doc["report_schema_version"]  # versioned contract
    assert doc["verdict"] == "BREAKING"
    assert isinstance(doc["changes"], list) and doc["changes"]


def test_sc_malformed_input(tmp_path: Path) -> None:
    # Degraded-mode contract: a corrupt snapshot must fail cleanly (exit 64 with a
    # diagnostic), never crash or silently read as compatible (exit 0).
    good = _save(_lib("1", [_fn("a")]), tmp_path / "good.json")
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{ not valid json ]", encoding="utf-8")
    res = _cli("compare", good, str(corrupt))
    assert res.exit_code == 64
    assert "Failed to load" in res.output


def test_sc_scan_binary_depth_matrix_args(tmp_path: Path) -> None:
    from abicheck.elf_metadata import ElfMetadata, ElfSymbol

    old = _lib(
        "1",
        [_fn("kept"), _fn("removed")],
        elf=ElfMetadata(symbols=[ElfSymbol(name="kept"), ElfSymbol(name="removed")]),
    )
    new = _lib("2", [_fn("kept")], elf=ElfMetadata(symbols=[ElfSymbol(name="kept")]))
    old_path = _save(old, tmp_path / "old.json")
    new_path = _save(new, tmp_path / "new.json")
    include = tmp_path / "include"
    include.mkdir()
    (include / "api.h").write_text("int kept(void);\n", encoding="utf-8")
    src = tmp_path / "src"
    src.mkdir()
    (src / "api.cpp").write_text(
        'extern "C" int kept(void) { return 0; }\n',
        encoding="utf-8",
    )
    cdb = tmp_path / "compile_commands.json"
    cdb.write_text("[]", encoding="utf-8")

    res = _cli(
        "compare",
        old_path,
        new_path,
        "-H",
        str(include),
        "--sources",
        str(src),
        "--build-info",
        str(cdb),
        "--depth",
        "binary",
        "-o",
        "json=-",
    )
    assert res.exit_code == 4, res.output
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "BREAKING"
    # The binary rung stays artifact-only (L0/L1) even with matrix-wide
    # headers/sources/build-info present: `old_evidence_depth`/
    # `new_evidence_depth` pin at the requested "binary" depth, and no
    # "dwarf" tier is collected (L1 debug info never joins).
    assert doc["old_evidence_depth"] == "binary"
    assert doc["new_evidence_depth"] == "binary"
    assert "dwarf" not in doc["evidence_tiers"]
    # No L3 preprocessor pre-scan ran (no build evidence attached to the
    # stored snapshot operands themselves -- `-H`/`--sources`/`--build-info`
    # are ignored for a snapshot input, per the CLI's own warning above), and
    # the L2 pattern pre-scan saw no files either.
    pps = doc["pattern_preprocessor_scan"]
    assert pps["pattern"]["new"]["files_scanned"] == 0
    assert pps["preprocessor"]["new"]["ran"] is False


def test_sc_c_struct_layout(tmp_path: Path) -> None:
    # Pure-C archetype: a public function takes Point by value; growing Point
    # changes its size, so every caller is ABI-incompatible — no symbol added or
    # removed, yet a binary break (type_size_changed → BREAKING).
    def _point(size: int, fields: list[TypeField]) -> RecordType:
        return RecordType(name="Point", kind="struct", size_bits=size, fields=fields)

    pub = [_fn("use_point", ret="int", params=("Point",))]
    old = _lib(
        "1",
        list(pub),
        types=[_point(64, [TypeField("x", "int"), TypeField("y", "int")])],
    )
    new = _lib(
        "2",
        list(pub),
        types=[
            _point(
                96,
                [TypeField("x", "int"), TypeField("y", "int"), TypeField("z", "int")],
            )
        ],
    )
    res = _compare(tmp_path, old, new)
    assert res.exit_code == 4
    doc = json.loads(_compare(tmp_path, old, new, "-o", "json=-").stdout)
    assert doc["verdict"] == "BREAKING"
    assert any(c["kind"] == "type_size_changed" for c in doc["changes"])


def test_sc_cpp_vtable_break(tmp_path: Path) -> None:
    # C++ archetype: inserting a virtual into a polymorphic base shifts every
    # later vtable slot — a silent dispatch break the export table cannot see.
    def _shape(vtable: list[str]) -> RecordType:
        return RecordType(
            name="Shape",
            kind="class",
            size_bits=64,
            fields=[TypeField("_vptr", "void*")],
            vtable=vtable,
        )

    old = _lib(
        "1",
        [_vfn("_ZN5Shape4areaEv", 0), _vfn("_ZN5Shape9perimeterEv", 1)],
        types=[_shape(["_ZN5Shape4areaEv", "_ZN5Shape9perimeterEv"])],
    )
    new = _lib(
        "2",
        [
            _vfn("_ZN5Shape4areaEv", 0),
            _vfn("_ZN5Shape4drawEv", 1),
            _vfn("_ZN5Shape9perimeterEv", 2),
        ],
        types=[
            _shape(["_ZN5Shape4areaEv", "_ZN5Shape4drawEv", "_ZN5Shape9perimeterEv"])
        ],
    )
    res = _compare(tmp_path, old, new, *no_scope_config_args(tmp_path), "-o", "json=-")
    assert res.exit_code == 4
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "BREAKING"
    assert any(c["kind"] == "type_vtable_changed" for c in doc["changes"])


def test_sc_exported_var_removed(tmp_path: Path) -> None:
    # Data surface: dropping a public exported global variable breaks every
    # consumer that referenced it (var_removed → BREAKING), like a removed symbol.
    old = _lib("1", [_fn("a")], variables=[_var("g_count")])
    new = _lib("2", [_fn("a")], variables=[])
    res = _compare(tmp_path, old, new, *no_scope_config_args(tmp_path), "-o", "json=-")
    assert res.exit_code == 4
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "BREAKING"
    assert any(c["kind"] == "var_removed" for c in doc["changes"])


def test_sc_dual_abi_flip(tmp_path: Path) -> None:
    # libstdc++ dual-ABI flip: the std::string family re-mangles when
    # _GLIBCXX_USE_CXX11_ABI toggles. A naive diff sees mass add/remove churn;
    # the scanner must recognise the __cxx11 marker pattern and emit one grouped
    # glibcxx_dual_abi_flip_detected (still a real break: exit 4).
    legacy = [_fn(f"_ZN3foo3barESs{i}") for i in range(6)]  # no __cxx11 marker
    cxx11 = [_fn(f"_ZN3foo3barENSt7__cxx1112basic_stringE{i}") for i in range(6)]
    res = _compare(
        tmp_path,
        _lib("1", legacy),
        _lib("2", cxx11),
        *no_scope_config_args(tmp_path),
        "-o",
        "json=-",
    )
    assert res.exit_code == 4
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "BREAKING"
    assert any(c["kind"] == "glibcxx_dual_abi_flip_detected" for c in doc["changes"])


def test_sc_integer_model_flip(tmp_path: Path) -> None:
    # LP64↔ILP64 switch: an integer-named typedef (MKL_INT) flips width 32→64.
    # No symbol added/removed, yet every caller now passes/reads the wrong width
    # (integer_model_changed → BREAKING).
    old = _lib("1", [_fn("solve")], typedefs={"MKL_INT": "int"})
    new = _lib("2", [_fn("solve")], typedefs={"MKL_INT": "int64_t"})
    res = _compare(tmp_path, old, new, *no_scope_config_args(tmp_path), "-o", "json=-")
    assert res.exit_code == 4
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "BREAKING"
    assert any(c["kind"] == "integer_model_changed" for c in doc["changes"])


def test_sc_toolchain_flag_drift(tmp_path: Path) -> None:
    # ABI-affecting compiler flags (recorded in DWARF toolchain metadata) drift
    # between two builds of the same sources. The scanner surfaces
    # toolchain_flag_drift as a *risk* signal — visible, but not a confirmed
    # break, so the default gate stays green (exit 0).
    def _adv(flags: set[str]) -> AdvancedDwarfMetadata:
        meta = AdvancedDwarfMetadata(has_dwarf=True)
        meta.toolchain.abi_flags = flags
        return meta

    old = _lib("1", [_fn("a")], dwarf_advanced=_adv({"-fno-exceptions"}))
    new = _lib("2", [_fn("a")], dwarf_advanced=_adv({"-fno-exceptions", "-ffast-math"}))
    res = _compare(tmp_path, old, new, *no_scope_config_args(tmp_path), "-o", "json=-")
    assert res.exit_code == 0
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "COMPATIBLE"
    assert any(c["kind"] == "toolchain_flag_drift" for c in doc["changes"])


def test_sc_cxx_std_floor(tmp_path: Path) -> None:
    # The toolchain use case behind the probe matrix: identical binary surfaces,
    # but the build raises the C++ standard floor 17 → 20. A per-binary diff is
    # NO_CHANGE; passing the probe matrices folds CXX_STANDARD_FLOOR_RAISED into
    # the verdict, surfacing the per-consumer source break (API_BREAK, exit 2).
    from abicheck.model.probe_matrix import MatrixSnapshot, ProbeResult
    from abicheck.workflows.findings import write_matrix_snapshot

    same = [_fn("a")]
    o = _save(_lib("1", list(same)), tmp_path / "o.json")
    n = _save(_lib("2", list(same)), tmp_path / "n.json")
    assert _cli("compare", o, n).exit_code == 0  # binary surface unchanged

    def _matrix(version: str, std: int) -> MatrixSnapshot:
        return MatrixSnapshot(
            library="libfoo",
            version=version,
            spec_name="t",
            cxx_stds={"a": std},
            results=[
                ProbeResult(
                    configuration_id="a",
                    probe_id="p0",
                    snapshot=_lib(version, list(same)),
                )
            ],
        )

    om, nm = str(tmp_path / "om.json"), str(tmp_path / "nm.json")
    write_matrix_snapshot(_matrix("1", 17), om)
    write_matrix_snapshot(_matrix("2", 20), nm)
    res = _cli(
        "compare",
        o,
        n,
        "-o",
        "json=-",
        "--build-info",
        "old=" + om,
        "--build-info",
        "new=" + nm,
    )
    assert res.exit_code == 2
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "API_BREAK"
    assert any(c["kind"] == "cxx_standard_floor_raised" for c in doc["changes"])


def test_sc_linux_elf_baseline(tmp_path: Path) -> None:
    # The validated baseline platform: an explicit ELF compare (platform="elf",
    # SONAME-versioned) where a public symbol is removed → binary break (exit 4)
    # with a major-bump recommendation, as a consumer would hit at load time.
    from abicheck.elf_metadata import ElfMetadata

    elf = ElfMetadata(soname="libfoo.so.1")
    old = _lib("1", [_fn("a"), _fn("b")], platform="elf", elf=elf)
    new = _lib("2", [_fn("a")], platform="elf", elf=ElfMetadata(soname="libfoo.so.1"))
    res = _compare(tmp_path, old, new, "-o", "json=-")
    assert res.exit_code == 4
    doc = json.loads(res.stdout)
    assert doc["verdict"] == "BREAKING"
    assert doc["release_recommendation"]["version_bump"] == "major"


def test_sc_zero_comparison_not_clean(tmp_path: Path) -> None:
    # Two release directories with disjoint library names: nothing pairs, so
    # zero comparisons complete. Under either scope policy the run must exit 1,
    # never read as a clean pass, and must not report a compatibility verdict.
    old_dir, new_dir = tmp_path / "baseline", tmp_path / "candidate"
    old_dir.mkdir()
    new_dir.mkdir()
    save_snapshot(
        AbiSnapshot(
            library="libold.so", version="1", functions=[_fn("a")], from_headers=True
        ),
        old_dir / "libold.json",
    )
    save_snapshot(
        AbiSnapshot(
            library="libnew.so", version="1", functions=[_fn("a")], from_headers=True
        ),
        new_dir / "libnew.json",
    )
    for policy in ("warn", "block"):
        cfg = tmp_path / f"{policy}.yml"
        cfg.write_text(f"scope:\n  on_incomplete: {policy}\n", encoding="utf-8")
        report = tmp_path / f"report-{policy}.json"
        res = _cli(
            "compare",
            str(old_dir),
            str(new_dir),
            "--config",
            str(cfg),
            "-o",
            f"json={report}",
        )
        assert res.exit_code == 1, (policy, res.output)
        doc = json.loads(report.read_text(encoding="utf-8"))
        assert doc["libraries"] == []
        assert doc["run_outcome"]["operational"] == "no_comparison_completed"
        assert doc["run_outcome"]["compatibility"] is None
        assert doc["run_outcome"]["scope"] == "incomplete"
        assert "no_comparison_completed" in doc["exit"]["reasons"]


def test_sc_analysis_assurance_gate(tmp_path: Path) -> None:
    # Export-table-only snapshots (elf_only_mode, no headers): the run is clean
    # by default, but the report states the analysis is partial. Requiring
    # complete analysis raises the clean exit to 1; a real break stays 4.
    def _elf_only(lib: str, funcs: list[str]) -> AbiSnapshot:
        return AbiSnapshot(
            library=lib,
            version="1",
            elf_only_mode=True,
            functions=[_fn(f) for f in funcs],
        )

    old = _elf_only("libfoo.so.1", ["pub_a"])
    new = _elf_only("libfoo.so.1", ["pub_a"])
    cfg = tmp_path / "abicheck.yml"
    cfg.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")

    default_report = tmp_path / "default.json"
    default = _compare(tmp_path, old, new, "-o", f"json={default_report}")
    assert default.exit_code == 0
    aa = json.loads(default_report.read_text(encoding="utf-8"))["analysis_assurance"]
    assert aa["status"] == "partial"

    required_report = tmp_path / "required.json"
    required = _compare(
        tmp_path, old, new, "--config", str(cfg), "-o", f"json={required_report}"
    )
    assert required.exit_code == 1
    doc = json.loads(required_report.read_text(encoding="utf-8"))
    assert doc["analysis_assurance"]["status"] == "partial"
    assert doc["analysis_assurance_exit_contribution"] == 1
    assert "dwarf" in doc["analysis_assurance"]["layout_unverified_detectors"]

    broken = _compare(
        tmp_path,
        _elf_only("libfoo.so.1", ["pub_a", "pub_b"]),
        _elf_only("libfoo.so.1", ["pub_a"]),
        "--config",
        str(cfg),
    )
    assert broken.exit_code == 4


def test_sc_unconfirmed_compatibility(tmp_path: Path) -> None:
    # ADR-090: export-table-only snapshots whose tables agree but which are
    # not one input (different versions). No side has type-level evidence, so
    # the NO_CHANGE claim is UNCONFIRMED, exit 1; `warn` keeps the label at 0.
    def _elf_only(version: str, funcs: list[str]) -> AbiSnapshot:
        return AbiSnapshot(
            library="libfoo.so.1",
            version=version,
            elf_only_mode=True,
            functions=[_fn(f) for f in funcs],
        )

    old, new = _elf_only("1", ["pub_a"]), _elf_only("2", ["pub_a"])
    default_report = tmp_path / "default.json"
    default = _compare(tmp_path, old, new, "-o", f"json={default_report}")
    assert default.exit_code == 1
    doc = json.loads(default_report.read_text(encoding="utf-8"))
    assert doc["verdict"] == "UNCONFIRMED"
    assert doc["run_outcome"]["compatibility"] == "UNCONFIRMED"
    assert doc["unconfirmed"]["observed_verdict"] == "NO_CHANGE"
    assert doc["unconfirmed"]["sides_without_type_evidence"] == ["old", "new"]
    assert doc["exit"]["reasons"] == ["unconfirmed_compatibility"]

    cfg = tmp_path / "abicheck.yml"
    cfg.write_text("assurance:\n  unconfirmed: warn\n", encoding="utf-8")
    warn_report = tmp_path / "warn.json"
    warn = _compare(
        tmp_path, old, new, "--config", str(cfg), "-o", f"json={warn_report}"
    )
    assert warn.exit_code == 0
    assert (
        json.loads(warn_report.read_text(encoding="utf-8"))["verdict"] == "UNCONFIRMED"
    )

    broken = _compare(tmp_path, _elf_only("1", ["pub_a", "pub_b"]), new)
    assert broken.exit_code == 4
    identical = _compare(tmp_path, old, _elf_only("1", ["pub_a"]))
    assert identical.exit_code == 0
