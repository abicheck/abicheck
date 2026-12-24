# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""GitHub evaluates ``${{ }}`` in every scalar of an action manifest it loads.

``inputs.*`` has no ``github`` context except in ``default``, and none at all
in ``description``: one expression in prose makes GitHub refuse to load the
Action ("Unrecognized named-value: 'github'"), which no local run can show.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = sorted([ROOT / "action.yml", *(ROOT / "actions").glob("*/action.yml")])


def _prose_with_expressions(document: dict[str, Any]) -> list[str]:
    """Paths of the scalars where no expression is allowed but one appears."""
    found = [k for k in ("name", "description") if "${{" in str(document.get(k, ""))]
    for section in ("inputs", "outputs"):
        for name, spec in (document.get(section) or {}).items():
            for key, value in (spec or {}).items():
                allowed = (section, key) in {
                    ("inputs", "default"),
                    ("outputs", "value"),
                }
                if not allowed and "${{" in str(value):
                    found.append(f"{section}.{name}.{key}")
    return found


@pytest.mark.parametrize("path", MANIFESTS, ids=lambda p: p.parent.name)
def test_no_expression_in_manifest_prose(path: Path) -> None:
    assert _prose_with_expressions(yaml.safe_load(path.read_text("utf-8"))) == []


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ({"description": "${{ github.sha }}"}, ["description"]),
        (
            {"inputs": {"a": {"description": "pass `${{ github.sha }}`"}}},
            ["inputs.a.description"],
        ),
        (
            {"outputs": {"a": {"description": "${{ x }}", "value": "${{ y }}"}}},
            ["outputs.a.description"],
        ),
        ({"inputs": {"a": {"default": "${{ github.sha }}"}}}, []),
    ],
)
def test_the_scan_can_fail(document: dict[str, Any], expected: list[str]) -> None:
    assert _prose_with_expressions(document) == expected
