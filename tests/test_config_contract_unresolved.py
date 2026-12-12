"""``contract.unresolved`` in ``.abicheck.yml``: parsed, but applied only from a
config named with ``--config`` (a discovered one sits in the checkout a pull
request edits, and the setting relaxes the contract-coverage gate)."""

from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.buildsource.build_config import BuildConfig
from abicheck.compatibility_evaluation_frontend import ProjectCompatibilityInputs
from abicheck.workflows.compare.project_inputs import (
    note_untrusted_contract_unresolved,
)


@pytest.mark.parametrize("value", ["warn", "not_checkable"])
def test_parses_valid_values(value: str) -> None:
    cfg = BuildConfig.from_dict({"contract": {"unresolved": value}})
    assert cfg.contract_unresolved == value


@pytest.mark.parametrize("value", ["fail", "WARN", 3, ""])
def test_rejects_invalid_values(value: object) -> None:
    with pytest.raises(ValueError, match="contract.unresolved"):
        BuildConfig.from_dict({"contract": {"unresolved": value}})


def test_coexists_with_overlays() -> None:
    cfg = BuildConfig.from_dict(
        {"contract": {"unresolved": "warn", "overlays": {"post_manifest": "m.json"}}}
    )
    assert (cfg.contract_unresolved, cfg.contract_post_manifest) == ("warn", "m.json")


@pytest.mark.parametrize(
    ("trusted", "overlays_applied", "expected"),
    [
        (True, True, "warn"),
        (True, False, "warn"),  # a route without overlays still honours it
        (False, True, None),
        (False, False, None),
    ],
)
def test_applied_only_when_trusted(
    trusted: bool, overlays_applied: bool, expected: str | None
) -> None:
    cfg = BuildConfig.from_dict({"contract": {"unresolved": "warn"}})
    project = ProjectCompatibilityInputs.from_build_config(
        cfg, overlays_applied=overlays_applied, trusted=trusted
    )
    assert project is not None
    assert project.contract_unresolved == expected


@pytest.mark.parametrize(
    ("explicit", "value", "noted"),
    [(False, "warn", True), (True, "warn", False), (False, None, False)],
)
def test_discovered_config_is_noted(
    explicit: bool, value: str | None, noted: bool
) -> None:
    cfg = BuildConfig.from_dict({"contract": {"unresolved": value}} if value else {})
    notes: list[str] = []
    note_untrusted_contract_unresolved(
        cfg, Path(".abicheck.yml"), config_explicit=explicit, notify=notes.append
    )
    assert bool(notes) is noted
    if noted:
        assert "contract.unresolved is not applied" in notes[0]


def test_set_override_is_refused() -> None:
    from abicheck.buildsource.build_config import KEY_TABLE
    from abicheck.buildsource.build_config_overrides import (
        ConfigOverrideError,
        validated_config_overrides,
    )

    with pytest.raises(ConfigOverrideError, match="only from a config named"):
        validated_config_overrides({"contract.unresolved": "warn"}, KEY_TABLE)


def _two_disagreeing_contract_packs(tmp_path: Path) -> tuple[str, str]:
    from _compat_eval_fixtures import write_pack

    a = write_pack(
        tmp_path / "a.yml",
        pack_id="a",
        kind="contract",
        assignments="contract.unresolved: warn\n",
    )
    b = write_pack(
        tmp_path / "b.yml",
        pack_id="b",
        kind="contract",
        assignments="contract.unresolved: not_checkable\n",
    )
    return str(a), str(b)


@pytest.mark.parametrize(
    ("project_value", "conflicts"), [("warn", False), (None, True)]
)
def test_trusted_project_value_settles_a_pack_conflict(
    tmp_path: Path, project_value: str | None, conflicts: bool
) -> None:
    from abicheck.compatibility_evaluation_frontend import (
        ExplicitCompatibilityInputs,
        resolve_compatibility_evaluation_config,
    )
    from abicheck.compatibility_evaluation_resolver import PackConflictError

    explicit = ExplicitCompatibilityInputs(
        pack_paths=_two_disagreeing_contract_packs(tmp_path)
    )
    cfg = BuildConfig.from_dict(
        {"contract": {"unresolved": project_value}} if project_value else {}
    )
    project = ProjectCompatibilityInputs.from_build_config(cfg, trusted=True)
    if conflicts:
        with pytest.raises(PackConflictError):
            resolve_compatibility_evaluation_config(explicit=explicit, project=project)
    else:
        resolved = resolve_compatibility_evaluation_config(
            explicit=explicit, project=project
        )
        assert resolved.contract.unresolved == "warn"
        assert (
            resolved.provenance["contract.unresolved"].source_kind == "project_config"
        )


def test_action_overlay_strips_discovered_contract_unresolved(capsys) -> None:
    from abicheck.action_config_overlay import strip_untrusted_execution_keys

    base = {"contract": {"unresolved": "warn", "overlays": {"other": 1}}}
    out = strip_untrusted_execution_keys(base)
    assert out["contract"] == {"overlays": {"other": 1}}
    assert base["contract"]["unresolved"] == "warn"  # input not mutated
    assert "contract.unresolved was dropped" in capsys.readouterr().err


@pytest.mark.parametrize(("explicit", "noted"), [(False, True), (True, False)])
def test_release_route_notes_discovered_contract_unresolved(
    explicit: bool, noted: bool
) -> None:
    from abicheck.workflows.compare.project_inputs import note_release_route_config

    notes: list[str] = []
    cfg = BuildConfig.from_dict({"contract": {"unresolved": "warn"}})
    note_release_route_config(
        cfg, Path(".abicheck.yml"), config_explicit=explicit, notify=notes.append
    )
    assert any("contract.unresolved is not applied" in n for n in notes) is noted


def test_set_override_rejects_a_non_string_path() -> None:
    from abicheck.buildsource.build_config import KEY_TABLE
    from abicheck.buildsource.build_config_overrides import (
        ConfigOverrideError,
        validated_config_overrides,
    )

    with pytest.raises(ConfigOverrideError):
        validated_config_overrides({3: "warn"}, KEY_TABLE)


@pytest.mark.parametrize(
    ("overlays", "expected"),
    [
        (None, []),
        ([], ["contract.overlays must be a mapping"]),
        ({"post_manifest": "c.yml"}, []),
        ({"post_manifest": ""}, ["contract.overlays.post_manifest must be"]),
        ({"bogus": "c.yml"}, ["unknown contract overlay 'bogus'"]),
    ],
)
def test_overlays_findings_shape(overlays: object, expected: list[str]) -> None:
    from abicheck.buildsource.build_config_contract import overlays_findings

    findings = overlays_findings(overlays)
    assert len(findings) == len(expected)
    for got, want in zip(findings, expected):
        assert want in got
