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
